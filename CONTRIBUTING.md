# Contributing to Serpentine3D

Thanks for looking under the hood. Bug reports, commands, and file-format
work are all welcome — this project aims to be a serious NURBS modeller
on Linux, Windows and macOS, and it gets there faster with more hands.

## Dev setup

```bash
git clone https://github.com/chisomobanzi/Serpentine3D.git
cd Serpentine3D
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
.venv/bin/serp3d                # run the app
```

Python ≥ 3.10. The heavy dependency is `cadquery-ocp` (OpenCASCADE 7.9
prebuilt as pybind11 bindings) — it's a large wheel, but there is nothing
to compile.

## Running the tests

```bash
.venv/bin/pytest -n 4                     # the whole suite, four at a time
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -n 4   # headless (what CI does)
.venv/bin/pytest tests/test_commands.py -k fillet    # one area
```

The suite is some 4,600 independent tests, and each one brings its own
settings, journal and autosave directories, so `-n` runs them side by
side. Choose the number of workers by memory, not cores: each one can
grow past 2 GB over the run, so `-n auto` on a machine with many cores
can run it out of memory. Four is a safe start, and is what CI's runner
gets. Leave `-n` off when you suspect one test is leaving something
behind for the next, which is the one thing running them apart can hide.

CI runs the suite on Python 3.12 plus a `serp3d-batch` smoke test.
PRs need green CI; if you change behaviour, add or update a test that
would have caught the regression.

## Building a portable Windows ZIP

From an x86-64 Windows Python 3.12 environment with the project and its
dependencies installed, run:

```powershell
cd packaging/windows
powershell -ExecutionPolicy Bypass -File build-installer.ps1 -Package Portable
```

Find the ZIP in `packaging/windows/Output`. Extract it and run `serp3d.exe`.
The portable ZIP starts with Mesa Zink over Vulkan. Run
`launch-with-direct3d.cmd` to select Mesa over Direct3D 12. The build downloads
the pinned Mesa archives, checks their SHA-256 hashes, and includes the
license notices. It reuses verified downloads, replaces corrupt archives
and stages both drivers in clean directories. The build checks the
executable architecture, extracts the ZIP, runs the application self-test,
and loads each selected DLL to check its OpenGL and WGL entry points.
These checks run without a GPU. The **Build Windows installer** workflow
provides an x86-64 ZIP artifact and attaches it when a release is published.

To use your own app-local renderers, pass `-OpenGLDirectory` and
`-Direct3DDirectory`. Supply the target architecture's `opengl32.dll`,
companion libraries and license notices in each directory.

On a Windows desktop with Vulkan and Direct3D 12 drivers, add
`-TestGraphics` to the portable build command. Before publishing the ZIP,
the build draws `website/samples/vase.serp` in Shaded and Rendered modes
with each driver. It checks the active renderer name and both images,
allowing up to one minute per driver.

To keep the images or test another model, run the extracted executable
from the folder containing `serp3d.exe`.

```powershell
Start-Process .\serp3d.exe -Wait -ArgumentList '--selftest-graphics "C:\models\vase.serp" "C:\captures\vulkan"'
Start-Process .\serp3d.exe -Wait -ArgumentList '--direct3d12 --selftest-graphics "C:\models\vase.serp" "C:\captures\direct3d"'
```

Each successful run writes `renderer.txt` and the two PNGs. A failed
capture exits with a nonzero code and writes `error.txt` when possible.

## Where things live

```
serpentine3d/
├── core/          # kernel layer: geometry builders, tessellation,
│                  #   scene graph, layers, selection, undo history
├── commands/      # generator-based interactive commands
├── ui/            # Qt: GL viewport, command line, panels
├── fileio/        # .serp / STEP / OBJ / glTF / DXF / SVG / USD
└── mcp_server/    # stdio MCP server -> RPC bridge
```

Two rules keep the layers clean:

1. **All OCP/OpenCASCADE imports stay in `core/`** (mostly
   `core/geometry.py`). Commands and UI talk to shapes only through the
   `core` API — this is what keeps commands testable without a display
   and the kernel swappable in principle.
2. **Commands never touch Qt.** A command is a Python generator that
   yields typed requests (`PointReq`, `NumberReq`, `SelectReq`, …) and
   receives the answer back — the same code serves viewport clicks,
   typed input, macros, and MCP calls.

## Adding a command

The generator protocol in one example:

```python
from .base import PointReq, NumberReq, command
from ..core import geometry as g

@command("tube", aliases=("tu",))
def cmd_tube(ctx):
    centre = yield PointReq("Centre of tube")
    radius = yield NumberReq("Radius", default=5.0)
    ctx.scene.add(g.make_cylinder(centre, radius, radius * 4), name="Tube")
    ctx.echo("Tube created.")
```

Registering it (import the module in `commands/__init__.py`) gets you
prompts, osnaps, undo, aliasing, macro support, and MCP exposure for
free. Look at `commands/curves.py` and `commands/transform.py` for
fuller examples — previews (`preview_fn`), option chips (`choices`),
and reference-point input are all shown there.

If the command exists in Rhino, keep its name and prompt order —
matching existing muscle memory is a design goal, not an accident.

## Pull requests

- Keep PRs focused; separate refactors from behaviour changes.
- Match the surrounding style (the codebase is plain PEP 8, no
  formatter is enforced).
- Describe *what a user can now do*, not just what the code does.
- Screenshots or a short capture for anything visual — there's a
  built-in `viewcapturetofile` command that helps.

Not sure whether an idea fits? Open an issue or a discussion first —
cheap to talk, expensive to rewrite.
