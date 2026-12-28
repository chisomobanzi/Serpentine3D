"""Capture a portable build's 3D viewport without showing a window."""

import ctypes
import os
import sys
import tempfile
import time
from pathlib import Path


def check_renderer(driver: Path) -> int:
    """Load the selected WGL driver even on a runner without a GPU."""
    report = Path(tempfile.gettempdir()) / "serp3d-selftest.txt"
    try:
        if Path(os.environ["QT_OPENGL_DLL"]) != driver:
            raise OSError(f"Qt did not select {driver}")
        library = ctypes.WinDLL(str(driver))
        for symbol in ("wglCreateContext", "wglMakeCurrent", "wglGetProcAddress",
                       "glGetString"):
            getattr(library, symbol)
    except (KeyError, OSError, AttributeError) as exc:
        report.write_text(f"SELFTEST FAILED: renderer: {exc}\n", encoding="utf-8")
        return 1
    with report.open("a", encoding="utf-8") as stream:
        print(f"renderer: {driver.parent.name}", file=stream)
    return 0


def capture(scene_file: str, output_dir: str) -> int:
    if sys.platform == "win32":
        os.environ["QT_QPA_PLATFORM"] = "windows"
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    for name in ("error.txt", "renderer.txt", "shaded.png", "rendered.png"):
        (output / name).unlink(missing_ok=True)
    os.environ["SERP3D_CONFIG"] = str(output / "settings.json")
    os.environ["XDG_DATA_HOME"] = str(output)

    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication

    from serpentine3d.utils.glsetup import set_default_gl_format

    set_default_gl_format()
    app = QApplication([])
    from OpenGL import GL

    from serpentine3d import fileio
    from serpentine3d.app import MainWindow

    window = MainWindow()
    window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    try:
        # The interactive Open command waits for a dialog on import errors.
        fileio.import_file(window.scene, str(Path(scene_file).resolve(strict=True)),
                           replace=True)
        if not window.scene.all():
            raise RuntimeError("The test model did not open")
        window.viewport.zoom_extents()
        window.show()
        viewport = window.viewport
        deadline = time.monotonic() + 15
        while True:
            app.processEvents()
            if viewport.isValid() and not viewport._tess_pending:
                break
            if time.monotonic() >= deadline:
                raise RuntimeError("The viewport did not finish drawing the test model")
            time.sleep(0.02)

        viewport.makeCurrent()
        try:
            renderer = GL.glGetString(GL.GL_RENDERER).decode()
        finally:
            viewport.doneCurrent()
        for mode in ("shaded", "rendered"):
            viewport.set_display_mode(mode)
            image = viewport.grabFramebuffer()
            if image.isNull() or not image.save(str(output / f"{mode}.png")):
                raise RuntimeError(f"No viewport image for {mode}")
        (output / "renderer.txt").write_text(renderer + "\n", encoding="utf-8")
    finally:
        # Even a partial import must close without a save prompt.
        window.mark_saved()
        window.close()
    return 0
