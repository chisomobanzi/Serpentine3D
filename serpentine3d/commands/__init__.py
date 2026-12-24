"""Command registry: importing this package registers all built-in commands."""

from . import (  # noqa: F401
    base, boolean, camera_cmds, capture, curves, deform_cmds, drafting,
    edit, file,
    help_cmd, organize,
    select, solids,
    solids_edit, subd, surfaces, surfaces2,
    transform,
    view,
)
from .base import (  # noqa: F401
    CommandContext, CommandProcessor, all_commands, command, completions,
    resolve,
)
