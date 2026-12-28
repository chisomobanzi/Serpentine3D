"""PyInstaller entry point for the Serpentine3D GUI executable."""

import os
import sys
from pathlib import Path


def _use_portable_renderer(*, embedded: bool = False) -> Path | None:
    """Select the same app-local WGL library in Qt and PyOpenGL."""
    if not getattr(sys, "frozen", False):
        return None

    testing = "--selftest" in sys.argv or "--selftest-graphics" in sys.argv
    previous = os.environ.get("SERP3D_EMBEDDED_RENDERER") if embedded else None
    managed = previous in ("vulkan", "direct3d12")
    fallback = "--direct3d12" in sys.argv
    if fallback:
        sys.argv.remove("--direct3d12")
    elif not testing:
        if managed:
            fallback = previous == "direct3d12"
        elif "QT_OPENGL_DLL" in os.environ:
            if embedded:
                os.environ["SERP3D_EMBEDDED_RENDERER"] = "external"
            return None  # preserve an explicit driver, including on restart

    root = Path(sys._MEIPASS) if embedded else Path(sys.executable).parent
    folder = "graphics-direct3d" if fallback else "graphics"
    driver = root / folder / "opengl32.dll"
    if not embedded and not driver.is_file():
        return None  # the regular installer has no portable renderers

    # A standalone restart extracts to a different directory. Replace the
    # old DLL search path before its bootloader deletes the first copy.
    path = os.environ.get("PATH", "").split(os.pathsep)
    if managed and "QT_OPENGL_DLL" in os.environ:
        old_dir = str(Path(os.environ["QT_OPENGL_DLL"]).parent)
        path = [entry for entry in path if entry != old_dir]
    if embedded:
        os.environ["SERP3D_EMBEDDED_RENDERER"] = "direct3d12" if fallback else "vulkan"
    os.environ["QT_OPENGL"] = "software"
    os.environ["QT_OPENGL_DLL"] = str(driver)
    os.environ["PATH"] = os.pathsep.join([str(driver.parent), *path])
    return driver


def main(*, embedded: bool = False) -> int:
    driver = _use_portable_renderer(embedded=embedded)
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
