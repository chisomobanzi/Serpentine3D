"""Raytraced mode offers the Cycles download when there is nothing to load.

The fetching itself is tested in test_cycles_download.py; here a fake
``install`` stands in for it, so these hold the window and the dialog to
their side: picking raytraced with no build offers the download (and only
then), the dialog fetches on a thread and says how far, Cancel stops it and
says what is kept, a failure says why and offers another try, and once the
build is in, the pane that asked switches over.
"""
from __future__ import annotations

import os
import threading
import time

from PySide6.QtWidgets import QApplication

from serpentine3d import raytrace
from serpentine3d.raytrace import download

BUILD = download.Build(version="0.1.0", platform="linux-x86_64",
                       sha256="ab" * 32, size=82_862_520,
                       unpacked=330_000_000, pythons=("3.12",))
PREFIX = "/somewhere/serpcycles-0.1.0-linux-x86_64"


def _pump(until, timeout=5.0):
    end = time.monotonic() + timeout
    while not until() and time.monotonic() < end:
        QApplication.processEvents()
        time.sleep(0.005)
    return until()


def _dialog(install):
    from serpentine3d.ui.cycles_download import CyclesDownloadDialog
    return CyclesDownloadDialog(build=BUILD, install=install)


def _fits(d):
    """As tall as its text needs at its width: nothing squeezed, no gap."""
    return d.height() == d.layout().totalHeightForWidth(d.width())


def test_it_says_what_the_download_is_before_fetching(_qapp):
    calls: list = []
    d = _dialog(lambda **kw: calls.append(kw))
    try:
        text = " ".join(label.text() for label in d.findChildren(
            type(d.note)))
        assert "83 MB" in text and "330 MB" in text
        assert "serpcycles 0.1.0" in text and "Apache-2.0" in text
        assert d.go.text() == "Download" and not d.go.isHidden()
        assert d.bar.isHidden() and d.stop.isHidden()
        assert _fits(d)
        assert calls == []
    finally:
        d.deleteLater()


def _says_it_goes_in(monkeypatch, platform, home, root):
    monkeypatch.setattr("sys.platform", platform)
    monkeypatch.setattr("os.path.expanduser",
                        lambda p: home if p == "~" else p)
    monkeypatch.setattr(download, "ROOT", root)
    d = _dialog(lambda **kw: None)
    try:
        return " ".join(label.text() for label in d.findChildren(
            type(d.note)))
    finally:
        d.deleteLater()


def test_it_says_where_the_download_goes_as_home_on_linux(_qapp,
                                                          monkeypatch):
    home = os.path.join(os.sep, "home", "ada")
    root = os.path.join(home, ".serpentine3d", "serpcycles")
    text = _says_it_goes_in(monkeypatch, "linux", home, root)
    assert f"It goes in ~{root[len(home):]}." in text


def test_it_names_the_whole_folder_on_windows(_qapp, monkeypatch):
    """Windows has no ~ for the home folder, so the path is given whole."""
    home = os.path.join(os.sep, "Users", "Ada")
    root = os.path.join(home, ".serpentine3d", "serpcycles")
    text = _says_it_goes_in(monkeypatch, "win32", home, root)
    assert f"It goes in {root}." in text


def test_it_fetches_says_how_far_and_says_installed(_qapp):
    half = threading.Event()
    go_on = threading.Event()

    def install(progress=None, cancel=None):
        progress("download", 41_000_000, 82_000_000)
        half.set()
        go_on.wait(5)
        progress("unpack", 10, 20)
        return PREFIX
    d = _dialog(install)
    got: list = []
    d.installed.connect(got.append)
    try:
        d.go.click()
        assert _pump(lambda: half.is_set() and "41.0 of 82.0 MB"
                     in d.note.text())
        assert d.go.isHidden() and not d.stop.isHidden()
        assert d.bar.value() == 500
        assert _fits(d)
        go_on.set()
        assert _pump(lambda: got)
        assert got == [PREFIX]
    finally:
        go_on.set()
        d.deleteLater()


def test_cancel_stops_it_and_says_what_is_kept(_qapp):
    def install(progress=None, cancel=None):
        progress("download", 12_000_000, 82_000_000)
        cancel.wait(5)
        raise download.Cancelled()
    d = _dialog(install)
    try:
        d.go.click()
        assert _pump(lambda: "12.0 of" in d.note.text())
        d.stop.click()
        assert _pump(lambda: not d.go.isHidden())
        assert "12 MB" in d.note.text() and "kept" in d.note.text()
        assert d.go.text() == "Download"
        assert _fits(d)
    finally:
        d.deleteLater()


def test_a_failure_says_why_and_offers_another_try(_qapp):
    def install(progress=None, cancel=None):
        raise download.InstallError("The download is not there (HTTP 404).")
    d = _dialog(install)
    try:
        d.go.click()
        assert _pump(lambda: "HTTP 404" in d.note.text())
        assert d.go.text() == "Try again" and d.later.text() == "Close"
    finally:
        d.deleteLater()


def test_picking_raytraced_with_no_build_offers_the_download(_qapp,
                                                             monkeypatch):
    from serpentine3d.app import MainWindow
    w = MainWindow()
    offered: list = []
    monkeypatch.setattr(w, "offer_cycles_download",
                        lambda pane=None: offered.append(pane))
    try:
        vp = w.viewport
        monkeypatch.setattr(vp, "_open_live_source", lambda: None)
        monkeypatch.setattr(raytrace, "why_unavailable",
                            lambda: "Needs the Cycles renderer, a download.")
        monkeypatch.setattr(raytrace, "offers_download", lambda: False)
        w.run_command("raytraced")
        assert offered == []

        monkeypatch.setattr(raytrace, "offers_download", lambda: True)
        w.run_command("raytraced")
        assert offered == [vp]
        assert vp.display_mode == "shaded"
    finally:
        w.mark_saved()
        w.close()


def test_once_it_is_in_the_pane_that_asked_switches(_qapp, monkeypatch):
    from serpentine3d.app import MainWindow
    w = MainWindow()
    try:
        vp = w.viewport
        monkeypatch.setattr(w, "isVisible", lambda: True)
        monkeypatch.setattr(
            "serpentine3d.ui.cycles_download.download.build_for_here",
            lambda: (BUILD, None))
        w.offer_cycles_download(vp)
        dialog = w._cycles_dialog
        assert dialog is not None
        switched: list = []
        monkeypatch.setattr(vp, "set_display_mode",
                            lambda mode: switched.append(mode))
        dialog.installed.emit(PREFIX)
        assert switched == ["raytraced"]
        assert "installed" in w.statusBar().currentMessage()
        dialog.installed.emit(PREFIX)          # asked once, switched once
        assert switched == ["raytraced"]
    finally:
        if w._cycles_dialog is not None:
            w._cycles_dialog.hide()
            w._cycles_dialog.deleteLater()
        w.mark_saved()
        w.close()
