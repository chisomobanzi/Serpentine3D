"""Select the renderer embedded in the standalone Windows ARM64 EXE."""

import os
from pathlib import Path
import sys


def _use_portable_renderer() -> None:
    """Select the same app-local WGL library in Qt and PyOpenGL."""
    if not getattr(sys, "frozen", False):
        return
    requested_fallback = "--direct3d12" in sys.argv
    if requested_fallback:
        sys.argv.remove("--direct3d12")
    root = Path(sys.executable).parent
    extracted = Path(getattr(sys, "_MEIPASS", root))
    onefile = (extracted / "graphics" / "opengl32.dll").is_file()
    previous_renderer = os.environ.get("SERP3D_EMBEDDED_RENDERER")
    if not requested_fallback and "QT_OPENGL_DLL" in os.environ:
        if not (onefile and previous_renderer in ("vulkan", "direct3d12")):
            if onefile:
                os.environ["SERP3D_EMBEDDED_RENDERER"] = "external"
            return

    fallback = requested_fallback or (onefile and previous_renderer == "direct3d12")
    folder = "graphics-direct3d" if fallback else "graphics"
    driver = (extracted if onefile else root) / folder / "opengl32.dll"
    if driver.is_file():
        if onefile:
            os.environ["SERP3D_EMBEDDED_RENDERER"] = "direct3d12" if fallback else "vulkan"
        os.environ["QT_OPENGL"] = "software"
        os.environ["QT_OPENGL_DLL"] = str(driver)
        os.environ["PATH"] = str(driver.parent) + os.pathsep + os.environ.get("PATH", "")


if __name__ == "__main__":
    _use_portable_renderer()
    from serp3d_entry import main

    raise SystemExit(main())
