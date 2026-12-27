"""Capture a portable build's 3D viewport without showing a window."""

import os
from pathlib import Path
import time


def capture(scene_file: str, output_dir: str) -> int:
    os.environ["QT_QPA_PLATFORM"] = "windows"
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    os.environ["SERP3D_CONFIG"] = str(output / "settings.json")
    os.environ["XDG_DATA_HOME"] = str(output)

    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    from serpentine3d.utils.glsetup import set_default_gl_format

    set_default_gl_format()
    app = QApplication([])
    from OpenGL import GL
    from serpentine3d.app import MainWindow

    window = MainWindow()
    window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    try:
        window._open_path(str(Path(scene_file).resolve(strict=True)))
        if not window.scene.all():
            raise RuntimeError("The test model did not open")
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
        window.close()
    return 0
