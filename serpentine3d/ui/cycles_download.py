"""Offering the Cycles renderer as a download, and fetching it.

The window opens this when raytraced mode is asked for, there is no Cycles
build to load, and there is a download for this computer
(``raytrace.offers_download``). It says what the download is before anything
is fetched, fetches it on a thread with a progress bar and a Cancel button,
and says ``installed`` once the build is unpacked and checked, so the window
can switch the panes that asked.
"""
from __future__ import annotations

import os
import sys
import threading
import time

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QLabel, QProgressBar, QPushButton, QVBoxLayout,
)

from ..raytrace import download
from .dialogs import untether


def _time_left(seconds: float) -> str:
    if seconds < 60:
        return "under a minute left"
    minutes = round(seconds / 60)
    return f"about {minutes} minute{'s' if minutes != 1 else ''} left"


class CyclesDownloadDialog(QDialog):
    """Says what the Cycles download is, and fetches it when asked."""

    installed = Signal(str)                     # the prefix, ready to load
    _progress = Signal(str, object, object)     # stage, done, total
    _finished = Signal(object, str)             # prefix or None, error

    def __init__(self, parent=None, *, build=None, install=None):
        super().__init__(parent)
        self.build = build or download.build_for_here()[0]
        self._install = install or download.install
        self._cancel: threading.Event | None = None
        self._started = None        # (time, bytes) when this try began
        self._done = 0              # bytes fetched, as last heard
        self.setWindowTitle("Cycles renderer")
        self.setFixedWidth(440)
        untether(self, over=parent)

        build = self.build
        heading = QLabel("Raytraced mode needs the Cycles renderer")
        font = heading.font()
        font.setBold(True)
        heading.setFont(font)
        body = QLabel(
            "Cycles is Blender's path tracer. It comes as a separate "
            f"download of {build.size / 1e6:.0f} MB "
            f"({build.unpacked / 1e6:.0f} MB once unpacked) and renders on "
            "an NVIDIA graphics card from the GTX 10 series onwards (driver "
            "570 or newer), or on the processor otherwise.")
        body.setWordWrap(True)
        home = os.path.expanduser("~")
        root = download.ROOT
        # Windows has no ~ for the home folder, so it gets the whole path.
        if sys.platform != "win32" and root.startswith(home + os.sep):
            root = "~" + root[len(home):]
        source = QLabel(
            f"serpcycles {build.version}, Apache-2.0, from "
            f"github.com/{download.REPO}. It goes in {root}.")
        source.setWordWrap(True)
        source.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse)
        source.setStyleSheet("color: #9a9ba0;")
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setTextVisible(False)
        self.note = QLabel()
        self.note.setWordWrap(True)
        self.note.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse)

        self.later = QPushButton("Not now")
        self.go = QPushButton("Download")
        self.stop = QPushButton("Cancel")
        self.later.clicked.connect(self.reject)
        self.go.clicked.connect(self.start)
        self.stop.clicked.connect(self.cancel)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        for button in (self.later, self.stop, self.go):
            buttons.addWidget(button)

        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        for widget in (heading, body, source, self.bar, self.note):
            layout.addWidget(widget)
        layout.addStretch(1)            # any spare height, above the buttons
        layout.addLayout(buttons)

        self._progress.connect(self._on_progress)
        self._finished.connect(self._on_finished)
        self._show_offer("")

    # -- what it shows --

    def _show_offer(self, note: str, *, failed: bool = False):
        self.bar.hide()
        self.stop.hide()
        self.later.setText("Close" if failed else "Not now")
        self.go.setText("Try again" if failed else "Download")
        self.later.show()
        self.go.show()
        self.go.setDefault(True)
        self.go.setFocus()
        self.note.setText(note)
        self.note.setVisible(bool(note))
        self._fit()

    def _show_fetching(self):
        self.later.hide()
        self.go.hide()
        self.stop.show()
        self.bar.setValue(0)
        self.bar.show()
        self.note.setText("Starting the download")
        self.note.show()
        self._fit()

    def _fit(self):
        """Exactly as tall as the text needs at the dialog's width, as the
        bar and the note come and go. (adjustSize measures word-wrapped
        labels at a narrower width than the dialog's and comes out tall;
        the layout alone lets them squeeze.)"""
        self.resize(self.width(),
                    self.layout().totalHeightForWidth(self.width()))

    @property
    def fetching(self) -> bool:
        return self._cancel is not None

    # -- doing it --

    def start(self):
        """Fetch, check and unpack it on a thread."""
        if self.fetching:
            return
        self._cancel = cancel = threading.Event()
        self._started = None
        self._show_fetching()
        install = self._install

        def run():
            prefix, error = None, ""
            try:
                prefix = install(
                    progress=lambda stage, done, total:
                    self._progress.emit(stage, done, total),
                    cancel=cancel)
            except download.Cancelled:
                pass
            except download.InstallError as exc:
                error = str(exc)
            except Exception as exc:                 # noqa: BLE001
                error = f"The download failed: {exc}"
            try:
                self._finished.emit(prefix, error)
            except RuntimeError:
                pass            # the dialog went while it worked
        threading.Thread(target=run, daemon=True).start()

    def cancel(self):
        """Stop the download; what came so far is kept for next time."""
        if self._cancel is not None:
            self._cancel.set()
            self.stop.setEnabled(False)
            self.note.setText("Stopping")

    def reject(self):
        self.cancel()
        super().reject()

    def _on_progress(self, stage: str, done, total):
        if self._cancel is None or self._cancel.is_set():
            return
        self.bar.setValue(int(1000 * done / max(total, 1)))
        if stage != "download":
            self.note.setText("Unpacking")
            return
        self._done = done
        now = time.monotonic()
        if self._started is None:
            self._started = (now, done)
        began, first = self._started
        text = f"Downloading: {done / 1e6:.1f} of {total / 1e6:.1f} MB"
        if now - began > 1.0 and done > first:
            rate = (done - first) / (now - began)
            text += (f", {rate / 1e6:.1f} MB/s, "
                     f"{_time_left((total - done) / rate)}")
        self.note.setText(text)

    def _on_finished(self, prefix, error: str):
        self._cancel = None
        self.stop.setEnabled(True)
        if prefix:
            self._show_offer("")
            self.hide()
            self.installed.emit(prefix)
            return
        if error:
            self._show_offer(error, failed=True)
            return
        kept = (f" The {self._done / 1e6:.0f} MB fetched so far is kept, so "
                "the next try picks up from there." if self._done else "")
        self._show_offer("Stopped." + kept)
