#!/usr/bin/env bash
# Install Serpentine3D into the user's desktop (Ubuntu/GNOME, no sudo):
# app in ~/Applications, launcher entry + icon in ~/.local/share, a MIME
# type so .serp files open with it from the file manager, and
# thumbnailers so the file manager shows each .serp and .3dm by its
# picture.
#
#   ./packaging/install-desktop.sh            # install the AppImage
#   ./packaging/install-desktop.sh --venv     # launch the dev checkout instead
#   ./packaging/install-desktop.sh --uninstall
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"

APPS_DIR="$HOME/Applications"
DESKTOP_DIR="$HOME/.local/share/applications"
ICON_DIR="$HOME/.local/share/icons/hicolor/256x256/apps"
MIME_DIR="$HOME/.local/share/mime"
DESKTOP_FILE="$DESKTOP_DIR/serpentine3d.desktop"
THUMBNAILER_FILE="$HOME/.local/share/thumbnailers/serpentine3d.thumbnailer"
RHINO_THUMBNAILER_FILE="$HOME/.local/share/thumbnailers/serpentine3d-3dm.thumbnailer"

refresh() {
    update-desktop-database "$DESKTOP_DIR" 2>/dev/null || true
    update-mime-database "$MIME_DIR" 2>/dev/null || true
    gtk-update-icon-cache -f -t "$HOME/.local/share/icons/hicolor" \
        2>/dev/null || true
}

remove_legacy() {
    # pre-rebrand names ("Serpentine"): drop them so search shows one app
    rm -f "$DESKTOP_DIR/serpentine.desktop" "$ICON_DIR/serpentine.png" \
          "$MIME_DIR/packages/serpentine.xml" \
          "$APPS_DIR/Serpentine.AppImage"
}

if [ "${1:-}" = "--uninstall" ]; then
    remove_legacy
    rm -f "$DESKTOP_FILE" "$ICON_DIR/serpentine3d.png" \
          "$MIME_DIR/packages/serpentine3d.xml" "$THUMBNAILER_FILE" \
          "$MIME_DIR/packages/serpentine3d-3dm.xml" \
          "$RHINO_THUMBNAILER_FILE" \
          "$APPS_DIR/Serpentine3D.AppImage"
    refresh
    echo "Serpentine3D removed from the desktop."
    exit 0
fi

if [ "${1:-}" = "--venv" ]; then
    # run the working copy: picks up code changes without reinstalling
    EXEC_LINE="$ROOT/.venv/bin/python -m serpentine3d.app %F"
    [ -x "$ROOT/.venv/bin/python" ] || {
        echo "error: $ROOT/.venv/bin/python not found" >&2; exit 1; }
else
    APPIMAGE_SRC="$HERE/appimage/dist/Serpentine3D-$(uname -m).AppImage"
    [ -f "$APPIMAGE_SRC" ] || {
        echo "error: $APPIMAGE_SRC not found — run" \
             "packaging/appimage/build-appimage.sh first" >&2; exit 1; }
    mkdir -p "$APPS_DIR"
    install -m 755 "$APPIMAGE_SRC" "$APPS_DIR/Serpentine3D.AppImage"
    EXEC_LINE="$APPS_DIR/Serpentine3D.AppImage %F"
fi

remove_legacy
mkdir -p "$DESKTOP_DIR" "$ICON_DIR" "$MIME_DIR/packages" \
         "$(dirname "$THUMBNAILER_FILE")"
install -m 644 "$HERE/appimage/serpentine3d.png" "$ICON_DIR/serpentine3d.png"

cat > "$DESKTOP_FILE" << EOF
[Desktop Entry]
Type=Application
Name=Serpentine3D
GenericName=NURBS Modeller
Comment=NURBS surface modeller for set design, architecture and product design
Exec=$EXEC_LINE
Icon=serpentine3d
Terminal=false
Categories=Graphics;3DGraphics;Engineering;
MimeType=application/x-serpentine3d;
Keywords=CAD;NURBS;3D;modelling;rhino;surface;drafting;
StartupWMClass=serpentine3d
EOF

cat > "$MIME_DIR/packages/serpentine3d.xml" << 'EOF'
<?xml version="1.0" encoding="UTF-8"?>
<mime-info xmlns="http://www.freedesktop.org/standards/shared-mime-info">
  <mime-type type="application/x-serpentine3d">
    <comment>Serpentine3D 3D model</comment>
    <glob pattern="*.serp"/>
    <icon name="serpentine3d"/>
  </mime-type>
</mime-info>
EOF

# The same entry as thumbnailer_entry() in serpentine3d/utils/file_assoc.py,
# which says why it looks like this; a test keeps the two identical.
cat > "$THUMBNAILER_FILE" << 'EOF'
[Thumbnailer Entry]
TryExec=/usr/bin/python3
Exec=/usr/bin/python3 -I -c "import sys,zipfile;d=zipfile.ZipFile(sys.argv[1]).read('thumbnail.png');open(sys.argv[2],'wb').write(d)" %i %o
MimeType=application/x-serpentine3d;
EOF

# The .3dm type and its preview: rhino_mime_xml() and
# rhino_thumbnailer_entry() in file_assoc.py, which say why. The type
# claims *.3dm with less weight than any other, so Rhino under Wine
# keeps its files.
cat > "$MIME_DIR/packages/serpentine3d-3dm.xml" << 'EOF'
<?xml version="1.0" encoding="UTF-8"?>
<mime-info xmlns="http://www.freedesktop.org/standards/shared-mime-info">
  <mime-type type="model/vnd.3dm">
    <comment>Rhino 3D model</comment>
    <glob pattern="*.3dm" weight="40"/>
  </mime-type>
</mime-info>
EOF

cat > "$RHINO_THUMBNAILER_FILE" << 'EOF'
[Thumbnailer Entry]
TryExec=/usr/bin/python3
Exec=/usr/bin/python3 -I -c "import sys,struct,zlib;d=open(sys.argv[1],'rb').read();d[:24]==b'3D Geometry File Format ' and int(d[24:32])>=50 or sys.exit(1);u=lambda q:struct.unpack_from('<Iq',d,q);n=lambda q:q+12+(0 if u(q)[0]>>31 else u(q)[1]);f=lambda q,e,t:q if u(q)[0]==t else f(n(q),e,t) if n(q)<e else sys.exit(1);p=f(32,len(d),0x10000014);c=f(p+12,n(p),0x20008025)+12;_,w,h,_,bits,flat=struct.unpack_from('<iiihhi',d,c);flat==0 and bits in (24,32) and w>0 and h!=0 or sys.exit(1);size,_,packed=struct.unpack_from('<IIB',d,c+40);z=zlib.decompress(d[c+61:c+57+u(c+49)[1]]) if packed else d[c+49:c+49+size];B=bits//8;H=abs(h);r=(w*B+3)//4*4;z=z[len(z)-r*H:];a=b''.join(z[i*r:i*r+w*B] for i in (range(H-1,-1,-1) if h>0 else range(H)));x=bytearray(w*H*3);x[0::3]=a[2::B];x[1::3]=a[1::B];x[2::3]=a[0::B];k=lambda t,v:struct.pack('>I',len(v))+t+v+struct.pack('>I',zlib.crc32(t+v));png=bytes.fromhex('89504e470d0a1a0a')+k(b'IHDR',struct.pack('>IIBBBBB',w,H,8,2,0,0,0))+k(b'IDAT',zlib.compress(b''.join(bytes(1)+x[i*w*3:(i+1)*w*3] for i in range(H))))+k(b'IEND',b'');open(sys.argv[2],'wb').write(png)" %i %o
MimeType=model/vnd.3dm;application/x-wine-extension-3dm;
EOF

refresh
# registration alone only adds an "Open With" entry; this makes it the default
xdg-mime default serpentine3d.desktop application/x-serpentine3d \
    2>/dev/null || true
command -v desktop-file-validate > /dev/null \
    && desktop-file-validate "$DESKTOP_FILE"

echo "Installed. Search for 'Serpentine3D' in Activities;"
echo ".serp files now open with it from the file manager."
