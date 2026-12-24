#!/usr/bin/env bash
# Build a Serpentine3D AppImage with python-appimage.
#
#   ./packaging/appimage/build-appimage.sh
#
# Produces Serpentine3D-<arch>.AppImage in packaging/appimage/dist, for the
# machine it runs on: x86_64 here, aarch64 on GitHub's ARM runner
# (.github/workflows/build-linux-arm64.yml).
# Needs network access (PyPI wheels + a relocatable CPython runtime)
# and a few GB of scratch space. FUSE is not required to build.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
DIST="$HERE/dist"
PYVER="${SERP3D_APPIMAGE_PYTHON:-3.12}"
ARCH="$(uname -m)"
# The oldest glibc every locked wheel runs on, which is the oldest the
# AppImage runs on: PySide6 publishes x86_64 wheels for glibc 2.34 but
# aarch64 ones only for 2.39 (Ubuntu 24.04, Debian 13, Fedora 40).
case "$ARCH" in
    x86_64)  GLIBC_TAG="manylinux_2_34" ;;
    aarch64) GLIBC_TAG="manylinux_2_39" ;;
    *) echo "ERROR: no AppImage recipe for $ARCH" >&2; exit 1 ;;
esac

# recipe directory: its basename is the fallback app name; the .desktop
# Name= field (Serpentine3D) names the final AppImage.
RECIPE="$DIST/serpentine3d"
rm -rf "$RECIPE"
mkdir -p "$RECIPE"

cp "$HERE/serpentine3d.desktop" "$RECIPE/"
if [ -f "$HERE/serpentine3d.png" ]; then
    cp "$HERE/serpentine3d.png" "$RECIPE/"
else
    # placeholder icon so the recipe is self-sufficient
    python3 - "$RECIPE/serpentine3d.png" << 'PY'
import struct, sys, zlib
w = h = 64
row = b"\x00" + bytes((30, 160, 90, 255)) * w
raw = zlib.compress(row * h)
def chunk(t, d):
    c = struct.pack(">I", len(d)) + t + d
    return c + struct.pack(">I", zlib.crc32(t + d))
png = (b"\x89PNG\r\n\x1a\n"
       + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
       + chunk(b"IDAT", raw) + chunk(b"IEND", b""))
open(sys.argv[1], "wb").write(png)
PY
fi

# {{ python-executable }} is substituted by python-appimage at build time.
# -P: without it `-m` puts the launch directory first on sys.path, so starting
# the AppImage from anywhere containing a serpentine3d/ folder — a checkout,
# say — runs that code instead of the bundled package, silently.
cat > "$RECIPE/entrypoint.sh" << 'EOF'
{{ python-executable }} -P -m serpentine3d "$@"
EOF

# no spaces: python-appimage word-splits requirement lines when invoking pip
printf 'serpentine3d@file://%s\n' "$ROOT" > "$RECIPE/requirements.txt"

# Pin everything to uv.lock, the versions CI tested. Unpinned, pip takes
# whatever PyPI has newest that day: the AppImage once shipped Qt 6.12 while
# CI still ran 6.11, and a dock bug only Qt 6.12 had could not be reproduced
# anywhere else. The lock is resolved for this one target (CPython $PYVER on
# this machine's Linux, at the glibc above), which settles every marker. It goes to pip as a constraints file rather than as requirements:
# python-appimage installs requirement lines one at a time, so pins listed
# there arrive after our package has already pulled in the newest of
# everything, and pip refuses the downgrades. A constraint holds at every
# step, transitive dependencies included.
if command -v uv > /dev/null 2>&1; then
    PINS="$DIST/pins"
    mkdir -p "$PINS"
    ( cd "$ROOT" && uv export --frozen --no-dev --no-hashes --no-emit-project \
        --no-annotate --no-header ) > "$PINS/locked.txt"
    uv pip compile "$PINS/locked.txt" --python-version "$PYVER" \
        --python-platform "$ARCH-$GLIBC_TAG" --no-deps --no-header \
        --no-annotate -q -o "$PINS/pinned.txt"
    export PIP_CONSTRAINT="$PINS/pinned.txt"
    echo "Pinned to uv.lock: $(wc -l < "$PINS/pinned.txt") packages"
else
    echo "WARNING: uv not found, so the AppImage takes PyPI's newest" \
         "versions rather than the ones uv.lock pins" >&2
fi

if command -v uvx > /dev/null 2>&1; then
    BUILDER=(uvx python-appimage)
else
    python3 -m pip install --user --upgrade python-appimage
    BUILDER=(python3 -m python_appimage)
fi

# pip keys its wheel cache on name+version, and our version only moves at
# release time — so without this a rebuild between releases quietly reuses the
# wheel from the last one and bundles yesterday's code while the source tree
# looks correct. Only ours: the third-party wheels are worth caching.
CACHE="${PIP_CACHE_DIR:-$HOME/.cache/pip}/wheels"
if [ -d "$CACHE" ]; then
    find "$CACHE" -name 'serpentine3d-*.whl' -delete
fi

# setuptools copies the packages it is told to build into build/lib and never
# takes anything out again, but the wheel is zipped from whatever it finds
# there. We renamed serpentine -> serpentine3d and the old tree stayed put, so
# every wheel after the rename also shipped 73 files of dead code under the old
# top-level name. Staging is pure copying for a pure-Python package; rebuilding
# it from scratch costs a second and removes the whole class of problem.
rm -rf "$ROOT/build"

# Qt's X11 plugin needs libxcb-cursor and the rest of the xcb-util family,
# which minimal systems often lack, and without them Qt quietly draws
# offscreen: an app with no window. The AppImage carries this machine's
# copies in $APPDIR/fallback-libs, and the launcher loads one only when the
# running system lacks it, since these may need a newer glibc than the
# AppImage promises (serpentine3d/utils/fallback_libs.py has the list).
FALLBACK="$DIST/fallback-libs"
rm -rf "$FALLBACK"
mkdir -p "$FALLBACK"
for LIB in $(python3 "$ROOT/serpentine3d/utils/fallback_libs.py"); do
    SRC=""
    for DIR in "/usr/lib/$ARCH-linux-gnu" "/lib/$ARCH-linux-gnu" /usr/lib64 /usr/lib; do
        if [ -e "$DIR/$LIB" ]; then SRC="$DIR/$LIB"; break; fi
    done
    if [ -z "$SRC" ]; then
        echo "ERROR: $LIB is not installed here, so the AppImage cannot carry" \
             "it. On Debian or Ubuntu: apt install libxcb-cursor0" \
             "libxcb-icccm4 libxcb-image0 libxcb-keysyms1" \
             "libxcb-render-util0 libxkbcommon-x11-0" >&2
        exit 1
    fi
    cp -L "$SRC" "$FALLBACK/$LIB"
    # MIT/X11 licensed: the notice travels with the copy
    if command -v dpkg > /dev/null 2>&1; then
        PKG="$(dpkg -S "$(readlink -f "$SRC")" 2>/dev/null | head -1 | cut -d: -f1)"
        if [ -n "$PKG" ] && [ -f "/usr/share/doc/$PKG/copyright" ]; then
            cp "/usr/share/doc/$PKG/copyright" "$FALLBACK/$LIB.copyright"
        fi
    fi
done
echo "Fallback X11 libraries: $(ls "$FALLBACK" | grep -vc copyright)"

cd "$DIST"
"${BUILDER[@]}" build app --python-version "$PYVER" -x "$FALLBACK" -- "$RECIPE"

BUILT="$(ls "$DIST"/Serpentine3D-*.AppImage 2>/dev/null | head -1)"
ls -lh "$BUILT"

# Inspect the complete bundle before it can replace the desktop-installed copy.
# Besides catching stale package names, importing the real application through
# the bundled Python catches incompatible binary wheels and missing libraries.
if [ -n "$BUILT" ]; then
    PROBE="$(mktemp -d)"
    trap 'rm -rf "$PROBE"' EXIT
    ( cd "$PROBE" && "$BUILT" --appimage-extract > /dev/null 2>&1 )
    SITE_PACKAGES="$PROBE/squashfs-root/opt/python$PYVER/lib/python$PYVER/site-packages"
    STOWAWAYS="$(
        for PACKAGE in "$SITE_PACKAGES"/serpentine*; do
            [ -f "$PACKAGE/__init__.py" ] || continue
            basename "$PACKAGE"
        done | sort -u | grep -vx 'serpentine3d' || true
    )"
    if [ -n "$STOWAWAYS" ]; then
        echo "ERROR: the bundle ships top-level packages we did not intend:" >&2
        echo "$STOWAWAYS" | sed 's/^/  /' >&2
        echo "Stale setuptools staging, or a rename that left a tree behind." >&2
        exit 1
    fi

    for LIB in $(python3 "$ROOT/serpentine3d/utils/fallback_libs.py"); do
        if [ ! -f "$PROBE/squashfs-root/fallback-libs/$LIB" ]; then
            echo "ERROR: the bundle has no fallback copy of $LIB" >&2
            exit 1
        fi
    done

    "$PROBE/squashfs-root/usr/bin/python$PYVER" -P - << 'PY'
import serpentine3d.app
import pye57  # Load libE57 and its bundled Xerces runtime before handoff.
import openskp, mapbox_earcut, shapely.geometry  # SketchUp's reader (#42).
PY
    echo "Packaged application import check passed"
fi

# Keep the desktop-installed copy (what the dock/launcher runs) in sync
# with this build, so a rebuild is immediately live and never drifts from
# dist/. Only touches an existing install; skip with SERP3D_NO_INSTALL_REFRESH=1.
INSTALLED="$HOME/Applications/Serpentine3D.AppImage"
if [ -n "$BUILT" ] && [ -f "$INSTALLED" ] \
        && [ "${SERP3D_NO_INSTALL_REFRESH:-}" != "1" ]; then
    install -m 755 "$BUILT" "$INSTALLED"
    echo "Refreshed installed copy: $INSTALLED"
fi
