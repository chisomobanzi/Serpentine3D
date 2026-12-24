"""PyInstaller entry point for the Serpentine3D macOS app bundle."""

from serpentine3d.launcher import main

if __name__ == "__main__":
    # main() says how it went; `--selftest` returns 1 on a failure, and
    # a build that dropped it shipped whatever the self-test said (#261)
    raise SystemExit(main())
