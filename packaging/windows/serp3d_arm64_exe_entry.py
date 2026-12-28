"""Start the standalone Windows ARM64 EXE with its embedded renderers."""

from serp3d_entry import main

if __name__ == "__main__":
    raise SystemExit(main(embedded=True))
