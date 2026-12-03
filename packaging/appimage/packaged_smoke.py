"""Smoke test an AppImage from the inside, with its own Python.

    ./Serpentine3D-aarch64.AppImage --appimage-extract
    squashfs-root/usr/bin/python3.12 -I packaging/appimage/packaged_smoke.py

The self-test proves Qt, the kernel and STEP export start. This goes over
what a build for a new machine is likeliest to have left out: the E57
reader (built from source for aarch64, with Xerces-C copied in), the other
compiled readers, a modelling command end to end, and which download the
update check would offer this machine.
"""

import os
import platform
import sys
import tempfile

import numpy as np

failures = []


def check(what, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + what, detail)
    if not ok:
        failures.append(what)


os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import serpentine3d  # noqa: E402
from serpentine3d import __version__  # noqa: E402

check("runs the packaged code", "squashfs-root" in serpentine3d.__file__,
      serpentine3d.__file__)
print("machine", platform.machine(), "version", __version__)

work = tempfile.mkdtemp(prefix="serp3d-smoke-")

# E57: write a small scan with pye57, read it through the importer
import pye57  # noqa: E402
from serpentine3d.fileio.e57 import import_e57  # noqa: E402

path = os.path.join(work, "scan.e57")
n = 500
rng = np.random.default_rng(0)
with pye57.E57(path, mode="w") as e57:
    e57.write_scan_raw({"cartesianX": rng.random(n),
                        "cartesianY": rng.random(n),
                        "cartesianZ": rng.random(n)}, name="Station 1")
stations = import_e57(path)          # [(name, PointCloudShape)]
points = sum(len(cloud.local) for _name, cloud in stations)
check("E57 scan imports", points == n,
      f"{len(stations)} station(s), {points} points")

# ...with the Xerces-C the AppImage carries: a pye57 built against the build
# machine's own would read here and fail on every other computer
appdir = os.path.realpath(serpentine3d.__file__).split("/opt/")[0]
with open("/proc/self/maps") as maps:
    xerces = sorted({line.split()[-1] for line in maps
                     if "libxerces" in line.rsplit("/", 1)[-1]})
check("Xerces-C comes from inside the AppImage",
      xerces and all(p.startswith(appdir + "/") for p in xerces),
      ", ".join(os.path.relpath(p, appdir) if p.startswith(appdir)
                else p for p in xerces) or "not loaded")

# the other compiled readers load
import ezdxf  # noqa: E402,F401
import mapbox_earcut  # noqa: E402,F401
import openskp._core  # noqa: E402,F401
import rhino3dm  # noqa: E402
import shapely.geometry  # noqa: E402,F401

check("rhino3dm, ezdxf, openskp, shapely load", True, rhino3dm.__version__)

# a command end to end, and export
from serpentine3d.core import geometry as geo  # noqa: E402
from serpentine3d.scripting import Document  # noqa: E402

doc = Document()
doc.add(geo.make_box((0, 0, 0), 10, 10, 10), name="Box")
doc.run("filletedge", ["Box", "", "1"])
step, glb = os.path.join(work, "out.step"), os.path.join(work, "out.glb")
doc.export(step)
doc.export(glb)
volume = round(doc.volume("Box"), 1)
check("fillet, then STEP and glTF export",
      os.path.getsize(step) > 0 and os.path.getsize(glb) > 0
      and abs(volume - 975.6) < 1.0, f"volume {volume}")

# the update check offers this machine's AppImage
from serpentine3d.utils.updates import asset_for_platform  # noqa: E402

assets = [{"name": f"Serpentine3D-{arch}.AppImage",
           "browser_download_url": arch}
          for arch in ("x86_64", "aarch64")]
offered = asset_for_platform(assets, "Linux", platform.machine())
check("the update check offers this machine's AppImage",
      offered == platform.machine(), offered)

# the X11 libraries it carries for systems without them load, by path, as
# the launcher would load them on such a system
import ctypes  # noqa: E402

from serpentine3d.utils.fallback_libs import FALLBACK_DIR, XCB_LIBS  # noqa: E402

unloadable = []
for name in XCB_LIBS:
    try:
        ctypes.CDLL(os.path.join(appdir, FALLBACK_DIR, name))
    except OSError as exc:
        unloadable.append(f"{name}: {exc}")
check("the fallback X11 libraries load", not unloadable,
      "; ".join(unloadable) or f"{len(XCB_LIBS)} libraries")

print(f"{'FAILED: ' + ', '.join(failures) if failures else 'SMOKE OK'}")
sys.exit(1 if failures else 0)
