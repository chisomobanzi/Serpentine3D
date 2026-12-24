"""X11 libraries the AppImage carries for systems that lack them.

Qt 6.5 and later need libxcb-cursor and the rest of the xcb-util family to
load their X11 plugin, and minimal installs and containers often lack
them. Without them Qt falls back to drawing offscreen, and the app runs
with no window.

The AppImage's copies come from the machine that built it and can need a
newer glibc than the AppImage promises (libxcb-cursor from Ubuntu 24.04
needs 2.38). So they are a fallback, never a replacement: a library the
system has is left to the system, and one it lacks is loaded from the
AppImage before Qt starts. The dynamic linker then hands Qt that copy
when it asks for the library by name.

Run as a script, this prints the list, which is how build-appimage.sh
learns what to copy. Keep it free of package imports for that reason.
"""

from __future__ import annotations

import ctypes
import os
import sys

# Where build-appimage.sh puts the copies, under $APPDIR.
FALLBACK_DIR = "fallback-libs"

# Dependencies before what needs them: a copy opened by path looks for
# its own dependencies by name, and only one already loaded answers.
# Qt's other X11 extensions (randr, shm, sync, xfixes) come with Mesa's
# GL libraries, which the app cannot run without anyway; shape does on
# Debian's arm64 but not on its x86_64.
XCB_LIBS = (
    "libxcb-util.so.1",
    "libxcb-render.so.0",
    "libxcb-shape.so.0",
    "libxcb-xkb.so.1",
    "libxcb-image.so.0",
    "libxcb-render-util.so.0",
    "libxcb-icccm.so.4",
    "libxcb-keysyms.so.1",
    "libxkbcommon-x11.so.0",
    "libxcb-cursor.so.0",
)


def load_missing(directory: str, load=ctypes.CDLL) -> list[str]:
    """Load from `directory` each library the system does not have, and
    return the names that came from there."""
    used = []
    for name in XCB_LIBS:
        try:
            load(name)
            continue
        except OSError:
            pass
        path = os.path.join(directory, name)
        if not os.path.exists(path):
            continue
        try:
            load(path)
        except OSError:
            # Too new for this glibc, say. Qt then says what is missing,
            # and the launcher says why there is no window.
            continue
        used.append(name)
    return used


def load_appimage_fallbacks(environ=None) -> list[str]:
    """Fill in missing X11 libraries when running from the AppImage."""
    environ = os.environ if environ is None else environ
    appdir = environ.get("APPDIR")
    if sys.platform != "linux" or not appdir:
        return []
    directory = os.path.join(appdir, FALLBACK_DIR)
    if not os.path.isdir(directory):
        return []
    return load_missing(directory)


if __name__ == "__main__":
    print("\n".join(XCB_LIBS))
