"""PyInstaller entry point for the Serpentine3D GUI executable."""

import os
import sys
from pathlib import Path


def _use_portable_renderer() -> Path | None:
    """Select the same app-local WGL library in Qt and PyOpenGL."""
    if not getattr(sys, "frozen", False):
        return
    fallback = "--direct3d12" in sys.argv
    if fallback:
        sys.argv.remove("--direct3d12")
    elif ("QT_OPENGL_DLL" in os.environ and "--selftest" not in sys.argv
          and "--selftest-graphics" not in sys.argv):
        return  # preserve an explicitly selected driver, including on restart

    folder = "graphics-direct3d" if fallback else "graphics"
    driver = Path(sys.executable).parent / folder / "opengl32.dll"
    if driver.is_file():
        os.environ["QT_OPENGL"] = "software"
        os.environ["QT_OPENGL_DLL"] = str(driver)
        os.environ["PATH"] = str(driver.parent) + os.pathsep + os.environ.get("PATH", "")
        return driver


def main() -> int:
    driver = _use_portable_renderer()
    if len(sys.argv) == 4 and sys.argv[1] == "--selftest-graphics":
        try:
            from graphics_selftest import capture

            return capture(sys.argv[2], sys.argv[3])
        except Exception as exc:  # noqa: BLE001
            # An uncaught exception opens PyInstaller's GUI error dialog.
            try:
                (Path(sys.argv[3]) / "error.txt").write_text(str(exc), encoding="utf-8")
            except OSError:
                pass
            return 1
    from serpentine3d.launcher import main as launch

    # main() says how it went; `--selftest` returns 1 on a failure, and
    # a build that dropped it shipped whatever the self-test said (#261)
    result = launch()
    if result == 0 and "--selftest" in sys.argv and driver is not None:
        from graphics_selftest import check_renderer

        return check_renderer(driver)
    return result


if __name__ == "__main__":
    raise SystemExit(main())
