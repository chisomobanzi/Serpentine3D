"""File commands: save, open, import, export, new.

Each opens the window's file chooser by default and keeps its typed path
request when run with ``--headless`` or through the API.
"""

import os

from .. import fileio
from .base import FileReq, OptionReq, SelectReq, command, has_text_editor


def _expand(path: str) -> str:
    return os.path.abspath(os.path.expanduser(path.strip()))


def _thumbnail(ctx) -> bytes | None:
    return viewport_thumbnail(ctx.viewport)


def viewport_thumbnail(vp) -> bytes | None:
    """A small viewport grab embedded in the .serp container, and what a
    file manager shows for the file (#257)."""
    if vp is None or not vp.isVisible():
        return None
    try:
        from PySide6.QtCore import QBuffer, Qt
        img = vp.grabFramebuffer().scaled(
            256, 256, Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation)
        buf = QBuffer()
        buf.open(QBuffer.OpenModeFlag.WriteOnly)
        img.save(buf, "PNG")
        return bytes(buf.data())
    except Exception:                                  # noqa: BLE001
        return None


@command("save", mutates=False)
def cmd_save(ctx):
    """Save the model to a file, as .serp unless you name another format."""
    default = getattr(ctx, "current_path", None) or "~/untitled.serp"
    path = yield FileReq("Save as (.serp or .3dm path)", default=default,
                         save=True, title="Save model",
                         filters=fileio.export_filter())
    path = _expand(path)
    # Only a name with no writable extension gets the native one: typed
    # "out.3dm" used to become out.3dm.serp, so saving to Rhino needed
    # the menus (#5).
    if os.path.splitext(path)[1].lower() not in fileio.EXPORT_EXTS:
        path += ".serp"
    fileio.export_file(ctx.scene, path, thumbnail=_thumbnail(ctx))
    ctx.current_path = path
    if ctx.window is not None:
        ctx.window.mark_saved()
    ctx.echo(f"Saved {len(ctx.scene.all())} object(s) to {path}")


@command("open", mutates=True)
def cmd_open(ctx):
    """Open a model file in place of the one you are working on."""
    path = yield FileReq("File to open (.serp)", title="Open model",
                         filters=fileio.import_filter())
    path = _expand(path)
    if not os.path.exists(path):
        ctx.echo(f"File not found: {path}")
        return
    notes = []
    fileio.import_file(ctx.scene, path, replace=True, notes=notes)
    ctx.current_path = path if path.endswith(".serp") else None
    ctx.echo(f"Opened {path}: {len(ctx.scene.all())} object(s)"
             + "".join(f", {note}" for note in notes) + ".")
    if ctx.viewport:
        ctx.viewport.zoom_extents()


@command("import", aliases=("imp",), mutates=True, space="any")
def cmd_import(ctx):
    """Bring a model file or a picture into the current model."""
    path = yield FileReq("File to import (model or image)", title="Import",
                         filters=fileio.import_filter(pictures=True))
    path = _expand(path)
    if os.path.splitext(path)[1].lower() in fileio.PICTURE_EXTS:
        from .view import place_picture
        yield from place_picture(ctx, path)
        return
    if not os.path.exists(path):
        ctx.echo(f"File not found: {path}")
        return
    notes = []
    n = fileio.import_file(ctx.scene, path, notes=notes)
    ctx.echo(f"Imported {n} object(s) from {os.path.basename(path)}"
             + "".join(f", {note}" for note in notes) + ".")
    # Fit the view for the person who asked; a script or an assistant
    # driving the command headless leaves the modeller's camera alone.
    if ctx.viewport and has_text_editor(ctx):
        ctx.viewport.zoom_extents()


@command("export", aliases=("exp",), mutates=False)
def cmd_export(ctx):
    """Export all or selected objects to STEP, 3DM, OBJ, STL and more."""
    scope = yield OptionReq("Export", options=["All", "Selected"],
                            default="All")
    ids = None
    if scope == "Selected":
        objs = yield SelectReq("Select objects to export")
        ids = [o.id for o in objs]
    path = yield FileReq("Export path (.step/.stp/.obj/.serp)",
                         default="~/untitled.step", save=True,
                         title="Export model", filters=fileio.export_filter())
    path = _expand(path)
    fileio.export_file(ctx.scene, path, only_ids=ids)
    ctx.echo(f"Exported to {path}")


@command("setdefaultapp", label="Set default app", mutates=False)
def cmd_setdefaultapp(ctx):
    """Make Serpentine3D the default application for .serp files."""
    from ..utils import file_assoc
    _, message = file_assoc.make_default()
    ctx.echo(message)
    yield from ()


@command("new", mutates=True)
def cmd_new(ctx):
    """Clear the scene and start a new, empty model."""
    confirm = yield OptionReq("Clear the scene?", options=["Yes", "No"],
                              default="No")
    if confirm == "Yes":
        ctx.scene.clear()
        ctx.current_path = None
        ctx.echo("New document.")
    else:
        ctx.echo("Cancelled.")
