"""Being the default application for .serp files.

Each platform allows a different amount of help:

- Linux lets a user-level process do the whole job: register a MIME type
  and desktop entry, then `xdg-mime default`. No elevation, no dialog.
- Windows deliberately does not let applications set defaults (the
  UserChoice registry key is hash-protected), so the honest move is to
  open the Default Apps settings page where one click finishes it. The
  installer has already registered `Serpentine3D.Document`.
- macOS keeps the choice in Finder (Get Info -> Change All), so all that
  can be offered is the instruction.

On Linux the registration also brings thumbnailers, so file managers show
a .serp by the picture saved inside it rather than by the app's icon, and
a .3dm by the preview Rhino (and Serpentine3D) saves inside it.

The launch-time dialog lives in app.py; everything below is headless.
"""

from __future__ import annotations

import os
import subprocess
import sys

MIME = "application/x-serpentine3d"
DESKTOP_ID = "serpentine3d.desktop"
_WIN_PROGID = "Serpentine3D.Document"


def exec_line() -> str:
    """How a file manager should start this very install."""
    appimage = os.environ.get("APPIMAGE")
    if appimage:
        return f"{appimage} %F"
    if getattr(sys, "frozen", False):
        return f"{sys.executable} %F"
    return f"{sys.executable} -m serpentine3d %F"


def desktop_entry(exec_cmd: str) -> str:
    return (
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=Serpentine3D\n"
        "GenericName=NURBS Modeller\n"
        "Comment=NURBS surface modeller\n"
        f"Exec={exec_cmd}\n"
        "Icon=serpentine3d\n"
        "Terminal=false\n"
        "Categories=Graphics;3DGraphics;Engineering;\n"
        f"MimeType={MIME};\n"
        "Keywords=CAD;NURBS;3D;modelling;\n"
        "StartupWMClass=serpentine3d\n"
    )


def mime_xml() -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<mime-info xmlns="http://www.freedesktop.org/standards/'
        'shared-mime-info">\n'
        f'  <mime-type type="{MIME}">\n'
        "    <comment>Serpentine3D 3D model</comment>\n"
        '    <glob pattern="*.serp"/>\n'
        '    <icon name="serpentine3d"/>\n'
        "  </mime-type>\n"
        "</mime-info>\n"
    )


THUMBNAILER_ID = "serpentine3d.thumbnailer"

# What a file manager runs to show a .serp: the thumbnail.png inside it,
# copied out by the system Python (#257). Dolphin, Nautilus and Thunar all
# read this one entry. The code is inline, not a script installed beside it,
# because GNOME built with bubblewrap runs thumbnailers where only /usr is
# visible, so nothing in the home folder (a script, the AppImage) would be
# found. Reading before opening the output means a file without a picture
# fails and leaves nothing, and the file manager falls back to the icon.
# It rides in one quoted argument, so it avoids quotes, $, `, \ and %.
_EXTRACT_THUMBNAIL = ("import sys,zipfile;"
                      "d=zipfile.ZipFile(sys.argv[1]).read('thumbnail.png');"
                      "open(sys.argv[2],'wb').write(d)")


def thumbnailer_entry() -> str:
    return _entry(_EXTRACT_THUMBNAIL, f"{MIME};")


def _entry(code: str, mime_types: str) -> str:
    return (
        "[Thumbnailer Entry]\n"
        "TryExec=/usr/bin/python3\n"
        f'Exec=/usr/bin/python3 -I -c "{code}" %i %o\n'
        f"MimeType={mime_types}\n"
    )


# No type for a .3dm ships with Linux. This is the name McNeel's forum
# settled on, and it claims *.3dm with less weight than the default, so a
# type that already owns the extension keeps it: Rhino under Wine
# registers its own, and double-clicking a .3dm opens Rhino.
RHINO_MIME = "model/vnd.3dm"
RHINO_MIME_FILE = "serpentine3d-3dm.xml"
_WINE_RHINO_MIME = "application/x-wine-extension-3dm"
RHINO_THUMBNAILER_ID = "serpentine3d-3dm.thumbnailer"


def rhino_mime_xml() -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<mime-info xmlns="http://www.freedesktop.org/standards/'
        'shared-mime-info">\n'
        f'  <mime-type type="{RHINO_MIME}">\n'
        "    <comment>Rhino 3D model</comment>\n"
        '    <glob pattern="*.3dm" weight="40"/>\n'
        "  </mime-type>\n"
        "</mime-info>\n"
    )


# The preview in a .3dm (fileio/rhino_preview.py says where openNURBS
# keeps it), as a PNG: the chunk walked to in the properties table, its
# bottom-up BGR rows turned over and into RGB. A file from before Rhino 5,
# or with no preview, or any other kind, fails before the output is opened.
_EXTRACT_3DM_PREVIEW = ";".join((                         # noqa: FLY002
    "import sys,struct,zlib",
    "d=open(sys.argv[1],'rb').read()",
    "d[:24]==b'3D Geometry File Format ' and int(d[24:32])>=50 or sys.exit(1)",
    "u=lambda q:struct.unpack_from('<Iq',d,q)",
    "n=lambda q:q+12+(0 if u(q)[0]>>31 else u(q)[1])",
    ("f=lambda q,e,t:q if u(q)[0]==t else f(n(q),e,t) if n(q)<e "
     "else sys.exit(1)"),
    "p=f(32,len(d),0x10000014)",
    "c=f(p+12,n(p),0x20008025)+12",
    "_,w,h,_,bits,flat=struct.unpack_from('<iiihhi',d,c)",
    "flat==0 and bits in (24,32) and w>0 and h!=0 or sys.exit(1)",
    "size,_,packed=struct.unpack_from('<IIB',d,c+40)",
    ("z=zlib.decompress(d[c+61:c+57+u(c+49)[1]]) if packed "
     "else d[c+49:c+49+size]"),
    "B=bits//8",
    "H=abs(h)",
    "r=(w*B+3)//4*4",
    "z=z[len(z)-r*H:]",
    ("a=b''.join(z[i*r:i*r+w*B] for i in "
     "(range(H-1,-1,-1) if h>0 else range(H)))"),
    "x=bytearray(w*H*3)",
    "x[0::3]=a[2::B]",
    "x[1::3]=a[1::B]",
    "x[2::3]=a[0::B]",
    ("k=lambda t,v:struct.pack('>I',len(v))+t+v+"
     "struct.pack('>I',zlib.crc32(t+v))"),
    ("png=bytes.fromhex('89504e470d0a1a0a')"
     "+k(b'IHDR',struct.pack('>IIBBBBB',w,H,8,2,0,0,0))"
     "+k(b'IDAT',zlib.compress(b''.join(bytes(1)+x[i*w*3:(i+1)*w*3] "
     "for i in range(H))))+k(b'IEND',b'')"),
    "open(sys.argv[2],'wb').write(png)",
))


def rhino_thumbnailer_entry() -> str:
    return _entry(_EXTRACT_3DM_PREVIEW, f"{RHINO_MIME};{_WINE_RHINO_MIME};")


def _data_home() -> str:
    return os.environ.get("XDG_DATA_HOME") or os.path.join(
        os.path.expanduser("~"), ".local", "share")


def status() -> str:
    """'default' | 'not_default' | 'unknown' — never raises."""
    if sys.platform.startswith("linux"):
        try:
            out = subprocess.run(
                ["xdg-mime", "query", "default", MIME],
                capture_output=True, text=True, timeout=5, check=False)
            return ("default" if out.stdout.strip() == DESKTOP_ID
                    else "not_default")
        except Exception:                                  # noqa: BLE001
            return "unknown"
    if sys.platform == "win32":
        try:
            import winreg
            key = winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Explorer"
                r"\FileExts\.serp\UserChoice")
            progid, _ = winreg.QueryValueEx(key, "ProgId")
            return "default" if progid == _WIN_PROGID else "not_default"
        except Exception:                                  # noqa: BLE001
            return "unknown"
    return "unknown"


def should_offer(config) -> bool:
    """Ask on launch? Once, and never when the answer is already yes."""
    if config.get("file_assoc", "asked", default=False):
        return False
    return status() != "default"


def make_default() -> tuple[bool, str]:
    """Do as much as the platform permits. (something_happened, message)."""
    if sys.platform.startswith("linux"):
        return _make_default_linux()
    if sys.platform == "win32":
        try:
            os.startfile("ms-settings:defaultapps")
            return True, ("Settings opened — pick Serpentine3D under "
                          ".serp to finish.")
        except Exception:                                  # noqa: BLE001
            return False, ("Open Settings > Apps > Default apps and pick "
                           "Serpentine3D for .serp files.")
    if sys.platform == "darwin":
        return False, ("In Finder: Get Info on a .serp file, choose "
                       "Serpentine3D under 'Open with', then Change All.")
    return False, "No file association support on this platform."


def _make_default_linux() -> tuple[bool, str]:
    share = _data_home()
    desktop_dir = os.path.join(share, "applications")
    mime_dir = os.path.join(share, "mime")
    os.makedirs(desktop_dir, exist_ok=True)
    os.makedirs(os.path.join(mime_dir, "packages"), exist_ok=True)

    desktop_path = os.path.join(desktop_dir, DESKTOP_ID)
    if not os.path.exists(desktop_path):
        # install-desktop.sh may have written a richer entry; only a
        # missing one (bare AppImage download) gets this minimal stand-in
        with open(desktop_path, "w", encoding="utf-8") as f:
            f.write(desktop_entry(exec_line()))
    mime_path = os.path.join(mime_dir, "packages", "serpentine3d.xml")
    if not os.path.exists(mime_path):
        with open(mime_path, "w", encoding="utf-8") as f:
            f.write(mime_xml())
    _install_thumbnailers(share)

    _run(["update-desktop-database", desktop_dir])
    _run(["update-mime-database", mime_dir])
    if not _run(["xdg-mime", "default", DESKTOP_ID, MIME]):
        return False, ("Could not run xdg-mime — set the default from "
                       "your file manager's 'Open With' menu instead.")
    return True, "Serpentine3D is now the default app for .serp files."


def _run(cmd) -> bool:
    try:
        subprocess.run(cmd, capture_output=True, timeout=15, check=False)
        return True
    except Exception:                                      # noqa: BLE001
        return False


def _install_thumbnailers(share: str) -> bool:
    """Write both thumbnailer entries and the .3dm type, each unless it is
    already the current one. True if the type was written, which the MIME
    database has to be told."""
    for name, text in ((THUMBNAILER_ID, thumbnailer_entry()),
                       (RHINO_THUMBNAILER_ID, rhino_thumbnailer_entry())):
        _write(os.path.join(share, "thumbnailers", name), text)
    return _write(os.path.join(share, "mime", "packages", RHINO_MIME_FILE),
                  rhino_mime_xml())


def _write(path: str, text: str) -> bool:
    try:
        with open(path, encoding="utf-8") as f:
            if f.read() == text:
                return False
    except OSError:
        pass
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return True


def refresh_thumbnailer():
    """At launch: give a .serp type registered before #257 its thumbnailers
    and the .3dm type, and bring older ones up to date. Whoever made
    Serpentine3D the default then is never asked again, so this is the only
    way it reaches them. Nothing is written where the .serp type is not
    ours. Never raises."""
    if not sys.platform.startswith("linux"):
        return
    share = _data_home()
    try:
        if os.path.exists(os.path.join(share, "mime", "packages",
                                       "serpentine3d.xml")) \
                and _install_thumbnailers(share):
            _run(["update-mime-database", os.path.join(share, "mime")])
    except OSError:
        pass
