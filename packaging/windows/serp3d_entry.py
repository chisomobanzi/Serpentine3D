"""PyInstaller entry point for the Serpentine3D GUI executable."""

import os
from pathlib import Path
import sys


def _use_portable_renderer() -> None:
    """Select the same app-local WGL library in Qt and PyOpenGL."""
    if not getattr(sys, "frozen", False):
        return
    fallback = "--direct3d12" in sys.argv
    if fallback:
        sys.argv.remove("--direct3d12")
    elif "QT_OPENGL_DLL" in os.environ:
        return  # preserve an explicitly selected driver, including on restart

    folder = "graphics-direct3d" if fallback else "graphics"
    driver = Path(sys.executable).parent / folder / "opengl32.dll"
    if driver.is_file():
        os.environ["QT_OPENGL"] = "software"
        os.environ["QT_OPENGL_DLL"] = str(driver)
        os.environ["PATH"] = str(driver.parent) + os.pathsep + os.environ.get("PATH", "")


def main() -> int:
    _use_portable_renderer()
    if len(sys.argv) == 4 and sys.argv[1] == "--selftest-graphics":
        from graphics_selftest import capture

        return capture(sys.argv[2], sys.argv[3])
    from serpentine3d.launcher import main as launch

    # main() says how it went; `--selftest` returns 1 on a failure, and
    # a build that dropped it shipped whatever the self-test said (#261)
    return launch()


if __name__ == "__main__":
    raise SystemExit(main())
