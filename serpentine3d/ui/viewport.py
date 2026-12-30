"""3D OpenGL viewport: rendering, navigation, picking."""

from __future__ import annotations

import ctypes
import math
import os
import re
import sys
import time
import traceback
from contextlib import contextmanager
from typing import NamedTuple

import numpy as np
import shiboken6
from OpenGL import GL
from PySide6.QtCore import QPoint, QRectF, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QCursor, QOpenGLContext, QPainter, QPen
from PySide6.QtOpenGLWidgets import QOpenGLWidget
from PySide6.QtWidgets import QApplication, QMessageBox, QWidget

from ..core import clipping as _clipping
from ..core import linetype as _lt
from ..core import spatial
from ..core.guides import TRACKABLE as _TRACKABLE
from ..core.tessellate import box_segments as _bbox_segments
from ..core.tessellate import merged
from ..utils import config as _cfg
from ..utils import units as _units
# Lives in utils so the launcher can set it without importing this
# module (and the kernel behind it); re-exported here for old callers.
from ..utils.glsetup import set_default_gl_format  # noqa: F401
from ..utils.glsetup import viewport_gl_format
from . import section_caps as _caps
from ..utils.math3d import (ANCHOR_NEAR, normalize,
                            ray_line_parameter, ray_plane, ray_plane_any,
                            ray_triangle_hits, translation)
from . import gpu_share, occlusion, theme
from . import stereo as _stereo
from .camera import (
    ISO_CORNERS,
    SENSORS,
    STANDARD_VIEWS,
    Camera,
    ViewHistory,
    axis_view_after_swipe,
    drag_action,
    eased,
    pose_between,
    projection_for,
)

PICK_RADIUS_PX = 7.0
# How nearly a face's plane must run along the sight line before a click
# that misses it may try its edges instead: the sine of about six degrees.
EDGE_ON_SLANT = 0.1


def same_place_tolerance(depth: float) -> float:
    """How near two hits have to be to count as the same place.

    The document's own tolerance, since that is what "the same point"
    means everywhere else in the program, and a hair of the distance
    besides: a model far from the origin is measured in numbers with
    fewer decimals to spare.

    Never as wide as half the nudge that puts a curve in front of the face
    it lies on, a thousandth of the distance: up close, a drawing in metres
    seen from a step back, the document tolerance outgrew it and a click
    on a curve asked about the face behind.
    """
    from ..core import tolerance
    depth = abs(float(depth))
    return max(min(tolerance.tol(), depth * 5e-4), depth * 1e-6)


def ids_in_the_same_place(hits) -> list[str]:
    """The ids at the front of `hits` that are all in the same place.

    `hits` is what pick_hits gives back, nearest first. More than one of
    them means a click cannot say which was meant: they are not one in
    front of the other, they are in the same spot, and no camera angle
    will separate them. One of them means the click has its answer.

    A curve lying on a face is not this: the pick puts a curve a little
    in front of what it lies on so that it can be taken at all, and that
    nudge is bigger than this tolerance. It is an answer, not a question.
    """
    if not hits:
        return []
    first = hits[0][0]
    tol = same_place_tolerance(first)
    return [obj_id for depth, obj_id in hits if depth - first <= tol]


# How long the left button has to sit still before the objects under it are
# offered as a list instead of picked. Long enough that no ordinary click
# ever reaches it, short enough that you do not wonder whether it is coming.
HOLD_TO_CHOOSE_MS = 350
# How long turning to a named view takes, in milliseconds. Long enough to
# see which way the model went, short enough that nobody waits for it.
# Settable as display.view_transition_ms; 0 turns it off.
VIEW_FLIGHT_MS = 180.0

# Two edges this close to each other on screen are both taken to be under the
# cursor, and the one in front wins. Without a band, depth alone would let an
# edge seven pixels away steal a click aimed squarely at one you can see; with
# it, only edges you could plausibly have meant compete, and among those the
# front-most is the one you meant.
PICK_DEPTH_BAND_PX = 4.0

# How far forward an edge is treated as sitting when it is weighed against a
# face. An edge borders the face it lies on, so on depth alone the two are
# level and the face, being the larger target, would take every click. A
# thousandth of the distance is enough to settle that, and far too little to
# reach a face that is genuinely in front.
EDGE_PICK_BIAS = 0.999

# Control points are drawn as squares a few pixels across, so they are aimed
# at rather than pointed at and get a wider reach than an edge does.
CV_PICK_RADIUS_PX = 8.0

# which end of a bounding box each of its eight corners takes per axis
_BOX_CORNERS = np.array([(x, y, z) for x in (False, True)
                         for y in (False, True)
                         for z in (False, True)])

# Half-width of a control point marker, in pixels. A held one is drawn larger
# because the gumball stands on top of it and a marker the size of the rest
# vanishes under the middle of it.
CV_MARK_PX = 4.0
CV_HELD_PX = 5.5
EDGE_PICK_PX = 4.5        # a picked edge, wide enough to call feedback
EDGE_PICK_HALO_PX = 7.0   # the dark rim under it


def cv_marker_size(points, eye, width, height, half_px):
    """World half-widths that draw `half_px` pixels either side of each point.

    A marker measured in world units changes size as you move: in perspective
    the far end of a curve gets points you can barely see while the near end
    gets ones the size of the model. What is wanted is a fixed size on the
    glass, so it is worked out per point, from how many pixels one world unit
    across the screen carries there.
    """
    right, _up = eye.right_up()
    pts = np.asarray(points, float).reshape(-1, 3)
    here = eye.project(pts, width, height)
    over = eye.project(pts + right, width, height)
    px = np.hypot(over[:, 0] - here[:, 0], over[:, 1] - here[:, 1])
    return half_px / np.maximum(px, 1e-9)


def _marker_depths(mvp, points, distance):
    """Clip w gives each point's forward depth in the anchored draw matrix.

    Parallel views and previews without a projection use the same scale
    everywhere.
    """
    if mvp is not None and mvp[3, :3].any():
        return points @ mvp[3, :3] + mvp[3, 3]
    return np.full(len(points), distance, np.float32)


def _cv_corners(points, right, up, half):
    """The four corners of a screen-facing square round each point."""
    pts = np.asarray(points, float).reshape(-1, 3)
    half = np.asarray(half, float).reshape(-1, 1)
    dx = np.asarray(right, float) * half
    dy = np.asarray(up, float) * half
    return pts - dx - dy, pts + dx - dy, pts + dx + dy, pts - dx + dy


def cv_marker_quads(points, right, up, half):
    """Filled screen-facing squares round each point, as triangles (N*6, 3).

    Built on the camera's own right and up rather than world X and Y. The
    markers used to be two arms along the world axes, which is a cross only
    when you happen to be looking down Z: from anywhere near the horizon both
    arms lie edge-on and the marker collapses into the curve it sits on.
    """
    a, b, c, d = _cv_corners(points, right, up, half)
    return np.stack([a, b, c, a, c, d], axis=1).reshape(-1, 3)


def cv_marker_outline(points, right, up, half):
    """The four sides of each square, as line segments (N*8, 3)."""
    a, b, c, d = _cv_corners(points, right, up, half)
    return np.stack([a, b, b, c, c, d, d, a], axis=1).reshape(-1, 3)


# How long the view has to sit still before the next move counts as a new
# thing you did rather than more of the last one. Long enough to cover the
# gap between two wheel clicks, short enough that two deliberate moves are
# two steps back.
VIEW_SETTLE = 0.5

# Length of a direction arrow, in pixels, and the head as a fraction of it.
# ARROW_COUNT is how many go on a curve, and roughly how many on each face of
# a surface: enough to see the run at a glance, few enough to see through.
ARROW_PX = 22.0
# A clipping plane's own arrow, longer than a direction arrow so it reads as
# a property of the whole plane rather than of the edge it happens to start
# near, and fixed on the glass for the same reason theirs is.
CLIP_ARROW_PX = 52.0
# Seen head on, the clipping plane's arrow runs into the glass and shows as
# a dot, so a ring with a cross or a dot in it stands in for it, this many
# pixels in radius. It comes in once the arrow is within about twenty degrees
# of the line of sight and the arrow goes out within about fifteen, so as a
# view turns there is always one or the other, and briefly both.
CLIP_MARK_PX = 16.0
CLIP_MARK_LINE_PX = 2.5
CLIP_MARK_SLANT = 0.35
CLIP_ARROW_MIN_SLANT = 0.25
ARROW_COUNT = 12
ARROW_HEAD = 0.34
ARROW_BARB = 0.17


def arrow_segments(points, dirs, fwd, right, length):
    """Little arrows standing at `points`, as line segments (N*6, 3).

    Six points per arrow: the shaft, then a barb either side of the tip. The
    barbs are swung out along whichever way across the arrow faces the camera,
    so the head still reads when the arrow runs straight at you, which is
    exactly the case that matters for a surface normal on the surface you are
    looking at.
    """
    pts = np.asarray(points, float).reshape(-1, 3)
    d = np.asarray(dirs, float).reshape(-1, 3)
    d = d / np.maximum(np.linalg.norm(d, axis=1, keepdims=True), 1e-12)
    ln = np.asarray(length, float).reshape(-1, 1)
    tip = pts + d * ln
    side = np.cross(d, np.asarray(fwd, float))
    flat = np.linalg.norm(side, axis=1, keepdims=True)
    # end-on, so there is no across to speak of: any direction square to the
    # arrow will do, and the camera's own right is square to it by definition
    side = np.where(flat < 1e-6, np.asarray(right, float),
                    side / np.maximum(flat, 1e-12))
    back = tip - d * ln * ARROW_HEAD
    barb = side * ln * ARROW_BARB
    return np.stack([pts, tip,
                     tip, back + barb,
                     tip, back - barb], axis=1).reshape(-1, 3)

MESH_VERT = """
#version 330 core
layout(location=0) in vec3 pos;
layout(location=1) in vec3 nrm;
layout(location=2) in float curv;
uniform mat4 uMVP;
uniform mat4 uView;
out vec3 vNormal;
out vec3 vPosView;
out float vCurv;
out float vWorldZ;
uniform vec3 uColor;
uniform float uAlpha;
flat out vec4 vColor;
uniform int uClipCount;
uniform vec4 uClips[4];
out float gl_ClipDistance[4];
void main() {
    gl_Position = uMVP * vec4(pos, 1.0);
    for (int i = 0; i < uClipCount; ++i)
        gl_ClipDistance[i] = dot(uClips[i], vec4(pos, 1.0));

    vNormal = mat3(uView) * nrm;
    vPosView = (uView * vec4(pos, 1.0)).xyz;
    vCurv = curv;
    vWorldZ = nrm.z;
    vColor = vec4(uColor, uAlpha);
}
"""

MESH_FRAG = """
#version 330 core
in vec3 vNormal;
in vec3 vPosView;
in float vCurv;
in float vWorldZ;
// Move the per-draw color through the vertex stage. On Zink, reading
// these uniforms in this fragment shader can produce gray or see-through triangles.
flat in vec4 vColor;
#define uColor vColor.rgb
#define uAlpha vColor.a
uniform int uZebra;
uniform int uDraft;         // 1 = draft-angle analysis
uniform float uDraftCos;    // cos(90deg - required draft)
uniform float uCurvRange;   // >0 enables curvature false-colour
uniform int uRendered;      // 1 = environment-lit rendered mode
uniform mat4 uMVP;
uniform float uMetallic;
uniform float uRoughness;
uniform int uFlat;          // 1 = a flat mark (a solid hatch): no lighting
out vec4 frag;
""" + occlusion.SAMPLE + """
void main() {
    if (uFlat == 1) {
        frag = vec4(uColor, uAlpha);
        return;
    }
    vec3 n = normalize(vNormal);
    if (!gl_FrontFacing) n = -n;
    vec3 l = normalize(-vPosView);
    float diff = max(dot(n, l), 0.0);
    if (uCurvRange > 0.0) {
        float t = clamp(vCurv / uCurvRange * 0.5 + 0.5, 0.0, 1.0);
        vec3 cold = vec3(0.15, 0.35, 0.9);
        vec3 flat_ = vec3(0.25, 0.8, 0.35);
        vec3 hot = vec3(0.95, 0.25, 0.2);
        vec3 cc = t < 0.5 ? mix(cold, flat_, t * 2.0)
                          : mix(flat_, hot, (t - 0.5) * 2.0);
        frag = vec4(cc * (0.45 + 0.55 * diff), uAlpha);
        return;
    }
    if (uDraft == 1) {
        // world-space normal ~ view-space transformed back is overkill:
        // use the mesh normal via uView inverse-free trick — pass world
        // normals: vNormal is view-space, so compare against view up of
        // world +Z transformed. Instead we approximate with vWorldN.
        float c = vWorldZ;                  // world normal z component
        vec3 col;
        if (c < -0.02)      col = vec3(0.85, 0.25, 0.2);    // undercut
        else if (c < uDraftCos) col = vec3(0.3, 0.5, 0.9);  // needs draft
        else                col = vec3(0.35, 0.8, 0.4);     // ok
        frag = vec4(col * (0.45 + 0.55 * diff), uAlpha);
        return;
    }
    if (uZebra == 1) {
        // stripes follow the reflection direction: any kink in the surface
        // shows as a jag in the stripes
        vec3 r = reflect(normalize(vPosView), n);
        float band = sin(40.0 * r.y);
        float stripe = smoothstep(-0.06, 0.06, band);
        vec3 zebra = mix(vec3(0.06), vec3(0.95), stripe);
        frag = vec4(zebra * (0.55 + 0.45 * diff), uAlpha);
        return;
    }
    if (uRendered == 1) {
        // Broad studio sources. Parallel rays share a viewing direction,
        // even when the eye is far from the model or behind a face.
        if (vec3(uMVP[0].w, uMVP[1].w, uMVP[2].w) == vec3(0.0))
            l = vec3(0.0, 0.0, 1.0);
        vec3 key = normalize(vec3(-0.56, 0.80, 0.52));
        vec3 fill = normalize(vec3(0.74, 0.36, 0.02));
        float dk = max(0.0, (dot(key, n) + 0.25) / 1.25);
        float df = max(0.0, (dot(fill, n) + 0.4) / 1.4);
        vec3 bounce = mix(vec3(0.11, 0.109, 0.105), vec3(0.29, 0.31, 0.35),
                          n.y * 0.5 + 0.5);
        vec3 light = bounce + vec3(0.88, 0.86, 0.84) * dk
                            + vec3(0.17, 0.21, 0.27) * df;

        // Reflect two tall strip lights and an overhead panel. Rough
        // surfaces spread their reflections over a wider angle.
        vec3 r = reflect(-l, n);
        float rough = clamp(uRoughness, 0.04, 1.0);
        float width = 0.06 + 0.52 * rough;
        float sky = smoothstep(-width, width, r.y - 0.2);
        vec2 dir = r.xz * inversesqrt(dot(r.xz, r.xz) + 0.02);
        float left = smoothstep(0.92 - width * 1.35, 0.97 + width * 0.90,
                                dot(dir, vec2(-0.8, 0.6)));
        float rim = smoothstep(0.97 - width * 0.9, 0.99 + width * 0.74, dir.x);
        vec3 env = mix(vec3(0.065, 0.06, 0.05), vec3(0.31, 0.34, 0.40), sky);
        env += (vec3(1.55, 1.48, 1.40) * left + vec3(1.12, 1.22, 1.35) * rim)
               * (1.0 - 0.83 * rough);
        float top = max(dot(r, normalize(vec3(-0.32, 1.0, 0.07))), 0.0);
        env += 1.45 * pow(top, 8.0) * (1.0 - 0.80 * rough);
        env += 1.8 * pow(max(dot(r, key), 0.0), 18.0) * (1.0 - rough);

        // Approximate linear light with gamma 2. Keep a little direct
        // light in cavities, then roll bright highlights gently into white.
        vec3 base = uColor * uColor;
        float fresnel = pow(1.0 - clamp(dot(n, l), 0.0, 1.0), 5.0);
        vec3 spec = mix(mix(vec3(0.042), base, uMetallic), vec3(1.0),
                        fresnel * (1.0 - 0.70 * rough));
        float visibility = ambientVisibility(vPosView, n);
        vec3 diffuse = base * (1.0 - uMetallic) * light;
        vec3 c = sqrt(diffuse + spec * env) * mix(0.12, 1.0, visibility);
        vec3 over = max(c - 0.82, vec3(0.0));
        c = min(c, vec3(0.82)) + 0.18 * over / (over + 0.18);
        frag = vec4(c, uAlpha);
        return;
    }
    vec3 base = uColor * (0.30 + 0.70 * diff);
    float spec = pow(max(dot(reflect(-l, n), l), 0.0), 48.0) * 0.18;
    frag = vec4(base + vec3(spec), uAlpha);
}
"""

LINE_VERT = """
#version 330 core
layout(location=0) in vec3 pos;
uniform mat4 uMVP;
uniform int uClipCount;
uniform vec4 uClips[4];
out float gl_ClipDistance[4];
void main() {
    gl_Position = uMVP * vec4(pos, 1.0);
    for (int i = 0; i < uClipCount; ++i)
        gl_ClipDistance[i] = dot(uClips[i], vec4(pos, 1.0));
}
"""

LINE_FRAG = """
#version 330 core
uniform vec4 uColor;
out vec4 frag;
void main() { frag = uColor; }
"""

# An isocurve's points lie on the exact surface, and each carries how far
# it is, along the normal, to the plane of the flat triangle drawn there.
# Where the surface dips away from the eye that triangle stands in front of
# the point and hid the line in dashes (#168), so each point is drawn at
# whichever end is nearer the eye: on the surface, or on its triangle,
# which the face's push back lets the line win. Seen square on, the two
# are the same spot on screen, so the line keeps the surface's shape. It
# comes nearer again by the gap between them, so a piece of line crossing
# from one triangle to the next keeps clear of the crease; nothing further
# behind than that shows through.
ISO_VERT = """
#version 330 core
layout(location=0) in vec3 pos;
layout(location=1) in vec3 lift;
uniform mat4 uMVP;
uniform int uClipCount;
uniform vec4 uClips[4];
out float gl_ClipDistance[4];
void main() {
    vec4 on = uMVP * vec4(pos, 1.0);
    vec4 up = uMVP * vec4(pos + lift, 1.0);
    float zOn = on.z / on.w, zUp = up.z / up.w;
    bool nearer = zUp < zOn;
    vec3 p = nearer ? pos + lift : pos;
    gl_Position = nearer ? up : on;
    gl_Position.z -= abs(zUp - zOn) * gl_Position.w;
    for (int i = 0; i < uClipCount; ++i)
        gl_ClipDistance[i] = dot(uClips[i], vec4(p, 1.0));
}
"""

# A scan's points: colour rides on the vertex, the size is pixels, and a
# selected cloud is tinted towards the selection colour on the card rather
# than recoloured point by point on the CPU.
POINT_VERT = """
#version 330 core
layout(location=0) in vec3 pos;
layout(location=1) in vec3 rgb;
uniform mat4 uMVP;
uniform float uPointSize;
uniform int uClipCount;
uniform vec4 uClips[4];
out vec3 vColor;
out float gl_ClipDistance[4];
void main() {
    gl_Position = uMVP * vec4(pos, 1.0);
    gl_PointSize = uPointSize;
    for (int i = 0; i < uClipCount; ++i)
        gl_ClipDistance[i] = dot(uClips[i], vec4(pos, 1.0));
    vColor = rgb;
}
"""

POINT_FRAG = """
#version 330 core
in vec3 vColor;
uniform vec3 uColor;        // the object's colour when points carry none
uniform float uColorMix;    // 0 = vertex colour, 1 = uColor
out vec4 frag;
void main() { frag = vec4(mix(vColor, uColor, uColorMix), 1.0); }
"""

THICK_VERT = """
#version 330 core
layout(location=0) in vec3 pos;      // this end of the segment
layout(location=1) in vec3 other;    // the far end
layout(location=2) in float side;    // +1 / -1 across the line
uniform mat4 uMVP;
uniform vec2 uViewport;              // pixels
uniform float uWidthPx;
uniform int uClipCount;
uniform vec4 uClips[4];
out float gl_ClipDistance[4];
void main() {
    for (int i = 0; i < uClipCount; ++i)
        gl_ClipDistance[i] = dot(uClips[i], vec4(pos, 1.0));

    vec4 p = uMVP * vec4(pos, 1.0);
    vec4 q = uMVP * vec4(other, 1.0);
    vec2 half_vp = uViewport * 0.5;
    vec2 sp = p.xy / p.w * half_vp;
    vec2 sq = q.xy / q.w * half_vp;
    vec2 dir = sq - sp;
    float len = length(dir);
    vec2 n = len > 1e-4 ? vec2(-dir.y, dir.x) / len : vec2(1.0, 0.0);
    sp += n * side * uWidthPx * 0.5;
    gl_Position = vec4(sp / half_vp * p.w, p.z, p.w);
}
"""

TEX_VERT = """
#version 330 core
layout(location=0) in vec3 pos;
layout(location=1) in vec2 uv;
uniform mat4 uMVP;
out vec2 vUV;
void main() { gl_Position = uMVP * vec4(pos, 1.0); vUV = uv; }
"""

TEX_FRAG = """
#version 330 core
in vec2 vUV;
uniform sampler2D uTex;
uniform float uAlpha;
out vec4 frag;
void main() {
    vec4 picture = texture(uTex, vUV);
    frag = vec4(picture.rgb, picture.a * uAlpha);
}
"""

BG_VERT = """
#version 330 core
layout(location=0) in vec2 pos;
out float vY;
void main() { vY = pos.y * 0.5 + 0.5; gl_Position = vec4(pos, 0.999, 1.0); }
"""

BG_FRAG = """
#version 330 core
in float vY;
uniform vec3 uTop;
uniform vec3 uBottom;
out vec4 frag;
void main() { frag = vec4(mix(uBottom, uTop, vY), 1.0); }
"""

# Raytraced mode's frame, stretched over the pane on the background's quad.
# Frames arrive top row first, so v runs down the screen rather than up.
LIVE_VERT = """
#version 330 core
layout(location=0) in vec2 pos;
out vec2 vUV;
void main() {
    vUV = vec2(pos.x * 0.5 + 0.5, 0.5 - pos.y * 0.5);
    gl_Position = vec4(pos, 0.999, 1.0);
}
"""

LIVE_FRAG = """
#version 330 core
in vec2 vUV;
uniform sampler2D uTex;
out vec4 frag;
void main() { frag = texture(uTex, vUV); }
"""


OPENGL_NEEDED = (3, 3)          # the shaders are GLSL 3.30 core


def opengl_shortfall(version, has_shaders: bool) -> str | None:
    """What to tell someone whose OpenGL cannot run the viewport, or None.

    `version` is the driver's GL_VERSION string. A context with no shader
    entry points (Windows' GDI GL 1.1 in a VM, say) is too old whatever it
    says; one with them is too old below 3.3, as Virgl's 2.1 in an Android
    Linux container is (#224). None when the version is new enough or
    cannot be read: the driver's own words then say more.
    """
    text = (version.decode(errors="replace") if isinstance(version, bytes)
            else version or "").strip()
    if has_shaders:
        found = re.match(r"(OpenGL ES )?(\d+)\.(\d+)", text)
        if found is None:
            return None
        es, major, minor = found.groups()
        if not es and (int(major), int(minor)) >= OPENGL_NEEDED:
            return None
    if text:
        named = text if text.startswith("OpenGL") else f"OpenGL {text}"
        got = f"this system only provides {named}"
    else:
        got = "no capable OpenGL driver was found"
    return (f"Serpentine3D needs OpenGL 3.3, but {got}.\n\n"
            "Update your GPU drivers. In a virtual machine, enable 3D "
            "acceleration. Over remote desktop, or in an Android Linux "
            "container with Virgl, switch to Mesa's software renderer "
            "(llvmpipe), which provides 3.3.")


def _gl_version():
    """The context's GL_VERSION string, or None if it will not say."""
    try:
        return GL.glGetString(GL.GL_VERSION)
    except Exception:                                         # noqa: BLE001
        return None


class ShaderError(RuntimeError):
    """The driver refused one of the viewport's shaders."""


def _compile(vert_src: str, frag_src: str) -> int:
    def sh(kind, src):
        s = GL.glCreateShader(kind)
        GL.glShaderSource(s, src)
        GL.glCompileShader(s)
        if not GL.glGetShaderiv(s, GL.GL_COMPILE_STATUS):
            raise ShaderError(GL.glGetShaderInfoLog(s).decode())
        return s

    prog = GL.glCreateProgram()
    vs, fs = sh(GL.GL_VERTEX_SHADER, vert_src), sh(GL.GL_FRAGMENT_SHADER, frag_src)
    GL.glAttachShader(prog, vs)
    GL.glAttachShader(prog, fs)
    GL.glLinkProgram(prog)
    if not GL.glGetProgramiv(prog, GL.GL_LINK_STATUS):
        raise ShaderError(GL.glGetProgramInfoLog(prog).decode())
    GL.glDeleteShader(vs)
    GL.glDeleteShader(fs)
    return prog


def _dashed_edge_segments(mesh, pattern, scale):
    """Rebuild the object's edge segments as dash segments: regroup the
    flattened GL_LINES back into per-edge polylines (via edge_of_segment) and
    run each through the linetype dasher.

    In the mesh's own coordinates, in and out, because that is what the
    buffers take: a dash pattern is measured along a polyline and does
    not care where the polyline is, and handing back the world's numbers
    here would put a far object twice as far away as it is.
    """
    from ..core.linetype import dash_polyline
    segs = mesh.local_edges
    eos = getattr(mesh, "edge_of_segment", None)
    if eos is None or not len(segs):
        return segs
    out = []
    eos = np.asarray(eos)
    for edge_id in np.unique(eos):
        es = segs[eos == edge_id]                 # (n, 2, 3) in edge order
        poly = np.vstack([es[:, 0, :], es[-1:, 1, :]])
        out.extend(dash_polyline(poly, pattern, scale))
    if not out:
        return np.zeros((0, 2, 3), np.float32)
    return np.ascontiguousarray(out, np.float32)


# Vertex attribute layouts, as (location, floats, stride, byte offset).
# Two shapes cover everything drawn: bare positions, and the seven-float
# vertex the shaded and wide-line shaders both read.
_POINT_ATTRS = ((0, 3, 0, 0),)
_ISO_ATTRS = ((0, 3, 24, 0), (1, 3, 24, 12))      # position, then lift
_WIDE_ATTRS = ((0, 3, 28, 0), (1, 3, 28, 12), (2, 1, 28, 24))

# What can share a draw call. A mesh past the triangle limit keeps its own,
# which is no loss: the call is nothing beside the triangles, and merging it
# would hold it on the card twice.
BATCH_KINDS = frozenset(("solid", "surface", "compound", "curve", "mesh"))
BATCH_MAX_TRIANGLES = 2048
# A run is cut where a mesh's serial says to rather than every so many
# objects: a cut by position would move every batch after a deleted object,
# and they would all have to go up again. This way one change costs one batch.
BATCH_CUT_EVERY = 64
BATCH_MAX_OBJECTS = 256
# Draws a batch can go unused before its buffers are given back. Not one:
# each detail on a sheet is a draw with its own idea of what is shown.
BATCH_KEEP_DRAWS = 256


def _back_to_front(centres, valid, eye):
    """Indices ordering objects farthest from `eye` first.

    Translucency composites correctly only back to front. One subtraction
    over the whole frame rather than a norm per object: on a large drawing
    this ran thousands of times a frame, in every viewport, to reorder
    objects that had not moved.

    Objects whose bounds are not known yet score zero, which puts them last,
    where they sorted when the key was worked out per object. The sort is
    stable, so the draw_order the list arrives in survives a tie — an
    unstable one would let coincident faces swap places between frames.
    """
    keys = np.zeros(len(centres))
    if len(centres) and valid.any():
        keys[valid] = -np.linalg.norm(centres[valid] - eye, axis=1)
    return np.argsort(keys, kind="stable")


def _thick_arrays(segments):
    """Per-segment quads for the screen-space wide-line shader.

    Vertex layout: pos(3) other(3) side(1) — each corner carries its own end
    of the segment, the far end, and which side to be offset to. The shader
    does the widening, which is why the width can be in pixels.
    """
    segs = segments.astype(np.float32)
    n = len(segs)
    a, b = segs[:, 0], segs[:, 1]
    # quad = A+n, A-n, B-n, B+n
    verts = np.empty((n, 4, 7), np.float32)
    verts[:, 0, :3] = a
    verts[:, 0, 3:6] = b
    verts[:, 0, 6] = 1.0
    verts[:, 1, :3] = a
    verts[:, 1, 3:6] = b
    verts[:, 1, 6] = -1.0
    verts[:, 2, :3] = b
    verts[:, 2, 3:6] = a
    verts[:, 2, 6] = 1.0
    verts[:, 3, :3] = b
    verts[:, 3, 3:6] = a
    verts[:, 3, 6] = -1.0
    idx = (np.arange(n, dtype=np.uint32)[:, None] * 4
           + np.array([0, 1, 2, 0, 2, 3], np.uint32)[None, :]).ravel()
    return verts.reshape(-1, 7), idx


# The GPU draws in float32, whose grid is 8mm wide at 100,000 units and
# 6cm at a million: a survey that far out reads slightly wrong, and the
# world-to-eye subtraction inside one absolute MVP re-rounds every frame
# the camera moves, which is the swimming you see when you orbit it. So
# a far mesh is uploaded relative to an anchor near it, and the anchor
# is folded back into each matrix in float64, where the subtraction
# costs nothing, just before the cast. Near the origin the anchor is
# None and every object shares the frame's one float32 matrix, which is
# what keeps _set_mvp's one-upload-per-frame behaviour on the scenes
# that never had the problem.
#
# A mesh that keeps its coordinates as offsets (core/tessellate.py) has
# already done the subtracting, so its anchor is simply where it sits and
# the offsets go to the card untouched. ANCHOR_NEAR is what is left for
# the meshes near home that hold the world's own numbers.


def mesh_anchor(mesh):
    """Where a mesh's data is uploaded relative to, or None near home.

    A mesh that keeps its coordinates as offsets has already answered
    this: it is where it sits, and the offsets are what goes to the card
    as they are. One that holds the world's own numbers, which is every
    mesh near home, is uploaded as it always was.
    """
    if getattr(mesh, "far", False):
        return np.asarray(mesh.origin, float)
    b = mesh.bounds()
    if b is None:
        return None
    centre = (np.asarray(b[0], float) + np.asarray(b[1], float)) * 0.5
    if float(np.abs(centre).max()) <= ANCHOR_NEAR:
        return None
    return centre


def view_anchor(target):
    """The overlay anchor: where the camera looks, when that is far.

    Overlays — the gumball, the rubber band, control points, ghosts —
    re-upload every frame, so unlike a mesh they can share one moving
    anchor, and everything worth overlaying is near the target.
    """
    t = np.asarray(target, float)
    if float(np.abs(t).max()) <= ANCHOR_NEAR:
        return None
    return t


# The dotted frame round picked text: each dot's length and the distance
# from one dot to the next, in pixels.
TEXT_FRAME_DOT_PX = 1.5
TEXT_FRAME_DOT_GAP_PX = 6.0


def _pick_bounds(obj):
    """An object's bounds for picking: its mesh's, or for text the frame
    a click inside picks it by."""
    from ..core.text_object import TextShape
    if isinstance(obj.shape, TextShape):
        box = obj.shape.frame_box()
        return box.min(axis=0), box.max(axis=0)
    return obj.mesh.bounds()


# The last shape ghosted and what it tessellated to. A ghost is one shape
# handed to every pane in turn, and four panes tessellating it for themselves
# is four times the wait for four identical meshes, on every mouse move.
_ghost_memo = (None, None)


def _ghost_mesh(shape):
    """What a pane draws for a ghost of `shape`, or None if it will not
    tessellate. The panes only read it, so they can all have the one."""
    global _ghost_memo
    from ..core.hatch import HatchGroup, HatchShape
    from ..core.tessellate import DisplayMesh, tessellate
    if isinstance(shape, DisplayMesh):
        return shape                # already what a pane draws
    if _ghost_memo[0] is shape:     # held here, so `is` cannot be a new shape
        return _ghost_memo[1]
    drawn = shape
    if isinstance(shape, (HatchShape, HatchGroup)) and not shape.solid:
        # only its lines: the face a line hatch carries is its
        # background, and a ghost of it read as a tint over the area
        drawn = shape.drawn()
    try:
        mesh = tessellate(drawn)
    except Exception:                                      # noqa: BLE001
        mesh = None
    _ghost_memo = (shape, mesh)
    return mesh


def _forget_ghost_mesh():
    """Let go of the last ghost: it should not outlive the command."""
    global _ghost_memo, _corners_memo
    _ghost_memo = (None, None)
    _corners_memo = (None, None)


# The last ghost's triangles as corners and its lines as point pairs, by
# the ghost's serial number. Every pane paints the one ghost whenever
# anything moves, and an array's ghost is hundreds of thousands of
# triangles; it only changes when the mouse does.
_corners_memo = (None, None)


def _ghost_corners(dm):
    """A ghost's triangle corners and line ends, world coordinates, either
    one None if it has none. The panes only read them."""
    global _corners_memo
    if _corners_memo[0] != dm.uid:
        tris = (dm.vertices[dm.triangles.ravel()]
                if dm.has_faces and len(dm.triangles) else None)
        segs = (dm.edge_segments.reshape(-1, 3)
                if len(dm.edge_segments) else None)
        _corners_memo = (dm.uid, (tris, segs))
    return _corners_memo[1]


def rebased(pts, anchor):
    """Points minus the anchor, subtracted in float64, cast to float32."""
    if anchor is None:
        return np.ascontiguousarray(pts, np.float32)
    return (np.asarray(pts, np.float64) - anchor).astype(np.float32)


def uploadable(mesh, local, anchor):
    """Some of a mesh's own coordinates, ready for its buffers: a far
    mesh's offsets go as they are, a near one's are rebased like the rest."""
    if mesh.far:
        return np.ascontiguousarray(local, np.float32)
    return rebased(local, anchor)


# The display modes that fill faces solidly, and so close a cut solid with
# a cap. Wireframe has no faces to close, and ghosted ones are see-through.
CAP_MODES = ("shaded", "zebra", "curvature", "draft", "rendered")


class _GuideFrame(NamedTuple):
    """Where a pick's smart guides live: the model, a sheet's paper, or the
    model seen through a detail. Each has its own camera for measuring
    pixels, its own plane to run guides on, and its own edges."""
    key: str
    eye: object
    cplane: object
    index: object          # the SnapIndex holding the edges
    clip: list
    grid: float            # grid step for a guide's free coordinate, or 0


class DrawTarget(NamedTuple):
    """The picture the model is being drawn into, which is the pane unless
    it is a detail (#94): on a sheet, or rasterised for a PDF.

    `width` and `height` are in the pixels a line's width is given in, and
    `ratio` is how many of the picture's own pixels make one of those. A
    detail says how many of those pixels a millimetre of the sheet takes,
    `px_per_mm`, and one with a scale (a parallel view) its `scale_denom`,
    how many model units a millimetre of the sheet holds. `view` is the
    detail's id, which is what a clipping plane knows it by
    (core/clipping.py)."""
    width: float
    height: float
    ratio: float
    scale_denom: float | None = None
    px_per_mm: float | None = None
    view: str | None = None


class _CapQuad:
    """The sheet a section cap is laid on: two triangles in the plane's
    (u, v), remade only when the extent it has to reach changes."""

    def __init__(self):
        self._extent = None
        self.vao = GL.glGenVertexArrays(1)
        GL.glBindVertexArray(self.vao)
        self.vbo = GL.glGenBuffers(1)
        GL.glBindBuffer(GL.GL_ARRAY_BUFFER, self.vbo)
        GL.glBufferData(GL.GL_ARRAY_BUFFER, 6 * 2 * 4, None,
                        GL.GL_DYNAMIC_DRAW)
        GL.glEnableVertexAttribArray(0)
        GL.glVertexAttribPointer(0, 2, GL.GL_FLOAT, False, 0,
                                 ctypes.c_void_p(0))
        GL.glBindVertexArray(0)

    def draw(self, extent: float):
        GL.glBindVertexArray(self.vao)
        if extent != self._extent:
            GL.glBindBuffer(GL.GL_ARRAY_BUFFER, self.vbo)
            GL.glBufferData(GL.GL_ARRAY_BUFFER, _caps.cap_quad(extent),
                            GL.GL_DYNAMIC_DRAW)
            self._extent = extent
        GL.glDrawArrays(GL.GL_TRIANGLES, 0, 6)


def anchored(matrix, anchor):
    """The matrix with the anchor's translation folded in, as float32."""
    if anchor is None:
        return np.asarray(matrix, np.float32)
    m = np.array(matrix, np.float64)
    m[:, 3] += m[:, :3] @ anchor
    return m.astype(np.float32)


def clip_plane_frames(objects, view: str | None = None):
    """Where each clipping plane sits and which way it faces.

    One `(origin, normal, cuts)` per clipping plane, the origin at the
    middle of its rectangle and the normal pointing at the half of the model
    it takes away. Paused planes come back too, marked paused: pausing one is
    what you do while you are still deciding which way round it goes, so that
    is the moment you most want to see the answer. Asked about one `view`,
    a plane switched off in it comes back the way a paused one does
    (core/clipping.py).

    A plane the geometry cannot be read from is skipped rather than guessed
    at. This runs inside the paint.
    """
    return [(o, n, _clipping.cuts(setting, view))
            for setting, o, n in _plane_frames(objects)]


def _plane_frames(objects) -> list:
    """`(clip_plane setting, origin, normal)` for each clipping plane whose
    geometry can be read: the part of a frame that costs a trip into
    OpenCASCADE, and is the same whichever view asks."""
    from ..core import geometry as g
    frames = []
    for obj in objects:
        if not obj.clip_plane:
            continue
        try:
            face = next(iter(g.faces_of(obj.shape)))
            try:
                n = np.asarray(g.face_normal(face), float)
            except g.GeometryError:
                # A plane an earlier build turned to NURBS by scaling it,
                # saved that way: still flat, so it still cuts, read off
                # the surface itself rather than dropped.
                n = np.asarray(g.face_point_normal(face)[1], float)
            o = np.asarray(g.centroid(obj.shape), float)
        except Exception:                                  # noqa: BLE001
            continue
        frames.append((obj.clip_plane, tuple(o), tuple(n)))
    return frames


def clip_equation(origin, normal):
    """The plane as the vec4 the shader dots with each vertex.

    It keeps what comes out positive, and the half behind the normal is the
    half that comes out positive, so the normal is the direction things
    disappear in. The direction indicator points the opposite way, toward
    the visible half, matching Rhino's clipping plane convention.
    """
    n = np.asarray(normal, float)
    o = np.asarray(origin, float)
    return np.array([-n[0], -n[1], -n[2], float(np.dot(n, o))], np.float32)


def _sight_lines(camera, points):
    """The way the eye looks at each point, unit length (N, 3).

    A parallel view looks along its own direction wherever the point is; a
    perspective one looks from its eye, so a plane off to one side is seen
    at a slant even when the view is square to it.
    """
    pts = np.asarray(points, float).reshape(-1, 3)
    eye = np.asarray(camera.position, float)
    if camera.projection == "parallel":
        d = np.broadcast_to(np.asarray(camera.target, float) - eye, pts.shape)
    else:
        d = pts - eye
    return d / np.maximum(np.linalg.norm(d, axis=1, keepdims=True), 1e-12)


def _clip_arrow_slants(frames, camera):
    """For each plane, its arrow (toward the visible half), how far that
    arrow leans off the line of sight (the sine, 0 head on, 1 across the
    glass), and whether it runs away from the eye."""
    if not frames:
        return np.zeros((0, 3)), np.zeros(0), np.zeros(0, bool)
    arrows = -np.array([f[1] for f in frames], float)
    arrows /= np.maximum(np.linalg.norm(arrows, axis=1, keepdims=True), 1e-12)
    sight = _sight_lines(camera, [f[0] for f in frames])
    slant = np.linalg.norm(np.cross(arrows, sight), axis=1)
    away = np.einsum("ij,ij->i", arrows, sight) > 0
    return arrows, slant, away


def clip_normal_arrows(frames, camera, width, height):
    """The arrows for a set of clipping planes, as (segments, colour) passes.

    Paused planes are one pass and live ones another, paused first, so where
    two planes lie on top of each other the live arrow is the one you see.
    Like the direction arrows, the length is fixed on the glass rather than
    in the model, so a plane far away is still readable and a near one does
    not throw a spike across the whole viewport. An arrow running nearly
    straight at the glass is left out: it would show as a dot, and
    `clip_end_on_marks` says it better.
    """
    right, up = camera.right_up()
    fwd = np.cross(right, up)
    _arrows, slant, _away = _clip_arrow_slants(frames, camera)
    passes = []
    for enabled in (False, True):
        here = [f for f, s in zip(frames, slant)
                if f[2] is enabled and s >= CLIP_ARROW_MIN_SLANT]
        if not here:
            continue
        at = np.array([f[0] for f in here], float)
        dirs = -np.array([f[1] for f in here], float)
        length = cv_marker_size(at, camera, width, height, CLIP_ARROW_PX)
        passes.append((arrow_segments(at, dirs, fwd, right, length),
                       theme.CLIP_NORMAL if enabled
                       else theme.CLIP_NORMAL_PAUSED))
    return passes


def clip_end_on_marks(frames, camera, width, height):
    """What stands in for a clipping plane's arrow when you look along it.

    Head on, the arrow points straight into the glass or straight out of it
    and shows as a dot, so nothing said which half the plane takes away:
    from Top, a plane cutting downward looked the same as one cutting up.
    The mark is the drafting sign for a vector square to the drawing, a ring
    at the plane's middle with a cross in it when the arrow runs away from
    you (the tail of an arrow in flight) and a dot when it comes at you (the
    tip). The arrow points at the half that stays, so a cross says the plane
    takes away what lies between you and it.

    One `(kind, segments, colour)` per plane seen this way, kind "cross" or
    "dot", paused planes first as with the arrows. The ring faces the
    camera and is a fixed size on the glass, like the arrow.
    """
    right, up = camera.right_up()
    _arrows, slant, away = _clip_arrow_slants(frames, camera)
    turn = np.linspace(0.0, 2.0 * np.pi, 33)
    ring = np.stack([np.cos(turn), np.sin(turn)], axis=1)
    ring = np.stack([ring[:-1], ring[1:]], axis=1).reshape(-1, 2)
    corner = np.sqrt(0.5) * 0.62
    cross = np.array([(-1, -1), (1, 1), (-1, 1), (1, -1)], float) * corner
    # A dot drawn in lines: spokes close enough together that at the width
    # the marks are drawn they run into one another and fill.
    spin = np.arange(8) * np.pi / 8
    spoke = np.stack([np.cos(spin), np.sin(spin)], axis=1) * 0.24
    dot = np.stack([-spoke, spoke], axis=1).reshape(-1, 2)
    marks = []
    for enabled in (False, True):
        for f, s, a in zip(frames, slant, away):
            if f[2] is not enabled or s >= CLIP_MARK_SLANT:
                continue
            at = np.asarray(f[0], float)
            r = float(cv_marker_size(at, camera, width, height,
                                     CLIP_MARK_PX)[0])
            flat = np.vstack([ring, cross if a else dot]) * r
            marks.append(("cross" if a else "dot",
                          at + flat[:, :1] * right + flat[:, 1:] * up,
                          theme.CLIP_NORMAL if enabled
                          else theme.CLIP_NORMAL_PAUSED))
    return marks


def anchored_clips(clips, anchor):
    """Clip planes re-expressed around the anchor the shader dots with."""
    if anchor is None or not clips:
        return clips
    return [np.array([c[0], c[1], c[2],
                      c[3] + float(np.dot(np.asarray(c[:3], float),
                                          anchor))], np.float32)
            for c in clips]


# A scan point on the card: xyz float32 then rgb uint8 and a pad byte.
CLOUD_STRIDE = 16
# Draw every level of every visible cloud up to this many points; past it
# the finest level goes first, then the middle one. Two million points is
# a frame's worth on the integrated graphics a site laptop has.
POINT_BUDGET = 2_000_000
POINT_SIZE_PX = 2.0


def cloud_vertex_data(mesh, anchor) -> np.ndarray:
    """The interleaved bytes a point cloud uploads: (N, 16) uint8 rows of
    rebased float32 xyz, rgb, pad. White where the cloud brought no
    colour, and the draw mixes the object's colour in instead."""
    n = len(mesh.local)
    rows = np.empty((n, CLOUD_STRIDE), np.uint8)
    xyz = np.ascontiguousarray(
        mesh.local if mesh.far else rebased(mesh.vertices, anchor),
        np.float32)
    rows[:, :12] = xyz.view(np.uint8).reshape(n, 12)
    colors = mesh.cloud_colors
    if colors is None:
        rows[:, 12:15] = 255
    else:
        rows[:, 12:15] = colors
    rows[:, 15] = 0
    return rows


def cloud_level_budget(counts: list, budget: int) -> int:
    """The highest LOD level every visible cloud can draw within `budget`
    points: 2 (everything) when the total fits, else 1, else 0.

    `counts` holds each cloud's cumulative per-level counts, or None for a
    cloud with no levels, which draws whole whatever the level.
    """
    def total(level):
        return sum((c[level] if c is not None else c_all)
                   for c, c_all in counts)
    for level in (2, 1):
        if total(level) <= budget:
            return level
    return 0


_deferred_buffer_deletes = {}


def _current_share_group():
    context = QOpenGLContext.currentContext()
    return context.shareGroup() if context is not None else None


def _flush_buffer_deletes():
    """Delete retired buffers only in the group that owns their names."""
    if not _deferred_buffer_deletes:
        return
    for group in list(_deferred_buffer_deletes):
        if not shiboken6.isValid(group):
            # Destroying the group already freed its OpenGL resources.
            del _deferred_buffer_deletes[group]
    buffers = _deferred_buffer_deletes.pop(_current_share_group(), [])
    if buffers:
        GL.glDeleteBuffers(len(buffers), buffers)


class _MeshBuffers:
    """One mesh's vertex data on the GPU, shared by every viewport.

    Uploaded once and handed out through ui.gpu_share. Buffers are valid in
    every context of a share group, which is what AA_ShareOpenGLContexts
    arranges; the vertex arrays that point at them are not shareable and
    live in _GpuObject, one set per viewport.
    """

    def __init__(self, mesh, dash=None):
        self._share_group = _current_share_group()
        self.tri_vbo = self.tri_ebo = self.tri_count = 0
        self.line_vbo = self.line_count = 0
        self.thick_vbo = self.thick_ebo = self.thick_count = 0
        self.iso_vbo = self.iso_count = 0
        self.cloud_vbo = self.cloud_count = 0
        self.cloud_levels = None         # cumulative counts per LOD level
        self.cloud_colored = False       # points brought their own colour
        self.nbytes = 0                  # what this mesh costs on the GPU
        self._buffers = []
        # Everything below goes up relative to this, and the draw folds
        # it back into the matrix; see mesh_anchor above.
        self.anchor = mesh_anchor(mesh)
        if mesh.is_cloud:
            self.cloud_vbo = self._upload(GL.GL_ARRAY_BUFFER,
                                          cloud_vertex_data(mesh, self.anchor))
            self.cloud_count = len(mesh.local)
            self.cloud_levels = mesh.cloud_levels
            self.cloud_colored = mesh.cloud_colors is not None
        if mesh.has_faces:
            curv = mesh.curvature
            if len(curv) != len(mesh.local):
                curv = np.zeros(len(mesh.local), np.float32)
            # A far mesh's offsets are already what the card wants, so
            # they go up as they are: no float64 copy of a survey made
            # just to subtract from it again.
            inter = np.hstack([mesh.local if mesh.far
                               else rebased(mesh.vertices, self.anchor),
                               np.asarray(mesh.normals, np.float32),
                               np.asarray(curv, np.float32)[:, None]])
            self.tri_vbo = self._upload(GL.GL_ARRAY_BUFFER, inter)
            idx = mesh.triangles.astype(np.uint32)
            self.tri_ebo = self._upload(GL.GL_ELEMENT_ARRAY_BUFFER, idx)
            self.tri_count = idx.size
        edge_segments = mesh.local_edges
        if dash and dash[0]:                          # (pattern, scale)
            edge_segments = _dashed_edge_segments(mesh, dash[0], dash[1])
        if len(edge_segments):
            rel = (np.ascontiguousarray(edge_segments, np.float32)
                   if mesh.far else rebased(edge_segments, self.anchor))
            self.line_vbo = self._upload(GL.GL_ARRAY_BUFFER,
                                         rel.reshape(-1, 3))
            self.line_count = rel.size // 3
            flat, idx = _thick_arrays(rel)
            self.thick_vbo = self._upload(GL.GL_ARRAY_BUFFER, flat)
            self.thick_ebo = self._upload(GL.GL_ELEMENT_ARRAY_BUFFER, idx)
            self.thick_count = len(idx)
        if len(mesh.local_isos):
            pts = (np.ascontiguousarray(mesh.local_isos, np.float32)
                   if mesh.far
                   else rebased(mesh.local_isos, self.anchor)).reshape(-1, 3)
            lift = (mesh.iso_lift if len(mesh.iso_lift) == len(mesh.local_isos)
                    else np.zeros(mesh.local_isos.shape, np.float32))
            both = np.hstack([pts, np.asarray(lift, np.float32).reshape(-1, 3)])
            self.iso_vbo = self._upload(GL.GL_ARRAY_BUFFER,
                                        np.ascontiguousarray(both))
            self.iso_count = len(pts)

    def _upload(self, target, data) -> int:
        buf = GL.glGenBuffers(1)
        self._buffers.append(buf)
        self.nbytes += data.nbytes
        GL.glBindBuffer(target, buf)
        GL.glBufferData(target, data.nbytes, data, GL.GL_STATIC_DRAW)
        return buf

    def release(self):
        if self._buffers:
            if self._share_group == _current_share_group():
                GL.glDeleteBuffers(len(self._buffers), self._buffers)
            elif shiboken6.isValid(self._share_group):
                # A context-destruction callback may run while another
                # group's context is current. The same numeric ids there
                # name different buffers; wait for the owner to draw again.
                _deferred_buffer_deletes.setdefault(
                    self._share_group, []).extend(self._buffers)
        self._buffers = []
        self.nbytes = 0


class _GpuObject:
    """One viewport's vertex arrays over the shared buffers for a mesh."""

    def __init__(self, mesh, dash=None, dash_key=None, share_id=None):
        # The mesh's own serial, not id(mesh): the question "are these
        # buffers still current?" is asked after the mesh they came from may
        # have been freed, and an address gets recycled. See DisplayMesh.uid.
        self.mesh_key = mesh.uid
        self.dash_key = dash_key                  # linetype identity for cache
        # Sharing is a property of a context group, not of the whole process.
        # An embedded host or a recreated window can have a separate group.
        # Reusing another group's buffer ids can crash a native GL driver.
        self._share_key = (_current_share_group(),
                           mesh.uid if share_id is None else share_id,
                           dash_key)
        self.buffers = gpu_share.acquire(
            self._share_key, lambda: _MeshBuffers(mesh, dash))
        buf = self.buffers
        # Can go in a _Batch, as far as the mesh goes: see _batched.
        self.plain = (buf.anchor is None and not buf.cloud_count
                      and dash_key == "Continuous"
                      and not len(mesh.local_points)
                      and len(mesh.triangles) <= BATCH_MAX_TRIANGLES)
        self.tri_vao = self.tri_count = 0
        self.line_vao = self.line_count = 0
        self.thick_vao = self.thick_count = 0
        self.iso_vao = self.iso_count = 0
        self.cloud_vao = self.cloud_count = 0
        self.cloud_levels = buf.cloud_levels
        self.cloud_colored = buf.cloud_colored
        self.anchor = buf.anchor      # the drawer folds this back in
        if buf.cloud_count:
            self.cloud_vao = self._cloud_vertex_array(buf.cloud_vbo)
            self.cloud_count = buf.cloud_count
        if buf.tri_count:
            self.tri_vao = self._vertex_array(buf.tri_vbo, _WIDE_ATTRS,
                                              ebo=buf.tri_ebo)
            self.tri_count = buf.tri_count
        if buf.line_count:
            self.line_vao = self._vertex_array(buf.line_vbo, _POINT_ATTRS)
            self.line_count = buf.line_count
            self.thick_vao = self._vertex_array(buf.thick_vbo, _WIDE_ATTRS,
                                                ebo=buf.thick_ebo)
            self.thick_count = buf.thick_count
        if buf.iso_count:
            self.iso_vao = self._vertex_array(buf.iso_vbo, _ISO_ATTRS)
            self.iso_count = buf.iso_count
        GL.glBindVertexArray(0)

    @staticmethod
    def _vertex_array(vbo, attrs, ebo=0) -> int:
        """A vertex array of this viewport's own over shared buffers.

        The array records the bindings, not the data, so every viewport
        needs one even though they all point at the same vertices.
        """
        vao = GL.glGenVertexArrays(1)
        GL.glBindVertexArray(vao)
        GL.glBindBuffer(GL.GL_ARRAY_BUFFER, vbo)
        for loc, size, stride, offset in attrs:
            GL.glEnableVertexAttribArray(loc)
            GL.glVertexAttribPointer(loc, size, GL.GL_FLOAT, False, stride,
                                     ctypes.c_void_p(offset))
        if ebo:
            GL.glBindBuffer(GL.GL_ELEMENT_ARRAY_BUFFER, ebo)
        return vao

    @staticmethod
    def _cloud_vertex_array(vbo) -> int:
        """Position as floats, colour as bytes: 16 bytes a point, so a
        million points is 16 MB on the card rather than 24."""
        vao = GL.glGenVertexArrays(1)
        GL.glBindVertexArray(vao)
        GL.glBindBuffer(GL.GL_ARRAY_BUFFER, vbo)
        GL.glEnableVertexAttribArray(0)
        GL.glVertexAttribPointer(0, 3, GL.GL_FLOAT, False, CLOUD_STRIDE,
                                 ctypes.c_void_p(0))
        GL.glEnableVertexAttribArray(1)
        GL.glVertexAttribPointer(1, 3, GL.GL_UNSIGNED_BYTE, True,
                                 CLOUD_STRIDE, ctypes.c_void_p(12))
        return vao

    def release(self):
        for vao in (self.tri_vao, self.line_vao, self.iso_vao,
                    getattr(self, "thick_vao", 0),
                    getattr(self, "cloud_vao", 0)):
            if vao:
                GL.glDeleteVertexArrays(1, [vao])
        self.forget()

    def forget(self):
        """Give up the arrays without deleting them, as after a lost context.

        The names died with the context that made them and mean nothing in
        the new one. The claim on the shared buffers is a different matter:
        those live in the share group, and the mesh stays resident until the
        last viewport drawing it lets go.
        """
        self.tri_vao = self.line_vao = self.iso_vao = self.thick_vao = 0
        self.cloud_vao = 0
        gpu_share.release(self._share_key)


class _Batch:
    """A run of objects that look alike, on the GPU as one mesh.

    Drawing an object costs Python far more than it costs the card: a few
    thousand small objects spend two thirds of a frame just asking for
    themselves to be drawn. A batch asks once. `look` is what the run looks
    like in the draw under way, and is set again for every draw.

    It stands in for an object in the draw list, so `_cull` can judge it by
    the same two attributes.
    """

    mesh_ready = True

    def __init__(self, meshes, key):
        mesh = merged(meshes)
        self.gpu = _GpuObject(mesh, share_id=key)
        # Once it is on the card only its box is asked for, by `_cull`,
        # so the merged arrays go: kept, every small object in the file
        # would be held twice over.
        self.mesh = _Box(mesh.bounds())
        self.look = None
        self.last_draw = 0


class _Box:
    """A mesh's bounds and nothing else, for a batch that let its mesh go."""

    __slots__ = ("_bounds",)

    def __init__(self, bounds):
        self._bounds = bounds

    def bounds(self):
        return self._bounds


class _LineBatch:
    """Dynamic line VAO for grid / previews."""

    def __init__(self, points: np.ndarray, dynamic: bool = False):
        self.count = len(points)
        self.vao = GL.glGenVertexArrays(1)
        GL.glBindVertexArray(self.vao)
        self.vbo = GL.glGenBuffers(1)
        GL.glBindBuffer(GL.GL_ARRAY_BUFFER, self.vbo)
        usage = GL.GL_DYNAMIC_DRAW if dynamic else GL.GL_STATIC_DRAW
        data = points.astype(np.float32)
        GL.glBufferData(GL.GL_ARRAY_BUFFER, max(data.nbytes, 12), data, usage)
        GL.glEnableVertexAttribArray(0)
        GL.glVertexAttribPointer(0, 3, GL.GL_FLOAT, False, 0,
                                 ctypes.c_void_p(0))
        GL.glBindVertexArray(0)

    def update(self, points: np.ndarray):
        data = points.astype(np.float32)
        GL.glBindBuffer(GL.GL_ARRAY_BUFFER, self.vbo)
        GL.glBufferData(GL.GL_ARRAY_BUFFER, max(data.nbytes, 12), data,
                        GL.GL_DYNAMIC_DRAW)
        self.count = len(data)

    def release(self):
        GL.glDeleteVertexArrays(1, [self.vao])
        GL.glDeleteBuffers(1, [self.vbo])


class _ThickBatch:
    """Dynamic screen-space wide lines, for the picked-edge highlight.

    glLineWidth is capped at 1 on plenty of drivers, so a highlight that
    asks it for pixels is a hairline exactly where it most needs to be
    seen. This is the quad shader the object edges already fall back to,
    fed fresh segments instead of a mesh's static buffer.
    """

    def __init__(self):
        self.count = 0
        self.vao = GL.glGenVertexArrays(1)
        GL.glBindVertexArray(self.vao)
        self.vbo = GL.glGenBuffers(1)
        GL.glBindBuffer(GL.GL_ARRAY_BUFFER, self.vbo)
        GL.glBufferData(GL.GL_ARRAY_BUFFER, 28, None, GL.GL_DYNAMIC_DRAW)
        for loc, size, stride, off in _WIDE_ATTRS:
            GL.glEnableVertexAttribArray(loc)
            GL.glVertexAttribPointer(loc, size, GL.GL_FLOAT, False, stride,
                                     ctypes.c_void_p(off))
        self.ebo = GL.glGenBuffers(1)   # binds into the VAO's state
        GL.glBindBuffer(GL.GL_ELEMENT_ARRAY_BUFFER, self.ebo)
        GL.glBufferData(GL.GL_ELEMENT_ARRAY_BUFFER, 4, None,
                        GL.GL_DYNAMIC_DRAW)
        GL.glBindVertexArray(0)

    def update(self, segments):
        """(K, 2, 3) float32 world segments, quadded for the shader."""
        flat, idx = _thick_arrays(segments)
        GL.glBindVertexArray(self.vao)
        GL.glBindBuffer(GL.GL_ARRAY_BUFFER, self.vbo)
        GL.glBufferData(GL.GL_ARRAY_BUFFER, max(flat.nbytes, 28), flat,
                        GL.GL_DYNAMIC_DRAW)
        GL.glBindBuffer(GL.GL_ELEMENT_ARRAY_BUFFER, self.ebo)
        GL.glBufferData(GL.GL_ELEMENT_ARRAY_BUFFER, max(idx.nbytes, 4),
                        idx, GL.GL_DYNAMIC_DRAW)
        GL.glBindVertexArray(0)
        self.count = len(idx)

    def release(self):
        GL.glDeleteVertexArrays(1, [self.vao])
        GL.glDeleteBuffers(2, [self.vbo, self.ebo])


class _RestRing(QWidget):
    """The ring that closes round a snap the cursor is resting on.

    It says a point is about to be tracked before it is, so a pause is
    never a surprise. A widget of its own over the pane rather than part of
    the GL drawing, because it animates: redrawing a heavy model sixty
    times a second for a ring would slow the very pause it is timing.
    """

    SIZE = 30
    RADIUS = 11.0
    LEAD_S = 0.12       # a glance at a snap shows nothing at all

    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.resize(self.SIZE, self.SIZE)
        self.hide()
        self._t0 = 0.0
        self._span = 0.45
        self._popped = None          # when it closed, for the pop after
        self._tick = QTimer(self)
        self._tick.setInterval(16)
        self._tick.timeout.connect(self._step)

    @property
    def waiting(self) -> bool:
        return self._tick.isActive() and self._popped is None

    def start(self, x: float, y: float, seconds: float):
        self.move(int(round(x)) - self.SIZE // 2,
                  int(round(y)) - self.SIZE // 2)
        self._t0 = time.monotonic()
        self._span = max(seconds, 1e-3)
        self._popped = None
        self._tick.start()
        self.update()

    def pop(self):
        """The rest ran out: a quick ring outward, then gone."""
        self._popped = time.monotonic()
        if not self._tick.isActive():
            self._tick.start()
        self.show()

    def stop(self):
        self._tick.stop()
        self._popped = None
        self.hide()

    def _step(self):
        now = time.monotonic()
        if self._popped is not None and now - self._popped > 0.28:
            self.stop()
            return
        lead = now - self._t0 > self.LEAD_S
        if lead != self.isVisible():
            self.setVisible(lead)
        self.update()

    def paintEvent(self, _ev):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        gold = QColor.fromRgbF(*theme.SELECTION_COLOR)
        c = self.SIZE / 2.0
        if self._popped is not None:
            k = min(1.0, (time.monotonic() - self._popped) / 0.28)
            gold.setAlphaF(1.0 - k)
            painter.setPen(QPen(gold, 1.5))
            r = 4.0 + 10.0 * k
            painter.drawEllipse(QRectF(c - r, c - r, 2 * r, 2 * r))
            return
        k = ((time.monotonic() - self._t0 - self.LEAD_S)
             / max(self._span - self.LEAD_S, 1e-3))
        if k <= 0:
            return
        painter.setPen(QPen(gold, 1.5))
        r = self.RADIUS
        painter.drawArc(QRectF(c - r, c - r, 2 * r, 2 * r), 90 * 16,
                        -int(min(k, 1.0) * 360 * 16))


class Viewport(QOpenGLWidget):
    objectClicked = Signal(str, object)     # object id, modifiers
    emptyClicked = Signal(object)           # modifiers
    boxSelected = Signal(list, object)      # picked ids, modifiers
    pointPicked = Signal(object)            # (x, y, z) in point-input mode
    mouseWorldMoved = Signal(object)        # (x, y, z) while in point-input mode
    cvEditBegan = Signal()                  # control-point drag started
    escapePressed = Signal()
    guidesChanged = Signal()                # a point tracked, dropped, cleared
    tabPressed = Signal()                   # Tab while a point is wanted
    enterShortcut = Signal()                # right-click without dragging
    popupRequested = Signal()               # middle-click without dragging
    chordActivated = Signal(str)            # a bound mouse chord: command
    displayModeChanged = Signal()           # shaded/rendered/... changed
    cyclesWanted = Signal()                 # raytraced asked, Cycles not here
    viewChanged = Signal(str)               # named view set (top/perspective/…)
    viewSettingsChanged = Signal()          # lens, grid, frame, plane, stereo
    cameraMoved = Signal()                  # anything that moved the camera
    layoutSelectionChanged = Signal()       # sheet items picked or dropped
    detailEntered = Signal(object)           # stepped into a detail mid-command
    textEditRequested = Signal(str)          # editable model text, by id
    paperTextEditRequested = Signal(str)     # editable paper note, by id
    _tessDone = Signal()                    # a background mesh finished
    _refineDone = Signal(object)            # a finer mesh, see refine_view

    def __init__(self, scene, selection, config=None, parent=None):
        super().__init__(parent)
        # Antialiased here rather than on the default format, which every
        # window takes: see glsetup.set_default_gl_format.
        self.setFormat(viewport_gl_format())
        self.scene = scene
        self.selection = selection
        self.config = config
        self.camera = Camera()
        self._open_with_the_saved_lens()
        # The configured default, not a hardcoded one: a wireframe person
        # should not have to say so again every launch (GitHub #5). A value
        # the config carries but no mode matches means shaded, not a crash.
        mode = (config.get("display", "default_mode", default="shaded")
                if config else "shaded")
        # Nor one that starts a render: a pane is built before it has a size
        # or a window to say anything in, and settings do not offer it.
        self.display_mode = (mode if mode in self.DISPLAY_MODES
                             and mode not in self.LIVE_MODES else "shaded")
        # Isocurves and surface edges: None follows the mode, True/False is
        # the user overruling it. Kept as an override rather than a plain
        # bool so that switching mode still moves the default under someone
        # who never expressed a preference. See `shows_isocurves`.
        self._iso_override = None
        self._edge_override = None
        self._view_name = "perspective"     # last-picked named view (for HUD)
        self.iso_corner = "front right"     # where Isometric looks from
        self.grid_visible = True
        self.point_mode = False             # command wants a point click
        from ..core.cplane import CPlane
        self.cplane = CPlane()
        self._own_cplane = False            # until `cplane` says otherwise
        from .layout_view import LayoutView
        self.space = "model"                # "model" | layout id
        self._target: DrawTarget | None = None   # a detail being drawn
        # Which pane this is, to a clipping plane switched off in some
        # views (core/clipping.py). Named for the view the pane was made
        # for, and kept when it is turned to another: the window names
        # its Top, Front and Right panes, and the first pane is this.
        self.view_key = "perspective"
        self.layout_view = LayoutView(self)
        from .gumball import Gumball
        self.gumball = Gumball(self)
        from PySide6.QtWidgets import QLabel
        self._gumball_readout = QLabel(self)
        self._gumball_readout.setStyleSheet(
            "QLabel { background: rgba(20,21,24,225); color: #e6d896;"
            " border: 1px solid #4a4b52; border-radius: 4px;"
            " padding: 2px 7px; font-family: monospace; }")
        self._gumball_readout.setVisible(False)
        self._gumball_readout.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._draw_readout = QLabel(self)   # length of the rubber-band leg
        self._draw_readout.setStyleSheet(
            "QLabel { background: rgba(20,21,24,225); color: #e6d896;"
            " border: 1px solid #4a4b52; border-radius: 4px;"
            " padding: 2px 7px; font-family: monospace; }")
        self._draw_readout.setVisible(False)
        self._draw_readout.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        # What the cursor is on: the snap or the smart guide, by name. Its
        # own label above the leg's, so the number keeps its place and its
        # text, and a first point with no leg still says what it caught.
        self._pick_label = QLabel(self)
        self._pick_label.setStyleSheet(
            "QLabel { background: rgba(20,21,24,225); color: #e6e7ea;"
            " border: 1px solid #4a4b52; border-radius: 4px;"
            " padding: 2px 7px; font-family: monospace; }")
        self._pick_label.setVisible(False)
        self._pick_label.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._draw_span = None              # (from, to) of the open leg
        self._draw_frame = None             # (sides, corner) when it is a box
        self._choice_hover = None           # row the object chooser is on
        self._flashes: dict[str, float] = {}    # object id -> when it lit
        self._chooser = None                # the open chooser, if there is one
        self._hold_mods = None              # modifiers it went down with
        self._hold_timer = QTimer(self)     # how long the button has been still
        self._hold_timer.setSingleShot(True)
        self._hold_timer.setInterval(HOLD_TO_CHOOSE_MS)
        self._hold_timer.timeout.connect(self._offer_the_stack)
        self._readout_wanted = True         # only the pane under the cursor
        # The view/display chips that used to float here have moved to the
        # pane's title bar, where they no longer sit on top of the drawing.
        self.history = None                 # set by the main window
        from ..core.snaps import SnapIndex
        self.snaps = SnapIndex(scene, config)
        self._active_snap = None            # (point, kind) under cursor
        self._guide_hit = None              # the smart guide that put it there
        self._point_guide_line = None       # the command guide the pick is on
        self._meeting = None                # (base, revision, directions)
        # a cursor resting on a snap tracks it once the rest runs out
        self._rest = None                   # (key, pos, snap) being timed
        self._rest_done = None              # the key last acted on
        self._rest_timer = QTimer(self)
        self._rest_timer.setSingleShot(True)
        self._rest_timer.timeout.connect(self._rested)
        self._rest_ring = _RestRing(self)
        self.snap_base = None               # reference point for perp snap
        self.point_axis = None              # (base, axis) while axis-locked
        self.point_guides = None            # lines the pick snaps onto, but
                                            # may leave (PointReq.guides)
        self.point_frame = False            # the pick drags out a frame
        self.dir_lock = None                # (base, dir) frozen by Tab/Ctrl
        # which point the lock was taken for. Tab's base *is* that point, but
        # the elevator stands its axis up somewhere else entirely, so the
        # expiry rule cannot read it off `dir_lock`.
        self._lock_owner = None
        self.pending_points = []            # the run being drawn, if any
        self.picked_points = []             # every point picked this command
        # what the running command's points mean: "model" coordinates or
        # "paper" millimetres. Only a sheet can tell the two apart.
        self.point_space = "model"
        self.last_click_px = None           # pixel of the last object click
        self.frame_aspect = None            # cinema frame guide (e.g. 2.39)
        # Red/cyan anaglyph stereo in this pane (`stereo` command, #132).
        # How far apart the eyes stand and how the colours are shared are
        # the config's, for every pane; see stereo_settings.
        self.stereo = False
        self._anaglyph = None               # its GL half, made on first use
        self.grid_snap = bool(config.get("grid_snap")) if config else False
        self.grid_snap_step = (float(config.get("grid_snap_step",
                                                default=1.0))
                               if config else 1.0)
        self.ortho = bool(config.get("ortho")) if config else False
        self.comb_enabled: set[str] = set() # curvature combs on curves
        self.draft_angle = 3.0              # draft analysis threshold (deg)
        self._cv_cache: dict = {}
        self._dir_cache: dict = {}          # direction arrows, per mesh uid
        self.view_history = ViewHistory()   # for undoview / redoview
        self._view_last = self.camera.state()
        self._view_moved_at = 0.0
        self._cv_drag = None                # (obj_id, index, plane_pt, normal)
        self._frame_anchor = None   # overlays rebase by this; see view_anchor
        self._swipe_press = None            # where an Alt view-swipe started
        self._flight = None                 # (from, to, name, t0, secs)
        self._flight_tick = QTimer(self)
        self._flight_tick.timeout.connect(self.advance_flight)
        self._press_pos = None
        self._box_end = None
        self._box_active = False
        self._gpu: dict[str, _GpuObject] = {}
        self._batches: dict[tuple, _Batch] = {}
        self._batch_draws = 0                  # see _retire_batches
        self._grid = None
        self._grid_params = (
            int(config.get("display", "grid_extent", default=100))
            if config else 100,
            int(config.get("display", "grid_major", default=10))
            if config else 10)
        self._cam_bounds_key = None         # see _refresh_camera_bounds
        # heavy shapes tessellate off the UI thread; bbox shown meanwhile
        self._tess_pool = None                     # created on first use
        # id -> (the shape being meshed, its bbox segments)
        self._tess_pending: dict[str, tuple] = {}
        # what the GPU cache was last reconciled against; see _sync_gpu
        self._gpu_synced = None
        self._tess_epoch = 0
        # mesh uid -> centre of its bounds, for the translucency sort
        self._centre_cache: dict[str, np.ndarray] = {}
        self._tessDone.connect(self._on_tess_done,
                               Qt.ConnectionType.QueuedConnection)
        # finer meshes for what this pane is zoomed in on; see refine_view
        from .refine_view import PaneRefiner
        self._refine = PaneRefiner(self)
        self._refineDone.connect(self._refine.install,
                                 Qt.ConnectionType.QueuedConnection)
        self._preview: _LineBatch | None = None
        self._preview_data = np.zeros((0, 3))
        self._ghost = None                     # DisplayMesh of pending result
        self._ghost_picture = None             # textured pending picture
        self._inline_text_editor = None
        self._inline_text_id = None
        self._marker_points: list = []
        self._last_mouse = None
        self._mesh_prog = self._line_prog = self._bg_prog = 0
        self._occlusion = None
        self._occlusion_failed = False
        self._thick_prog = self._iso_prog = 0
        self._point_prog = 0
        self._count_prog = self._cap_prog = 0     # section caps
        self._cap_quad = None
        self._cut_lines = _caps.CutLines()       # the line round each cap
        # Point clouds: how big a point is on screen and how many the frame
        # may hold before the finer levels are dropped (display settings).
        self.point_size = float(config.get("display", "point_size",
                                           default=POINT_SIZE_PX)
                                if config else POINT_SIZE_PX)
        self.point_budget = int(config.get("display", "point_budget",
                                           default=POINT_BUDGET)
                                if config else POINT_BUDGET)
        # (level drawn, points drawn, points total) of the last frame, so
        # the status bar can say when a scan is being shown thinned
        self.cloud_lod = None
        self._max_line_width = 1.0          # real cap read back in initializeGL
        self._can_clamp_depth = True        # likewise; see _clamp_depth
        self._uloc_cache: dict = {}
        # what the GL context is already set to, so the draw loop can stop
        # re-sending it. _reset_gl_state() drops all of it.
        self._mvp_state: dict = {}
        self._bound_color: dict = {}
        self._bound_uniform: dict = {}
        self._bound_prog = -1
        self._bound_width = -1.0
        self._bg_vao = 0
        # Raytraced mode: the renderer behind it (serpentine3d.raytrace),
        # what it was last told, and the texture its frames land in.
        self._live_source = None
        self._live_closer = None        # closes it if the pane goes first
        self._live_sent_camera = None
        self._live_sent_revision = None
        self._live_latest = None        # (frame_id, samples, rgba) newest
        self._live_seen = None          # frame_id a paint was asked for
        self._live_uploaded = None      # frame_id now in the texture
        self._live_prog = 0
        self._live_tex = 0
        self._live_tex_size = (0, 0)
        self.live_refusal = ""          # why raytraced last would not start
        self._live_timer = QTimer(self)
        self._live_timer.setInterval(16)
        self._live_timer.timeout.connect(self._poll_live_tick)
        self._paint_failed = False          # a frame threw; see paintGL
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        scene.add_listener(self.update)
        selection.add_listener(self.update)

    # ---------------------------------------------------------------- GL setup

    @staticmethod
    def _cannot_draw(msg: str):
        """Say why the viewport cannot draw, and exit. Raising from
        initializeGL would surface as an unrelated shiboken error mid event
        delivery, then again from every Python override after it."""
        print(f"serp3d: {msg}", file=sys.stderr)
        QMessageBox.critical(None, "OpenGL not available", msg)
        os._exit(1)

    def initializeGL(self):
        self._uloc_cache.clear()      # programs below are about to be relinked
        self._paint_failed = False    # a new context, so a fresh go at drawing
        self._reset_gl_state()
        if not GL.glCreateProgram:
            # a legacy context (e.g. Windows GDI GL 1.1 in a VM or over
            # remote desktop) has no shader entry points
            self._cannot_draw(opengl_shortfall(_gl_version(),
                                               has_shaders=False))
        # runs again after reparenting (dock/undock) destroys the context:
        # every GPU-side cache from the old context is stale, drop it all
        self._drop_gpu_cache()
        self._grid = None
        self._occlusion = None
        self._occlusion_failed = False
        try:
            self._mesh_prog = _compile(MESH_VERT, MESH_FRAG)
            self._line_prog = _compile(LINE_VERT, LINE_FRAG)
            self._iso_prog = _compile(ISO_VERT, LINE_FRAG)
            self._thick_prog = _compile(THICK_VERT, LINE_FRAG)
            self._point_prog = _compile(POINT_VERT, POINT_FRAG)
            self._bg_prog = _compile(BG_VERT, BG_FRAG)
            self._tex_prog = _compile(TEX_VERT, TEX_FRAG)
            self._live_prog = _compile(LIVE_VERT, LIVE_FRAG)
            self._count_prog = _compile(_caps.COUNT_VERT, _caps.COUNT_FRAG)
            self._cap_prog = _compile(_caps.CAP_VERT, _caps.CAP_FRAG)
        except ShaderError as exc:
            # an old context has the entry points but not 3.3 (Virgl's
            # 2.1, #224), and says so in its version; else the driver's
            # own words are the best we have
            ver = _gl_version()
            named = (ver.decode(errors="replace") if isinstance(ver, bytes)
                     else "unknown")
            self._cannot_draw(
                opengl_shortfall(ver, has_shaders=True)
                or f"The graphics driver (OpenGL {named}) could not compile "
                   f"Serpentine3D's shaders:\n\n{str(exc).strip()}\n\n"
                   "Update your GPU drivers.")
        self._cap_quad = _CapQuad()
        self._tex_vao = GL.glGenVertexArrays(1)
        GL.glBindVertexArray(self._tex_vao)
        self._tex_vbo = GL.glGenBuffers(1)
        GL.glBindBuffer(GL.GL_ARRAY_BUFFER, self._tex_vbo)
        GL.glBufferData(GL.GL_ARRAY_BUFFER, 6 * 5 * 4, None,
                        GL.GL_DYNAMIC_DRAW)
        GL.glEnableVertexAttribArray(0)
        GL.glVertexAttribPointer(0, 3, GL.GL_FLOAT, False, 20,
                                 ctypes.c_void_p(0))
        GL.glEnableVertexAttribArray(1)
        GL.glVertexAttribPointer(1, 2, GL.GL_FLOAT, False, 20,
                                 ctypes.c_void_p(12))
        GL.glBindVertexArray(0)
        self._image_textures = {}
        # the live frame's texture went with the old context: upload again
        self._live_tex = 0
        self._live_tex_size = (0, 0)
        self._live_uploaded = None
        self._anaglyph = None               # belonged to the last context
        quad = np.array([-1, -1, 1, -1, -1, 1, 1, 1], np.float32)
        self._bg_vao = GL.glGenVertexArrays(1)
        GL.glBindVertexArray(self._bg_vao)
        vbo = GL.glGenBuffers(1)
        GL.glBindBuffer(GL.GL_ARRAY_BUFFER, vbo)
        GL.glBufferData(GL.GL_ARRAY_BUFFER, quad.nbytes, quad,
                        GL.GL_STATIC_DRAW)
        GL.glEnableVertexAttribArray(0)
        GL.glVertexAttribPointer(0, 2, GL.GL_FLOAT, False, 0,
                                 ctypes.c_void_p(0))
        GL.glBindVertexArray(0)
        self._build_grid(extent=self._grid_params[0],
                         major=self._grid_params[1])
        self._preview = _LineBatch(np.zeros((0, 3), np.float32), dynamic=True)
        self._preview_thick = _ThickBatch()
        # forward-compatible core contexts reject widths > 1.0 regardless of
        # the advertised range, so probe rather than trust the query
        self._max_line_width = 1.0
        try:
            # software GL advertises a wide range but rasterizes 1px in a
            # core profile; those edges go through the quad shader instead
            renderer = GL.glGetString(GL.GL_RENDERER) or b""
            soft = any(s in renderer for s in (b"llvmpipe", b"softpipe",
                                               b"SWR"))
            GL.glLineWidth(2.0)
            if not soft and GL.glGetError() == GL.GL_NO_ERROR:
                rng = GL.glGetFloatv(GL.GL_ALIASED_LINE_WIDTH_RANGE)
                self._max_line_width = float(rng[1])
            GL.glLineWidth(1.0)
            GL.glGetError()
        except Exception:
            pass
        GL.glEnable(GL.GL_DEPTH_TEST)
        GL.glEnable(GL.GL_MULTISAMPLE)
        GL.glEnable(GL.GL_BLEND)
        GL.glBlendFunc(GL.GL_SRC_ALPHA, GL.GL_ONE_MINUS_SRC_ALPHA)
        # the point shader sets gl_PointSize; a core profile needs telling
        try:
            GL.glEnable(GL.GL_PROGRAM_POINT_SIZE)
        except Exception:                        # noqa: BLE001
            pass
        # Depth clamp is OpenGL 3.2, but a driver told to claim more than it
        # has (MESA_GL_VERSION_OVERRIDE on a Mali phone, #224) refuses it,
        # and every frame stopped at it and left the pane black
        self._can_clamp_depth = True
        try:
            GL.glDisable(GL.GL_DEPTH_CLAMP)
        except Exception:                        # noqa: BLE001
            self._can_clamp_depth = False

    def resizeGL(self, w, h):
        # A raytraced pane's render follows it; nobody else needs telling.
        if self._live_source is not None:
            self._live_source.resize(int(w), int(h))

    def set_grid_params(self, extent: int, major: int):
        """Rebuild the grid with new dimensions (needs a live GL context)."""
        self._grid_params = (int(extent), int(major))
        if self._grid is not None:
            self.makeCurrent()
            for batch in self._grid.values():
                batch.release()
            self._build_grid(extent=int(extent), major=int(major))
            self.doneCurrent()
            self.update()

    def _build_grid(self, extent: int = 100, step: int = 1, major: int = 10):
        minor, majors = [], []
        for i in range(-extent, extent + 1, step):
            target = majors if i % major == 0 else minor
            if i == 0:
                continue
            target.append([[i, -extent, 0], [i, extent, 0]])
            target.append([[-extent, i, 0], [extent, i, 0]])
        axis_x = [[[-extent, 0, 0], [extent, 0, 0]]]
        axis_y = [[[0, -extent, 0], [0, extent, 0]]]
        as_pts = lambda segs: np.asarray(segs, np.float32).reshape(-1, 3)
        self._grid = {
            "minor": _LineBatch(as_pts(minor)),
            "major": _LineBatch(as_pts(majors)),
            "axis_x": _LineBatch(as_pts(axis_x)),
            "axis_y": _LineBatch(as_pts(axis_y)),
        }

    # ---------------------------------------------------------------- render

    @property
    def paint_failed(self) -> bool:
        """This pane hit something it could not draw and has stopped."""
        return self._paint_failed

    def paintGL(self):
        """A frame, and a floor under it.

        Anything let out of here is let out of a Qt virtual call, and Qt
        carries on: the next Python override reached from C++ is the one
        that reports it, as a SystemError about a QSize returned with an
        exception set, naming a widget with nothing to do with it. The
        error that caused it is gone by then. `initializeGL` says the same
        about the OpenGL 3.3 check and exits rather than raise.
        """
        if self._paint_failed:
            return              # said why once; not once per repaint
        try:
            self._paint_frame()
        except Exception:                                       # noqa: BLE001
            self._paint_failed = True
            from ..utils.crash_log import record_exception
            record_exception()
            traceback.print_exc()
            print("serp3d: this viewport has stopped drawing after the "
                  "error above. Redocking it, or reopening the window, "
                  "builds a new context and tries again.", file=sys.stderr)

    def _paint_frame(self):
        # Every way of moving the camera ends up here, so this is where the
        # view history is told the view moved.
        self.note_view_change()
        # QPainter overlays (dots, layout text) reset GL state behind our
        # back — re-assert what every frame relies on.
        self._reset_gl_state()
        GL.glEnable(GL.GL_BLEND)
        GL.glBlendFunc(GL.GL_SRC_ALPHA, GL.GL_ONE_MINUS_SRC_ALPHA)
        GL.glEnable(GL.GL_DEPTH_TEST)
        GL.glDepthFunc(GL.GL_LESS)          # a parallel view changes both
        self._clamp_depth(False)            # for its overlays, below
        GL.glClearColor(*theme.VIEWPORT_BG_BOTTOM, 1.0)
        GL.glClear(GL.GL_COLOR_BUFFER_BIT | GL.GL_DEPTH_BUFFER_BIT)

        self._paint_background()

        w, h = self.width(), self.height()

        if self.space != "model":
            self._frame_anchor = None      # paper coordinates are small
            from PySide6.QtGui import QPainter
            painter = QPainter(self)
            painter.beginNativePainting()
            GL.glEnable(GL.GL_DEPTH_TEST)
            GL.glEnable(GL.GL_BLEND)
            GL.glBlendFunc(GL.GL_SRC_ALPHA, GL.GL_ONE_MINUS_SRC_ALPHA)
            self._sync_gpu()
            self.layout_view.paint()
            self._draw_pending(self.layout_view._paper_mvp())
            self._draw_gumball_in_detail()
            self._draw_selection_box(w, h)   # sweeping inside a detail
            self._update_gumball_readout()
            GL.glBindVertexArray(0)
            self._use(0)
            GL.glDisable(GL.GL_SCISSOR_TEST)
            GL.glDisable(GL.GL_DEPTH_TEST)
            painter.endNativePainting()
            self.layout_view.paint_overlay(painter)
            painter.end()
            self._reset_gl_state()      # QPainter bound its own program
            self._update_draw_readout()  # follow the paper when the view moves
            return

        self._refresh_camera_bounds()
        self._refine.frame(w, h)
        view = self.camera.view_matrix()
        mvp64 = self.camera.proj_matrix(w, h) @ view
        self._frame_anchor = view_anchor(self.camera.target)
        # One float32 matrix for every overlay, the frame anchor folded
        # in, and each overlay rebases what it uploads to match, so the
        # gumball and the rubber band hold as still as the meshes do.
        mvp = anchored(mvp64, self._frame_anchor)
        # A parallel view's slab wraps the drawing alone (Camera.clip_planes),
        # so the grid, a rubber band on a construction plane back at the
        # world's origin or a ghost behind the model can fall outside it.
        # Clamping depth keeps them, at the front or the back of the slab,
        # where clipping would cut them away. What is drawn after the model
        # compares with LEQUAL, so a ghost clamped to the back still shows
        # wherever nothing stands in front of it.
        parallel = self.camera.projection == "parallel"
        if parallel:
            self._clamp_depth(True)

        if self.display_mode == "technical":
            self._paint_technical(w, h)
            if parallel:
                GL.glDepthFunc(GL.GL_LEQUAL)
            self._draw_pending(mvp)
            if parallel:
                GL.glDepthFunc(GL.GL_LESS)
                self._clamp_depth(False)
            self._draw_selection_box(w, h)
            return

        # Until the renderer's first frame lands the pane draws the model
        # as Shaded does, so going Raytraced never blanks the view. Its
        # frames are one camera's, so a raytraced pane stays flat in stereo.
        shaded_for_now = None
        if self.display_mode == "raytraced":
            if self._live_has_frame():
                self._paint_raytraced(w, h, view, mvp, parallel)
                return
            shaded_for_now = "shaded"

        if self.stereo:
            self._paint_anaglyph(w, h, parallel, shaded_for_now)
        else:
            self._paint_model(view, mvp64, mvp, parallel, shaded_for_now)
        self._draw_axis_triad(view, w, h)
        self._draw_frame_guides(w, h)
        self._draw_selection_box(w, h)
        self._update_gumball_readout()
        self._update_draw_readout()
        self._paint_dots(w, h)

    def _paint_background(self):
        """The gradient behind everything."""
        GL.glDisable(GL.GL_DEPTH_TEST)
        self._use(self._bg_prog)
        GL.glUniform3f(self._uloc(self._bg_prog, "uTop"),
                       *theme.VIEWPORT_BG_TOP)
        GL.glUniform3f(self._uloc(self._bg_prog, "uBottom"),
                       *theme.VIEWPORT_BG_BOTTOM)
        GL.glBindVertexArray(self._bg_vao)
        GL.glDrawArrays(GL.GL_TRIANGLE_STRIP, 0, 4)
        GL.glEnable(GL.GL_DEPTH_TEST)

    def _paint_model(self, view, mvp64, mvp, parallel, mode_override=None):
        """The model and everything that stands in it, for one camera."""
        if parallel:
            self._clamp_depth(True)
        if self.grid_visible:
            self._draw_grid(mvp64)
        self._sync_gpu()
        self._draw_objects(mvp64, view, mode_override=mode_override)
        if parallel:
            GL.glDepthFunc(GL.GL_LEQUAL)
        self._draw_image_planes(mvp)
        self._draw_pending(mvp)
        self._draw_control_points(mvp)
        self._draw_combs(mvp)
        self._draw_direction_arrows(mvp)
        self._draw_clip_normals(mvp)
        self.gumball.paint(mvp)
        if parallel:
            GL.glDepthFunc(GL.GL_LESS)
            self._clamp_depth(False)

    def _open_with_the_saved_lens(self):
        """Take the lens and sensor `Camera` last set (#132).

        The pane still opens showing as much as it always did: the lens is
        a choice of perspective, and a longer one should not start the app
        zoomed in. Values a hand-edited file spoiled are left out.
        """
        cfg = self.config
        if not cfg:
            return
        sensor = cfg.get("display", "camera_sensor", default=None)
        if not (isinstance(sensor, str) and sensor in SENSORS):
            sensor = None
        try:
            lens = float(cfg.get("display", "camera_lens", default=None))
        except (TypeError, ValueError):
            lens = None
        if lens is not None and not (math.isfinite(lens) and lens >= 1.0):
            lens = None
        if sensor is None and lens is None:
            return
        cam = self.camera
        shown = cam.distance * math.tan(math.radians(cam.fov) / 2)
        mm = cam.focal_length if lens is None else lens
        if sensor is not None:
            cam.sensor_name = sensor
        cam.set_focal_length(mm)
        cam.distance = shown / math.tan(math.radians(cam.fov) / 2)

    def stereo_settings(self) -> tuple[float, str]:
        """(eye separation in percent of the viewing distance, colours).

        Read every frame from a file people can edit by hand, so what it
        cannot use falls back rather than stop the pane drawing.
        """
        cfg = self.config
        sep = (cfg.get("display", "stereo_separation",
                       default=_stereo.DEFAULT_SEPARATION)
               if cfg else _stereo.DEFAULT_SEPARATION)
        mode = (cfg.get("display", "stereo_colours",
                        default=_stereo.DEFAULT_MODE)
                if cfg else _stereo.DEFAULT_MODE)
        if mode not in _stereo.MODES:
            mode = _stereo.DEFAULT_MODE
        try:
            sep = float(sep)
        except (TypeError, ValueError):
            sep = _stereo.DEFAULT_SEPARATION
        if not math.isfinite(sep):
            sep = _stereo.DEFAULT_SEPARATION
        lo, hi = _stereo.SEPARATION_RANGE
        return min(max(sep, lo), hi), mode

    # -- this pane's settings, as the commands and the View card set them --
    #
    # Each tells viewSettingsChanged, so the pane's title and the View card
    # say what was set however it was set.

    def _settings_changed(self):
        self.viewSettingsChanged.emit()
        self.update()

    def set_lens(self, mm: float):
        """Focal length in mm. New panes and the next session open with
        it (#132)."""
        self.camera.set_focal_length(mm)
        self._remember_lens()
        self._settings_changed()

    def set_sensor(self, name: str):
        """A film back from SENSORS, keeping the lens: the same glass on a
        new sensor, so the field of view is what changes."""
        if name not in SENSORS:
            raise ValueError(f"Unknown sensor '{name}'")
        keep = self.camera.focal_length
        self.camera.sensor_name = name
        self.camera.set_focal_length(keep)
        self._remember_lens()
        self._settings_changed()

    def _remember_lens(self):
        if self.config is not None:
            self.config.set("display", "camera_lens",
                            float(self.camera.focal_length))
            self.config.set("display", "camera_sensor",
                            self.camera.sensor_name)

    def set_frame_aspect(self, aspect: float | None):
        """The cinema frame guide's width over height, or None for none."""
        self.frame_aspect = aspect
        self._settings_changed()

    def set_grid_visible(self, on: bool):
        self.grid_visible = bool(on)
        self._settings_changed()

    def set_stereo(self, on: bool):
        """Red/cyan anaglyph in this pane (#132)."""
        self.stereo = bool(on)
        self._settings_changed()

    def set_stereo_separation(self, percent: float) -> float:
        """How far apart the eyes stand, as a percentage of the distance to
        the target, for every pane in stereo. Returns what was kept, which
        is held to a range eyes can fuse."""
        lo, hi = _stereo.SEPARATION_RANGE
        value = min(max(float(percent), lo), hi)
        if self.config is not None:
            self.config.set("display", "stereo_separation", value)
        self._settings_changed()
        return value

    def set_stereo_colours(self, mode: str):
        """How the two pictures share the channels, for every pane."""
        if mode not in _stereo.MODES:
            raise ValueError(f"Unknown stereo colours '{mode}'")
        if self.config is not None:
            self.config.set("display", "stereo_colours", mode)
        self._settings_changed()

    def _paint_anaglyph(self, w, h, parallel, mode_override=None):
        """The model once per eye, then the two laid over in red and cyan.

        Only the model is drawn twice; the triad, the frame guides and the
        selection box that follow sit on the screen, so they are drawn once
        over the result.
        """
        if self._anaglyph is None:
            self._anaglyph = _stereo.Anaglyph(_compile)
        separation, mode = self.stereo_settings()
        frame = self.defaultFramebufferObject()
        _x, _y, pw, ph = (int(v) for v in GL.glGetIntegerv(GL.GL_VIEWPORT))
        cam = self.camera
        for eye, side in enumerate((-1, 1)):
            if eye:
                self._reset_gl_state()
                GL.glEnable(GL.GL_BLEND)
                GL.glBlendFunc(GL.GL_SRC_ALPHA, GL.GL_ONE_MINUS_SRC_ALPHA)
                GL.glEnable(GL.GL_DEPTH_TEST)
                GL.glDisable(GL.GL_SCISSOR_TEST)    # clear the whole pane
                GL.glClear(GL.GL_COLOR_BUFFER_BIT | GL.GL_DEPTH_BUFFER_BIT)
                self._paint_background()
            with cam.as_eye(side, separation / 100.0):
                view = cam.view_matrix()
                mvp64 = cam.proj_matrix(w, h) @ view
                self._paint_model(view, mvp64,
                                  anchored(mvp64, self._frame_anchor),
                                  parallel, mode_override)
            self._anaglyph.keep(eye, frame, pw, ph)
        self._reset_gl_state()
        GL.glViewport(0, 0, pw, ph)
        self._anaglyph.compose(self._bg_vao, mode)
        GL.glEnable(GL.GL_BLEND)
        GL.glBlendFunc(GL.GL_SRC_ALPHA, GL.GL_ONE_MINUS_SRC_ALPHA)
        GL.glEnable(GL.GL_DEPTH_TEST)

    def _live_has_frame(self) -> bool:
        """Whether the renderer has handed over a frame to show; asks it
        first, with the camera and model it should be rendering."""
        if self._live_latest is None and self._live_source is not None:
            try:
                self._sync_live_source()
                self._poll_live()
            except Exception as exc:             # noqa: BLE001
                self._live_broke(exc)
        return self._live_latest is not None

    def _paint_raytraced(self, w, h, view, mvp, parallel):
        """The live render's newest frame across the pane, and over it what
        you work with: picks under way, control points, the gumball. Not
        the grid or the model's own lines: the image carries no depth to
        hide them behind, so they would cut across it."""
        try:
            self._sync_live_source()
            self._poll_live()
        except Exception as exc:                 # noqa: BLE001
            self._live_broke(exc)
        self._draw_live_frame()
        if parallel:
            GL.glDepthFunc(GL.GL_LEQUAL)
        self._draw_pending(mvp)
        self._draw_control_points(mvp)
        self.gumball.paint(mvp)
        if parallel:
            GL.glDepthFunc(GL.GL_LESS)
            self._clamp_depth(False)
        self._draw_axis_triad(view, w, h)
        self._draw_frame_guides(w, h)
        self._draw_selection_box(w, h)
        self._update_gumball_readout()
        self._update_draw_readout()
        self._paint_dots(w, h)

    def _draw_live_frame(self):
        """The newest frame on the background's quad. Before the first one
        there is nothing to draw, and the gradient stays."""
        if self._live_latest is None:
            return
        frame_id, _samples, rgba = self._live_latest
        if frame_id != self._live_uploaded or not self._live_tex:
            self._upload_live_frame(rgba)
            self._live_uploaded = frame_id
        # Depth stays as cleared, so what is drawn over it all shows.
        GL.glDisable(GL.GL_DEPTH_TEST)
        # A clear backdrop comes back as alpha 0, and a caught shadow as
        # partial alpha, straight rather than premultiplied: the colour
        # goes over the gradient by its alpha, and the pane's own alpha is
        # left at 1, or the window would show through where shadows fall.
        GL.glEnable(GL.GL_BLEND)
        GL.glBlendFuncSeparate(GL.GL_SRC_ALPHA, GL.GL_ONE_MINUS_SRC_ALPHA,
                               GL.GL_ZERO, GL.GL_ONE)
        self._use(self._live_prog)
        GL.glActiveTexture(GL.GL_TEXTURE0)
        GL.glBindTexture(GL.GL_TEXTURE_2D, self._live_tex)
        self._set_uniform(self._live_prog, "uTex", GL.glUniform1i, 0)
        GL.glBindVertexArray(self._bg_vao)
        GL.glDrawArrays(GL.GL_TRIANGLE_STRIP, 0, 4)
        GL.glBindTexture(GL.GL_TEXTURE_2D, 0)
        GL.glBlendFunc(GL.GL_SRC_ALPHA, GL.GL_ONE_MINUS_SRC_ALPHA)
        GL.glEnable(GL.GL_DEPTH_TEST)

    def _upload_live_frame(self, rgba):
        """Into the one texture: reallocated when the frame's size changes,
        written over in place when it does not."""
        h, w = rgba.shape[:2]
        pixels = np.ascontiguousarray(rgba, np.uint8)   # a copy only if not
        if not self._live_tex:
            self._live_tex = int(GL.glGenTextures(1))
            GL.glBindTexture(GL.GL_TEXTURE_2D, self._live_tex)
            # A source may render smaller than the pane: scale it smoothly,
            # and clamp so the edges do not wrap round into each other.
            for name, value in (
                    (GL.GL_TEXTURE_MIN_FILTER, GL.GL_LINEAR),
                    (GL.GL_TEXTURE_MAG_FILTER, GL.GL_LINEAR),
                    (GL.GL_TEXTURE_WRAP_S, GL.GL_CLAMP_TO_EDGE),
                    (GL.GL_TEXTURE_WRAP_T, GL.GL_CLAMP_TO_EDGE)):
                GL.glTexParameteri(GL.GL_TEXTURE_2D, name, value)
        else:
            GL.glBindTexture(GL.GL_TEXTURE_2D, self._live_tex)
        if (w, h) != self._live_tex_size:
            GL.glTexImage2D(GL.GL_TEXTURE_2D, 0, GL.GL_RGBA8, w, h, 0,
                            GL.GL_RGBA, GL.GL_UNSIGNED_BYTE, pixels)
            self._live_tex_size = (w, h)
        else:
            GL.glTexSubImage2D(GL.GL_TEXTURE_2D, 0, 0, 0, w, h,
                               GL.GL_RGBA, GL.GL_UNSIGNED_BYTE, pixels)

    def _paint_dots(self, w, h):
        """Annotation dots: screen-space label bubbles over their anchors."""
        dots = [o for o in self.scene.visible_objects()
                if o.annotation and len(o.mesh.points)]
        if not dots:
            return
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QColor, QFont, QPainter, QPen
        GL.glBindVertexArray(0)
        self._use(0)
        GL.glDisable(GL.GL_DEPTH_TEST)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        font = QFont(self.font())
        font.setPointSizeF(9.0)
        painter.setFont(font)
        fm = painter.fontMetrics()
        for obj in dots:
            anchor = obj.mesh.points[0].astype(float)
            scr = self.camera.project(anchor.reshape(1, 3), w, h)[0]
            if scr[2] <= 0:
                continue
            text = str(obj.annotation.get("text", ""))
            tw = fm.horizontalAdvance(text)
            th = fm.height()
            pad = 5.0
            rect = QRectF(scr[0] - tw / 2 - pad, scr[1] - th / 2 - 3,
                          tw + 2 * pad, th + 6)
            selected = self.selection.is_selected(obj.id)
            if selected:
                border = QColor.fromRgbF(*self._selection_color(obj.id))
                fill = QColor(58, 48, 22, 235)
            else:
                col = self.scene.color_of(obj)
                border = QColor.fromRgbF(col[0] * 0.75, col[1] * 0.75,
                                         col[2] * 0.75)
                fill = QColor(38, 38, 42, 225)
            painter.setPen(QPen(border, 2.0 if selected else 1.2))
            painter.setBrush(fill)
            painter.drawRoundedRect(rect, 4, 4)
            painter.setPen(QColor(235, 235, 235))
            painter.drawText(rect, 0x84, text)  # AlignHCenter | AlignVCenter
        painter.end()
        GL.glEnable(GL.GL_DEPTH_TEST)
        self._reset_gl_state()      # QPainter bound its own program

    def _draw_gumball_in_detail(self):
        """The gumball on a sheet: drawn on the paper, over everything, since
        it is a handle on the drawing rather than part of it."""
        if self.layout_view._entered() is None:
            return
        self.gumball.paint(self.layout_view._paper_mvp())

    def _update_gumball_readout(self):
        """Position the value-readout label by the gumball (a real child
        widget, so it always composites and is testable)."""
        gb = self._live_gumball()
        info = gb.readout() if gb.drag is not None else None
        if info is None:
            if not self._gumball_readout.isHidden():
                self._gumball_readout.setVisible(False)
            return
        text, (x, y) = info
        self._gumball_readout.setText(text)
        self._gumball_readout.adjustSize()
        h = self._gumball_readout.height()
        x = max(2, min(x, self.width() - self._gumball_readout.width() - 2))
        y = max(2, min(y - h, self.height() - h - 2))
        self._gumball_readout.move(x, y)
        self._gumball_readout.setVisible(True)
        self._gumball_readout.raise_()

    def _readout_anchor(self, pt):
        """Where on screen a number about `pt` belongs, or None when the point
        is not on screen to sit beside."""
        if self.space == "model":
            scr = self.camera.project(np.asarray([pt], float),
                                      self.width(), self.height())[0]
            if scr[2] <= 0:                     # the point is behind the camera
                return None
            return float(scr[0]), float(scr[1])
        # A sheet has no model camera on screen, so the label is placed on the
        # paper the point was drawn on.
        end = self._on_paper([pt])[0]
        return self.layout_view.paper_to_screen(float(end[0]), float(end[1]))

    def _readout_length(self, length: float) -> str:
        """In the units it was drawn in: the model's through a detail or in the
        model window, the sheet's on the paper itself."""
        if self.space == "model" or self._drawing_through() is not None:
            return self.scene.format_length(length)
        return self.scene.format_paper_length(length)

    def _update_draw_readout(self):
        """Show how long the leg under the cursor is while a command is
        picking points — the number you are actually aiming for, without
        looking away from what you are drawing."""
        span = self._draw_span
        ghost = (self.layout_view.ghost_detail if self.space != "model"
                 else None)
        frame = self._draw_frame
        length = float(np.linalg.norm(span[1] - span[0])) if span else 0.0
        # The band is the same line seen four ways and belongs in every pane.
        # The number is how far the cursor has got, written beside it, and the
        # cursor is in one pane — printed in the others it is the same figure
        # again with nothing near it to explain what it is measuring. A sheet's
        # own ghost is not about the cursor and stays.
        if not self._readout_wanted and ghost is None:
            if not self._draw_readout.isHidden():
                self._draw_readout.setVisible(False)
            return
        if not length and ghost is None and frame is None:
            if not self._draw_readout.isHidden():
                self._draw_readout.setVisible(False)
            return
        if ghost is not None:
            # A detail is a frame, not a leg: its width and height are the
            # numbers being aimed for, the scale beside them is what says
            # whether the model will fit inside them, and the corner they meet
            # at is where they belong — there is no band to hang them off.
            cx, cy = self.layout_view.paper_to_screen(ghost.x + ghost.w,
                                                      ghost.y + ghost.h)
            size = (f"{ghost.w:.1f} × {ghost.h:.1f} mm"
                    if _units.paper_units(self.scene.units) == "mm"
                    else _units.format_paper_size(ghost.w, ghost.h,
                                                  self.scene.units))
            text = f"{size} · {ghost.scale_text(self.scene.units)}"
        elif frame is not None:
            # Anything else dragged out as a frame, for the same reason: two
            # sides at the corner they meet at, rather than one number about a
            # diagonal nobody asked for.
            lengths, at = frame
            anchor = self._readout_anchor(at)
            if anchor is None:
                self._draw_readout.setVisible(False)
                return
            cx, cy = anchor
            text = " × ".join(self._readout_length(v) for v in lengths)
        else:
            anchor = self._readout_anchor(span[1])
            if anchor is None:              # cursor point behind the camera
                self._draw_readout.setVisible(False)
                return
            cx, cy = anchor
            text = self._readout_length(length)
        self._draw_readout.setText(text)
        self._draw_readout.adjustSize()
        w, h = self._draw_readout.width(), self._draw_readout.height()
        x = max(2, min(int(cx) + 18, self.width() - w - 2))
        y = max(2, min(int(cy) - 14 - h, self.height() - h - 2))
        self._draw_readout.move(x, y)
        self._draw_readout.setVisible(True)
        self._draw_readout.raise_()
        self._show_pick()

    def _paint_technical(self, w, h):
        """Model-space technical view: parallel-projection HLR linework."""
        import math as _math
        from ..core import hlr as _hlr
        # paper-like background
        GL.glDisable(GL.GL_DEPTH_TEST)
        self._preview.update(np.array(
            [[-1, -1, 0], [1, -1, 0], [-1, 1, 0],
             [1, -1, 0], [1, 1, 0], [-1, 1, 0]], np.float32))
        self._set_line_uniforms(np.eye(4, dtype=np.float32),
                                (0.94, 0.94, 0.92, 1.0))
        GL.glBindVertexArray(self._preview.vao)
        GL.glDrawArrays(GL.GL_TRIANGLES, 0, 6)

        cam = self.camera
        half_h = cam.distance * _math.tan(_math.radians(cam.fov) / 2)
        half_w = half_h * w / max(h, 1)
        mvp2d = np.eye(4, dtype=np.float32)
        mvp2d[0, 0] = 1.0 / half_w
        mvp2d[1, 1] = 1.0 / half_h

        dragging = bool(QApplication.mouseButtons() & self._nav_button())
        if dragging:
            # fast wireframe preview while navigating
            self._sync_gpu()
            view = cam.view_matrix()
            mvp64 = cam.proj_matrix(w, h) @ view
            GL.glEnable(GL.GL_DEPTH_TEST)
            self._draw_objects(mvp64, view, mode_override="wireframe",
                               light_background=True)
            GL.glDisable(GL.GL_DEPTH_TEST)
            return

        key = (self.scene.revision, self.scene.showing_only,
               round(cam.azimuth, 5), round(cam.elevation, 5),
               tuple(round(float(c), 4) for c in cam.target))
        cached = getattr(self, "_tech_cache", None)
        if cached is None or cached[0] != key:
            from ..core.mesh import MeshShape
            from ..core.pointcloud import PointCloudShape
            from ..core.geometry import hidden_line_form
            # a Sub-D is drawn by its NURBS, which is cached on it
            shapes = [hidden_line_form(o.shape)
                      for o in self.scene.visible_objects()
                      if not isinstance(o.shape, (MeshShape, PointCloudShape))]
            shapes = [s for s in shapes if s is not None]
            if shapes:
                fwd = cam.target - cam.position
                fwd = fwd / max(np.linalg.norm(fwd), 1e-12)
                right, up = cam.right_up()
                res = _hlr.hlr_project_safe(shapes, origin=tuple(cam.target),
                                       view_dir=tuple(-fwd),
                                       x_dir=tuple(right))
                data = {
                    "visible": _hlr.edges_to_polylines(
                        res["visible"] + res["outline"]),
                    "hidden": _hlr.edges_to_polylines(res["hidden"]),
                }
            else:
                data = {"visible": [], "hidden": []}
            self._tech_cache = (key, data)
        data = self._tech_cache[1]

        hidden_segs = []
        for poly in data["hidden"]:
            seg = _hlr.dash_segments(poly, dash=half_h * 0.02,
                                     gap=half_h * 0.012)
            if len(seg):
                hidden_segs.append(seg)
        if hidden_segs:
            allh = np.concatenate(hidden_segs).reshape(-1, 3)
            self._preview.update(allh.astype(np.float32))
            self._set_line_uniforms(mvp2d, (0.45, 0.45, 0.5, 1.0))
            self._line_width(1.0)
            GL.glBindVertexArray(self._preview.vao)
            GL.glDrawArrays(GL.GL_LINES, 0, len(allh))
        vis_segs = []
        for poly in data["visible"]:
            vis_segs.append(np.stack([poly[:-1], poly[1:]], axis=1))
        if vis_segs:
            allv = np.concatenate(vis_segs).reshape(-1, 3)
            self._preview.update(allv.astype(np.float32))
            self._set_line_uniforms(mvp2d, (0.08, 0.08, 0.1, 1.0))
            self._line_width(1.6)
            GL.glBindVertexArray(self._preview.vao)
            GL.glDrawArrays(GL.GL_LINES, 0, len(allv))
        GL.glEnable(GL.GL_DEPTH_TEST)

    def _cull(self, mvp, objects: list) -> list:
        """`objects`, minus the ones wholly outside the view.

        Every object used to cost a draw call whether or not it was on screen,
        and a survey drawing is mostly off screen: the cave file spans 60000
        units and you work inside it a room at a time.

        The test is the standard one — read the six clip planes off the MVP,
        and for each plane check the box corner furthest along its normal. If
        even that corner is behind the plane the whole box is. It is done for
        every object in one array operation rather than per object, because
        per-object numpy would cost more than the draw calls it saves.

        Boxes are padded by a little of the camera distance: point markers and
        the like are drawn at a screen-relative size around a box that may be
        a single point, and clipping those at the frame edge is worse than
        drawing a few objects that turn out to contribute nothing.
        """
        if not objects:
            return objects
        bounds = [obj.mesh.bounds() if obj.mesh_ready else None
                  for obj in objects]
        boxes = [(i, b) for i, b in enumerate(bounds) if b is not None]
        if not boxes:
            return objects              # nothing to judge them on: draw them
        m = np.asarray(mvp, dtype=np.float64)
        planes = np.array([m[3] + m[0], m[3] - m[0],
                           m[3] + m[1], m[3] - m[1],
                           m[3] + m[2], m[3] - m[2]])
        pad = abs(getattr(self.camera, "distance", 0.0)) * 0.02 + 1e-6
        mins = np.array([b[0] for _, b in boxes], float) - pad
        maxs = np.array([b[1] for _, b in boxes], float) + pad
        normals, offsets = planes[:, :3], planes[:, 3]
        # the corner furthest along each plane normal, per object per plane
        corner = np.where(normals[None, :, :] > 0,
                          maxs[:, None, :], mins[:, None, :])
        inside = ((corner * normals[None, :, :]).sum(-1)
                  + offsets >= 0).all(axis=1)
        # keep the incoming order: it is the draw order, and coincident
        # surfaces and translucency both depend on it
        dropped = {i for (i, _), ok in zip(boxes, inside) if not ok}
        return [obj for i, obj in enumerate(objects) if i not in dropped]

    def _uloc(self, prog: int, name: str) -> int:
        """A uniform's location, looked up once per program.

        `glGetUniformLocation` is a string lookup inside the driver, and
        through PyOpenGL it costs a ctypes round trip on top. Called from the
        per-object draw loop it was the largest single line item in the
        profile: a 5900-object scene spent about a third of every frame asking
        the driver where `uColor` lives. Locations are fixed for the life of a
        linked program, so ask once. -1 (no such uniform, usually optimised
        out) caches like any other answer.
        """
        key = (prog, name)
        loc = self._uloc_cache.get(key)
        if loc is None:
            loc = GL.glGetUniformLocation(prog, name)
            self._uloc_cache[key] = loc
        return loc

    def _set_mvp(self, prog: int, mvp):
        """Upload uMVP, unless this very matrix is already the one in place.

        Every object's edges were re-sending the same camera matrix — 5900
        uploads of 16 identical floats per frame, each one a trip through
        PyOpenGL's array marshalling. Matrices are built fresh per frame and
        never written into afterwards, so object identity is enough to tell
        "the same matrix" from "a new one"; keeping a reference to the one we
        uploaded stops its id being recycled underneath us.
        """
        if self._mvp_state.get(prog) is mvp:
            return
        GL.glUniformMatrix4fv(self._uloc(prog, "uMVP"), 1, GL.GL_TRUE, mvp)
        self._mvp_state[prog] = mvp

    def _set_view(self, prog: int, view):
        """uView, cached the way uMVP is.

        It moved out of the once-per-frame block when far geometry got
        anchors — lighting works in eye space, so the anchor has to be
        folded into this matrix too — and the identity check keeps it
        to one upload per frame while every object is near the origin.
        """
        key = (prog, "uView")
        if self._mvp_state.get(key) is view:
            return
        GL.glUniformMatrix4fv(self._uloc(prog, "uView"), 1, GL.GL_TRUE,
                              view)
        self._mvp_state[key] = view

    def _set_line_uniforms(self, mvp, color):
        self._use(self._line_prog)
        self._set_mvp(self._line_prog, mvp)
        self._set_color4(self._line_prog, color)

    def _draw_isos(self, gpu, mvp, color):
        """An object's isocurves, each point at the nearer of the surface
        and the triangle under it (see ISO_VERT)."""
        self._use(self._iso_prog)
        self._set_mvp(self._iso_prog, mvp)
        self._set_color4(self._iso_prog, color)
        self._line_width(1.0)
        GL.glBindVertexArray(gpu.iso_vao)
        GL.glDrawArrays(GL.GL_LINES, 0, gpu.iso_count)

    def _clamp_depth(self, on: bool):
        """Clamp depth at a parallel view's slab rather than clip it there,
        where the driver can. Without it the grid and ghosts past the ends
        of the slab are cut away, which is better than not drawing."""
        if self._can_clamp_depth:
            (GL.glEnable if on else GL.glDisable)(GL.GL_DEPTH_CLAMP)

    def _reset_gl_state(self):
        """Forget what the context is believed to hold.

        The skips above are only sound while nothing else touches the state
        they shadow, and something else does: the QPainter overlays reset GL
        behind our back between frames. So the shadow lasts exactly one frame
        and every frame starts by assuming nothing. Uniform *locations* are
        not state and survive — those belong to the program.
        """
        self._mvp_state.clear()
        self._bound_color.clear()
        self._bound_uniform.clear()
        self._bound_prog = -1
        self._bound_width = -1.0

    def _use(self, prog: int):
        """Bind a shader program, unless it is already the bound one."""
        if self._bound_prog != prog:
            GL.glUseProgram(prog)
            self._bound_prog = prog

    def _line_width(self, width: float):
        w = min(width, self._max_line_width)
        if w != self._bound_width:
            GL.glLineWidth(w)
            self._bound_width = w

    def _set_uniform(self, prog: int, name: str, setter, *values):
        """Set a scalar uniform, unless it already holds those values."""
        key = (prog, name)
        if self._bound_uniform.get(key) == values:
            return
        setter(self._uloc(prog, name), *values)
        self._bound_uniform[key] = values

    def _set_color4(self, prog: int, color):
        """Set a program's uColor, unless it already holds that colour.

        Objects are drawn in scene order and a drawing is mostly runs of
        objects on the same layer, so consecutive objects usually share a
        colour — this skips most of the uploads for the cost of a tuple
        compare.
        """
        c = tuple(color)
        if self._bound_color.get(prog) == c:
            return
        GL.glUniform4f(self._uloc(prog, "uColor"), *c)
        self._bound_color[prog] = c

    def _draw_lines(self, batch: _LineBatch, mvp, color, width=1.0):
        if not batch or batch.count == 0:
            return
        self._set_line_uniforms(mvp, color)
        self._line_width(width)
        GL.glBindVertexArray(batch.vao)
        GL.glDrawArrays(GL.GL_LINES, 0, batch.count)

    def _texture_for(self, path: str, image_data: bytes | None = None):
        if image_data is None:
            cache_key = path
        else:
            import hashlib
            image_data = bytes(image_data)
            cache_key = ("embedded", hashlib.sha256(image_data).digest())
        entry = self._image_textures.get(cache_key)
        if entry is not None:
            return entry
        from PySide6.QtGui import QImage
        img = (QImage(path) if image_data is None
               else QImage.fromData(image_data))
        if img.isNull():
            self._image_textures[cache_key] = (0, 1.0)
            return self._image_textures[cache_key]
        img = img.convertToFormat(QImage.Format.Format_RGBA8888)
        img = img.mirrored(False, True)
        tex = GL.glGenTextures(1)
        GL.glBindTexture(GL.GL_TEXTURE_2D, tex)
        ptr = img.constBits()
        GL.glTexImage2D(GL.GL_TEXTURE_2D, 0, GL.GL_RGBA, img.width(),
                        img.height(), 0, GL.GL_RGBA, GL.GL_UNSIGNED_BYTE,
                        bytes(ptr))
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MIN_FILTER,
                           GL.GL_LINEAR)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MAG_FILTER,
                           GL.GL_LINEAR)
        aspect = img.width() / max(img.height(), 1)
        self._image_textures[cache_key] = (tex, aspect)
        return self._image_textures[cache_key]

    def _draw_image_planes(self, mvp):
        """Pictures in the model, drawn after the objects and depth-tested.

        Drawn first, with depth writes off, a picture was an underlay: any
        surface behind it painted over it, so a graphic hung a few millimetres
        in front of a wall could not be seen at all. Drawn after, the wall
        loses and whatever stands in front of the picture still hides it. The
        picture sits a hair back in depth (see _draw_pictures), so a curve
        traced on its own plane still shows on top of it.
        """
        GL.glEnable(GL.GL_DEPTH_TEST)
        from ..core.picture import PictureShape
        pictures = [obj.shape for obj in self.scene.visible_objects()
                    if obj.kind == "picture"]
        if self._ghost_picture is not None:
            pictures.append(PictureShape(self._ghost_picture))
        self._draw_pictures(pictures, mvp)

    def _draw_pictures(self, pictures, mvp):
        """Draw already-resolved picture shapes in the caller's space."""
        if not pictures:
            return
        for picture in pictures:
            plane = picture.plane
            tex, _ = self._texture_for(
                plane.get("path", ""), plane.get("image_data"))
            if not tex:
                continue
            indices = picture.triangles.ravel()
            quad = np.column_stack((
                rebased(picture.vertices, self._frame_anchor)[indices],
                picture.uv[indices])).astype(np.float32)
            self._use(self._tex_prog)
            GL.glUniformMatrix4fv(
                self._uloc(self._tex_prog, "uMVP"), 1,
                GL.GL_TRUE, mvp)
            GL.glUniform1f(
                self._uloc(self._tex_prog, "uAlpha"),
                float(plane.get("alpha", 1.0)))
            GL.glActiveTexture(GL.GL_TEXTURE0)
            GL.glBindTexture(GL.GL_TEXTURE_2D, tex)
            GL.glUniform1i(
                self._uloc(self._tex_prog, "uTex"), 0)
            GL.glBindVertexArray(self._tex_vao)
            GL.glBindBuffer(GL.GL_ARRAY_BUFFER, self._tex_vbo)
            GL.glBufferData(GL.GL_ARRAY_BUFFER, quad.nbytes, quad,
                            GL.GL_DYNAMIC_DRAW)
            GL.glDepthMask(False)
            GL.glEnable(GL.GL_POLYGON_OFFSET_FILL)
            GL.glPolygonOffset(1.0, 1.0)
            GL.glDrawArrays(GL.GL_TRIANGLES, 0, len(quad))
            GL.glDisable(GL.GL_POLYGON_OFFSET_FILL)
            GL.glDepthMask(True)

    def _draw_grid(self, mvp):
        # Grid geometry lives in plane-local XY, so the cplane's basis is
        # this pass's anchor: folded in float64 before the cast, or a
        # construction plane out at survey coordinates swims like the
        # meshes used to.
        mvp = np.asarray(mvp, np.float64)
        if not self.cplane.is_world_xy():
            mvp = mvp @ self.cplane.basis_matrix()
        mvp = mvp.astype(np.float32)
        # Drawn first, on a cleared buffer, and writing no depth, so testing
        # depth could only ever turn it away, as it did a grid clamped to
        # the back of a parallel view's slab (see _paint_frame).
        GL.glDisable(GL.GL_DEPTH_TEST)
        self._draw_lines(self._grid["minor"], mvp, theme.GRID_MINOR)
        self._draw_lines(self._grid["major"], mvp, theme.GRID_MAJOR)
        self._draw_lines(self._grid["axis_x"], mvp, theme.GRID_AXIS_X)
        self._draw_lines(self._grid["axis_y"], mvp, theme.GRID_AXIS_Y)
        GL.glEnable(GL.GL_DEPTH_TEST)

    def set_cplane(self, cplane):
        self.cplane = cplane
        # World is how the choice is handed back: a pane asked to draw on the
        # world plane has no plane of its own to protect, so the next named
        # view it is put into names one for it again.
        self._own_cplane = not cplane.is_world_xy()
        self._settings_changed()

    # shapes with at least this many faces mesh in the background
    ASYNC_FACE_COUNT = 48

    # Vertices past which a mesh goes to the background too. Shading one
    # costs about 0.8us a vertex, so this is roughly a frame: below it the
    # round trip, and the box standing in meanwhile, cost more than just
    # building the thing. On the cave file it defers 48 of 182 meshes and
    # moves 24 of their 25 seconds off the thread that draws.
    ASYNC_MESH_VERTICES = 20_000
    # Sub-D cage corners (face-vertex uses) past which one subdivides on
    # the worker: 2,000 corners is about 0.1 s of numpy
    ASYNC_SUBD_CORNERS = 2_000

    def _layer_linetypes(self) -> dict:
        """Every layer's dash style, by id.

        A drawing is thousands of objects over a few dozen layers, so
        resolving "ByLayer" per object asked for the same handful of answers
        once per object per frame. Built fresh each pass rather than kept
        between them: there are two orders of magnitude fewer layers than
        objects, so rebuilding costs nothing, and a map that cannot go stale
        needs no invalidating. There is nothing to hang invalidation off in
        any case — `LayerManager.set_linetype` mutates the layer without
        notifying the scene, so `scene.revision` does not move.
        """
        return {lay.id: lay.linetype for lay in self.scene.layers.all()}

    def _effective_linetype(self, obj, layer_types: dict | None = None) -> str:
        """The object's dash style, resolving 'ByLayer' against its layer.

        `layer_types` is `_layer_linetypes()`, passed in by callers looping
        over the scene; without it the layer is fetched per call.
        """
        if layer_types is None:
            layer_types = self._layer_linetypes()
        return _lt.resolve(getattr(obj, "linetype", "ByLayer"),
                           layer_types.get(obj.layer_id) or "Continuous")

    def _centres_for(self, objects):
        """(centres, valid) for `objects`, a row each and in their order.

        Cached against the mesh the centre was read from, so an orbit reuses
        it and a remesh cannot: a new mesh is a new uid. Objects with nothing
        meshed yet keep a row, zeroed and marked invalid, so the rows still
        line up with the list that was asked about.
        """
        cache = self._centre_cache
        centres = np.zeros((len(objects), 3))
        valid = np.zeros(len(objects), bool)
        for i, obj in enumerate(objects):
            if not obj.mesh_ready:
                continue
            mesh = obj.mesh
            centre = cache.get(mesh.uid)
            if centre is None:
                b = mesh.bounds()
                if b is None:
                    continue
                centre = (np.asarray(b[0], float)
                          + np.asarray(b[1], float)) / 2
                cache[mesh.uid] = centre
            centres[i] = centre
            valid[i] = True
        return centres, valid

    def _drop_gpu_cache(self):
        """Throw away every vertex array, as after the context is destroyed.

        The arrays went with the context and must not be deleted by name, but
        the shared buffers under them are reference counted and their claims
        have to be handed back. The next reconcile rebuilds from nothing,
        which is why it must not be skipped as unchanged.
        """
        for gpu in self._gpu.values():
            gpu.forget()
        self._gpu = {}
        for batch in self._batches.values():
            batch.gpu.forget()
        self._batches = {}
        self._gpu_synced = None

    def _visible_layers(self) -> tuple:
        """The ids of the layers that are switched on.

        Part of the sync key for the same reason `_layer_linetypes` is:
        `LayerTable.set_visible` replaces the layer without telling the
        scene, so `scene.revision` does not move. Drawing could live with
        that, because it re-reads visibility every frame anyway. Uploading
        cannot — buffers are released when a layer goes off, and a key that
        sat still when it came back on would leave it blank.
        """
        return tuple(lay.id for lay in self.scene.layers.all() if lay.visible)

    def _gpu_candidates(self) -> list:
        """The objects worth building buffers for: the ones that get drawn.

        Not `scene.all()`. A drawing is opened with most of it switched off
        — 65,000 objects over three ticked layers in the report — and
        meshing and uploading the rest is work for geometry that no draw
        loop will ever reach (GitHub #5). A hidden-object pick needs the
        offered objects too, while retaining the visible objects' buffers.
        """
        return self.scene.drawable_objects()

    def _gpu_sync_key(self) -> tuple:
        """Everything the reconcile below reads, so it can be skipped when
        none of it has moved. A temporary pick moves no scene revision.
        See `_sync_gpu`."""
        # The finer meshes' epoch stays last: refine_view keys its own cache
        # on the rest, and _sync_gpu reads the linetypes as key[2].
        return (self.scene.revision, self._tess_epoch,
                self._layer_linetypes(), self._visible_layers(),
                self.scene.showing_only, self._refine.epoch)

    def _sync_gpu(self):
        """Reconcile the GPU cache against the scene: buffers for what is new,
        rebuilt for what changed linetype, freed for what has gone.

        This is thousands of objects of Python bookkeeping on a real drawing,
        and paintGL calls it every frame — four times over in the quad layout.
        So it is skipped when nothing it reads has moved. Five things can
        move it, and only the first is obvious:

        - the scene itself, which is what `revision` is for;
        - a layer's linetype, edited without notifying the scene, so the
          revision stays put while every object on it needs new dashes;
        - a layer being switched on or off, edited the same silent way, which
          changes which objects deserve buffers at all;
        - a background tessellation finishing, which makes an object drawable
          with no change to the scene at all;
        - a temporary pick offering hidden objects without editing them.
        """
        _flush_buffer_deletes()
        key = self._gpu_sync_key()
        if self._gpu_synced == key:
            return
        self._gpu_synced = key
        live = set()
        live_meshes = set()
        layer_types = key[2]
        for obj in self._gpu_candidates():
            live.add(obj.id)
            gpu = self._gpu.get(obj.id)
            if not obj.mesh_ready and self._schedule_tess(obj):
                if gpu is not None:
                    gpu.release()
                    del self._gpu[obj.id]
                continue
            self._tess_pending.pop(obj.id, None)
            mesh = self._refine.shown(obj)
            live_meshes.add(mesh.uid)
            lt_name = self._effective_linetype(obj, layer_types)
            if gpu is not None and (gpu.mesh_key != mesh.uid
                                    or gpu.dash_key != lt_name):
                gpu.release()
                gpu = None
                del self._gpu[obj.id]
            if gpu is None:
                dash = ((_lt.pattern_for(lt_name), 1.0)
                        if lt_name != "Continuous" else None)
                self._gpu[obj.id] = _GpuObject(mesh, dash=dash,
                                               dash_key=lt_name)
                self._warm_pick_index(mesh)
        for dead in set(self._gpu) - live:
            self._gpu[dead].release()
            del self._gpu[dead]
        for dead in set(self._tess_pending) - live:
            del self._tess_pending[dead]
        # Every remesh mints a uid, so the centres of the meshes that went
        # are dropped here rather than accumulating for the session.
        if len(self._centre_cache) != len(live_meshes):
            self._centre_cache = {uid: c for uid, c
                                  in self._centre_cache.items()
                                  if uid in live_meshes}

    def _worker_pool(self):
        if self._tess_pool is None:
            from concurrent.futures import ThreadPoolExecutor
            self._tess_pool = ThreadPoolExecutor(
                max_workers=3, thread_name_prefix="serp-tess")
        return self._tess_pool

    def stop_workers(self):
        """Stop the pane's background work with its window: what is queued
        is dropped, and finer meshes stop at their next face. Python waits
        for every worker at exit, so left to finish they held a closed
        window's process open for as long as a minute (#232)."""
        self._refine.stop()
        if self._tess_pool is not None:
            self._tess_pool.shutdown(wait=False, cancel_futures=True)
            self._tess_pool = None
        self._tess_pending.clear()

    def _warm_pick_index(self, mesh):
        """Build a big mesh's pick indexes now, off the thread that clicks.

        Indexing costs about a second per million primitives. Spent on the
        click that needs it, that is exactly the freeze the index exists to
        remove — and the first thing anyone does with a model they have just
        opened is click on it. So it happens when the mesh first reaches the
        screen, while they are still looking at it.

        Racing the click is harmless: both sides would build the same index
        and one would simply be discarded.
        """
        if (len(mesh.triangles) < spatial.MIN_PRIMITIVES
                and len(mesh.local_edges) < spatial.MIN_PRIMITIVES):
            return                         # most of a drawing, and never worth

        def work():
            try:
                mesh.triangle_index()
                mesh.segment_index()
            except Exception:              # noqa: BLE001
                pass                       # picking still works, just slower
        self._worker_pool().submit(work)

    def _schedule_tess(self, obj) -> bool:
        """Queue heavy tessellation on a worker; True while pending.

        Pending is per shape, not per object: edit something while its mesh
        is still being built and the work in flight is for geometry that no
        longer exists. Taken as "already in hand" it would strand the object
        — nobody meshes what replaced it, and the box drawn in the meantime
        stays where the old shape was. Holding the shape itself keeps the
        `is` honest; an address on its own would get recycled.
        """
        pending = self._tess_pending.get(obj.id)
        if pending is not None and pending[0] is obj.shape:
            return True
        from ..core.mesh import MeshShape
        from ..core.pointcloud import PointCloudShape
        if isinstance(obj.shape, PointCloudShape):
            return False          # its display is its arrays: no work to defer
        try:
            from ..core import geometry as g
            from ..core.subd import SubDShape
            if isinstance(obj.shape, SubDShape):
                # A cage is subdivided to a fixed budget of quads, so its
                # cost follows the cage: a few hundred faces draw at once,
                # a Rhino import of thousands would hold the window.
                if obj.shape.n_corners < self.ASYNC_SUBD_CORNERS:
                    return False
            elif isinstance(obj.shape, MeshShape):
                # Arriving as a mesh is not the same as arriving ready to
                # draw. Rhino's own vertex normals are deliberately not read
                # — 36us each is 239 seconds for one survey scan — so the
                # shading is worked out from the geometry here instead, and
                # welding and shading 6.6 million vertices takes ten of them.
                # Small meshes really do convert instantly, which is why this
                # was skipped for all of them.
                if len(obj.shape.vertices) < self.ASYNC_MESH_VERTICES:
                    return False
            else:
                n = 0
                for _ in g.faces_of(obj.shape):
                    n += 1
                    if n >= self.ASYNC_FACE_COUNT:
                        break
                if n < self.ASYNC_FACE_COUNT:
                    return False
            mn, mx = g.bbox(obj.shape)
        except Exception:                                  # noqa: BLE001
            return False
        self._tess_pending[obj.id] = (obj.shape, _bbox_segments(mn, mx))

        def work(target=obj):
            try:
                target.mesh                # locks per shape, sets _mesh
            except Exception:              # noqa: BLE001
                pass
            self._tessDone.emit()

        self._worker_pool().submit(work)
        return True

    def _on_tess_done(self):
        # A mesh arriving is invisible to scene.revision, so say so plainly
        # or the next reconcile is skipped and the object stays a box.
        self._tess_epoch += 1
        self.update()

    def _refresh_camera_bounds(self):
        """Tell the camera what the drawing spans, so the clip planes wrap
        the model instead of the zoom (GitHub #5).

        Recomputed only when something changed: the bbox sweep is a Python
        loop over every visible object, which at cave-file scale is too dear
        to pay per frame. The grid rides along because it is drawn with the
        same projection — a far plane snug around a small model would
        otherwise crop the grid it sits on. It stretches only the far
        plane, though: the near plane is set by the drawing alone
        (`drawing_bounds`), or a grid at the world's origin would clip a
        georeferenced model away as soon as it was zoomed in on.
        """
        key = (self.scene.revision, self.scene.showing_only,
               self._visible_layers(), self._grid_params, self.grid_visible)
        if self._cam_bounds_key == key:
            return
        self._cam_bounds_key = key
        self._camera_objects = self.scene.visible_objects()
        self.camera.set_drawing_boxes([o.bbox() for o in self._camera_objects])
        box = self.camera.drawing_bounds
        if self.grid_visible:
            extent = float(self._grid_params[0])
            grid = ((-extent, -extent, 0.0), (extent, extent, 0.0))
            if box is None:
                box = grid
            else:
                box = (tuple(min(a, b) for a, b in zip(box[0], grid[0])),
                       tuple(max(a, b) for a, b in zip(box[1], grid[1])))
        self.camera.scene_bounds = box

    def _curvature_range(self) -> float:
        """95th percentile of |curvature| across visible meshes (cached)."""
        rev = (self.scene.revision, self.scene.showing_only)
        cached = getattr(self, "_curv_range_cache", None)
        if cached is not None and cached[0] == rev:
            return cached[1]
        vals = []
        for obj in self.scene.visible_objects():
            c = obj.mesh.curvature
            if len(c):
                vals.append(np.abs(c))
        rng = 1.0
        if vals:
            allv = np.concatenate(vals)
            nz = allv[allv > 1e-9]
            if len(nz):
                rng = float(np.percentile(nz, 95))
        self._curv_range_cache = (rev, max(rng, 1e-9))
        return self._curv_range_cache[1]

    def _drawn_objects(self, hidden_layers=(), hidden_objects=()) -> list:
        """The objects a draw paints, front-most first: what is in sight,
        less what a detail leaves out, its layers and its own hidden
        objects. While a pick puts objects on show, a detail's own hidden
        ones are drawn, being what is on show."""
        # Higher draw_order on top: with GL_LESS the first-drawn wins
        # coincident depth ties, so draw front-most first. Stable, so
        # equal-order objects keep insertion order.
        objects = sorted(self.scene.visible_objects(),
                         key=lambda o: -getattr(o, "draw_order", 0))
        if hidden_layers:
            left_out = self.scene.layers.with_descendants(hidden_layers)
            objects = [o for o in objects if o.layer_id not in left_out]
        if hidden_objects and self.scene.showing_only is None:
            hidden = set(hidden_objects)
            objects = [o for o in objects if o.id not in hidden]
        return objects

    def _shown_here(self) -> list:
        """What can be seen, and so picked, from where you are: the objects
        in sight, less what the detail you are inside leaves out."""
        objects = self.scene.visible_objects()
        detail = (self.layout_view._entered() if self.space != "model"
                  else None)
        if detail is None:
            return objects
        out = detail.left_out(self.scene)
        return [o for o in objects if o.id not in out]

    def _draw_objects(self, mvp, view, mode_override=None,
                      light_background=False, hidden_layers=(),
                      hidden_objects=()):
        """Draw the scene. `hidden_layers` are left out on top of what is
        hidden anyway, with what is under them: a detail's own (#38).

        Cut by the clipping planes wherever it is drawn: a detail on a
        sheet is a view of the model too, and a section is the thing most
        worth putting on a sheet (#94)."""
        clips = self._clip_vectors()
        try:
            self._draw_objects_with_clips(mvp, view, clips, mode_override,
                                          light_background, hidden_layers,
                                          hidden_objects)
        finally:
            # Qt also draws in this context. Leaving clip distances enabled
            # after a failed upload makes its shaders' unwritten distances
            # undefined, so release them even when an object cannot draw.
            self._end_clips(clips)

    @contextmanager
    def _into_detail(self, width: float, height: float, ratio: float,
                     scale_denom: float | None = None,
                     px_per_mm: float | None = None,
                     view: str | None = None):
        """Draw the model into a detail's picture rather than the pane.

        Whatever is measured in pixels while the model draws, a wide
        line's width and a cap's hatch, is measured against the picture
        being made, and a detail's is its own rectangle, or the raster a
        PDF makes of it, never the pane it sits in. See DrawTarget.
        """
        old = self._target
        self._target = DrawTarget(float(width), float(height), float(ratio),
                                  scale_denom, px_per_mm, view)
        try:
            yield
        finally:
            self._target = old

    def _draw_target(self) -> DrawTarget:
        """The picture being drawn into: a detail's, or the pane."""
        if self._target is not None:
            return self._target
        return DrawTarget(float(self.width()), float(self.height()),
                          self.devicePixelRatioF())

    def _target_size(self) -> tuple[float, float]:
        """The picture's width and height, in the pixels a line's width is
        given in. _draw_target without the pixel ratio, which is a call
        into Qt, since every wide line asks this."""
        if self._target is not None:
            return self._target.width, self._target.height
        return float(self.width()), float(self.height())

    def _cap_period(self, spacing_mm: float, ppu: float):
        """How far apart a cap's hatch lines fall, in model units, or None
        for no lines.

        A detail with a scale hatches its cut at the hatch's own spacing on
        the sheet, the way a hidden-line detail does and the way it prints.
        Anywhere else the spacing keeps to the screen, which is what a
        model view zooming in and out needs (section_caps.hatch_period).
        """
        scale = self._draw_target().scale_denom
        if scale:
            return float(spacing_mm) * float(scale) if spacing_mm > 0 \
                else None
        return _caps.hatch_period(spacing_mm, ppu)

    def _draw_objects_with_clips(self, mvp, view, clips, mode_override=None,
                                light_background=False, hidden_layers=(),
                                hidden_objects=()):
        # The matrices arrive float64 and stay that way until each
        # object's anchor is folded in: the fold is the whole fix for
        # far geometry swimming, and it only works before the cast.
        mvp = np.asarray(mvp, np.float64)
        view = np.asarray(view, np.float64)
        flat = mvp.astype(np.float32)     # shared by all unanchored draws
        flat_view = view.astype(np.float32)
        mode = mode_override or self.display_mode
        fill_alpha = {"shaded": 1.0, "ghosted": 0.35, "wireframe": 0.0,
                      "zebra": 1.0, "curvature": 1.0, "draft": 1.0,
                      "rendered": 1.0,
                      # only offscreen renders (a turntable) get here
                      "raytraced": 1.0}[mode]
        curv_range = self._curvature_range() if mode == "curvature" else 0.0
        show_isos = self.shows_isocurves(mode)
        show_edges = self.shows_edges(mode)
        objects = self._drawn_objects(hidden_layers, hidden_objects)
        # A locked layer greys what is on it, as a locked object is greyed.
        # Worked out once a frame over the layers, not once per object.
        layers = self.scene.layers
        locked_layers = {la.id for la in layers.all()
                         if layers.is_locked(la.id)}
        clips_dirty = False           # True while anchored clips are bound
        for i in range(len(clips)):
            GL.glEnable(GL.GL_CLIP_DISTANCE0 + i)
        for prog in (self._mesh_prog, self._line_prog, self._thick_prog,
                     self._point_prog, self._iso_prog):
            self._set_clip_uniforms(prog, clips)
        # What is see-through composits correctly drawn back-to-front, over
        # everything opaque: in a ghosted frame that is the lot, otherwise
        # only the objects with an opacity, drawn last. The opaque ones keep
        # their order, and so can still share draw calls.
        if mode == "ghosted":
            see_through, objects = objects, []
        else:
            see_through = [o for o in objects
                           if (o.material or {}).get("opacity", 1.0) < 1.0]
            if see_through:
                objects = [o for o in objects
                           if (o.material or {}).get("opacity", 1.0) >= 1.0]
        if see_through:
            eye = np.asarray(self.camera.position, float)
            centres, valid = self._centres_for(see_through)
            order = _back_to_front(centres, valid, eye)
            see_through = [see_through[i] for i in order]
        # A caster outside the view can still shade something in it.
        opaque = objects
        # Clipping planes re-express themselves around anchored objects as
        # the loop goes, and rendered mode has its materials, so those
        # frames draw an object at a time.
        if not (clips or mode == "rendered"):
            objects = self._batched(objects, locked_layers, mode,
                                    light_background)
        objects = objects + see_through
        objects = self._cull(mvp, objects)
        if mode == "rendered":
            pixel = self._ambient_occlusion(opaque, objects, mvp, view, clips)
            self._use(self._mesh_prog)
            GL.glUniform1f(self._uloc(self._mesh_prog, "uAOPixel"), pixel)
        max_level = self._cloud_budget(
            [o for o in objects if not isinstance(o, _Batch)])
        # Uniform state belongs to the program, not the draw call. The
        # display-mode uniforms are the same for every object in the
        # frame, so they are set once here; the matrices moved into the
        # loop when anchors arrived, where _set_mvp still collapses
        # them to one upload per frame while everything is near home.
        self._use(self._mesh_prog)
        GL.glUniform1i(self._uloc(self._mesh_prog, "uZebra"),
                       1 if mode == "zebra" else 0)
        GL.glUniform1i(self._uloc(self._mesh_prog, "uDraft"),
                       1 if mode == "draft" else 0)
        GL.glUniform1f(self._uloc(self._mesh_prog, "uDraftCos"),
                       math.sin(math.radians(self.draft_angle)))
        GL.glUniform1f(self._uloc(self._mesh_prog, "uCurvRange"), curv_range)
        GL.glUniform1i(self._uloc(self._mesh_prog, "uRendered"),
                       1 if mode == "rendered" else 0)
        from ..core.text_object import TextShape
        point_marks = []
        for obj in objects:
            if isinstance(obj, _Batch):
                self._draw_batch(obj, flat, flat_view, fill_alpha,
                                 show_edges, show_isos)
                continue
            if obj.clip_plane is not None and self._target is not None:
                # A sheet shows what a plane cut, not the plane: it is a
                # tool for the model, the way a section line is not drawn
                # on the section it makes.
                continue
            gpu = self._gpu.get(obj.id)
            if gpu is None:
                entry = self._tess_pending.get(obj.id)
                pend = entry[1] if entry is not None else None
                if pend is not None and len(pend):
                    self._preview.update(pend)
                    self._set_line_uniforms(
                        flat, (*self.scene.color_of(obj), 0.5))
                    self._line_width(1.0)
                    GL.glBindVertexArray(self._preview.vao)
                    GL.glDrawArrays(GL.GL_LINES, 0, len(pend))
                continue
            omvp = flat if gpu.anchor is None else anchored(mvp, gpu.anchor)
            oview = flat_view if gpu.anchor is None \
                else anchored(view, gpu.anchor)
            oclips = anchored_clips(clips, gpu.anchor)
            if clips and (gpu.anchor is not None or clips_dirty):
                # The GPU dots the planes with the rebased pos, so an
                # anchored object needs them re-expressed around its
                # anchor, and the next unanchored one needs them back.
                for prog in (self._mesh_prog, self._line_prog,
                             self._thick_prog, self._point_prog,
                             self._iso_prog):
                    self._set_clip_uniforms(prog, oclips)
                clips_dirty = gpu.anchor is not None
            selected = self._looks_selected(obj.id)
            gold = self._selection_color(obj.id) if selected else None
            color = gold if selected else self.scene.color_of(obj)
            lit = self._flash_amount(obj.id)
            if lit:
                color = tuple(c + (f - c) * lit
                              for c, f in zip(color, theme.CHANGE_FLASH))
            locked = obj.locked or obj.layer_id in locked_layers
            if locked and not selected:
                grey = (color[0] + color[1] + color[2]) / 3 * 0.55 + 0.18
                color = (grey, grey, grey)
            if getattr(gpu, "cloud_count", 0):
                self._draw_cloud(gpu, obj, omvp, color, selected, max_level)
                continue
            line_color = color
            surface = color
            hatch_ground = None
            own_ink = False
            if obj.kind == "hatch" and not selected:
                # A hatch is drawn in its layer's hatch colour, or its own;
                # ink is the drawing's, and on a dark model the object's
                # colour stands for it, as it does for every other line.
                ink, hatch_ground = self.scene.hatch_look_of(obj)
                if ink is not None and not locked:
                    color = line_color = tuple(ink)
                    own_ink = True
            if mode == "rendered" and not selected and not locked:
                # An imported object can display one colour and render
                # another; edges stay on the one it displays, the way Rhino
                # draws them.
                surface = self.scene.render_color_of(obj)
            # Surfaces are shaded by multiplying this colour, so a near-black
            # one leaves nothing to shade. Lift the fill only — edges keep the
            # object's real colour, so black stays black in wireframe.
            fill_color = theme.shaded_fill(surface)
            if light_background and not selected and not own_ink:
                # dark linework on paper-white detail backgrounds
                line_color = (min(color[0], 0.3), min(color[1], 0.3),
                              min(color[2], 0.33))

            # editable text is filled like a solid hatch, in its colour
            lettering = isinstance(obj.shape, TextShape)
            if obj.kind == "picture":
                fill_alpha_obj = 0.0
            elif obj.kind == "hatch":
                # a hatch is a mark on the drawing, filled whatever the
                # display mode, as Rhino draws a solid one in wireframe;
                # a line hatch's face is its background, if it has one
                solid_hatch = bool(getattr(obj.shape, "solid", False))
                fill_alpha_obj = 1.0 if solid_hatch or (
                    hatch_ground is not None) else 0.0
            elif lettering:
                fill_alpha_obj = 1.0
            elif obj.clip_plane is not None:
                fill_alpha_obj = 0.18
            else:
                fill_alpha_obj = fill_alpha
            if lettering and obj.shape.background:
                self._draw_text_background(obj.shape, omvp, gpu.anchor,
                                           light_background)
            if fill_alpha_obj > 0 and gpu.tri_count:
                self._use(self._mesh_prog)
                self._set_mvp(self._mesh_prog, omvp)
                self._set_view(self._mesh_prog, oview)
                # A solid hatch is a flat fill in its own colour, as a
                # drawing shows one: lit, a flat disc read as a ball (#33).
                flat_fill = obj.kind == "hatch" or lettering
                GL.glUniform1i(self._uloc(self._mesh_prog, "uFlat"),
                               1 if flat_fill else 0)
                face_color = (line_color if flat_fill else fill_color)
                if flat_fill and hatch_ground is not None \
                        and not getattr(obj.shape, "solid", False):
                    face_color = tuple(hatch_ground)
                GL.glUniform3f(
                    self._uloc(self._mesh_prog, "uColor"), *face_color)
                GL.glUniform1f(
                    self._uloc(self._mesh_prog, "uAlpha"),
                    fill_alpha_obj)
                m = obj.material or {}
                opacity = float(m.get("opacity", 1.0))
                GL.glUniform1f(
                    self._uloc(self._mesh_prog, "uMetallic"),
                    float(m.get("metallic", 0.0)))
                GL.glUniform1f(
                    self._uloc(self._mesh_prog, "uRoughness"),
                    float(m.get("roughness", 0.55)))
                if opacity < 1.0:
                    GL.glUniform1f(
                        self._uloc(self._mesh_prog, "uAlpha"),
                        fill_alpha * opacity)
                if mode == "ghosted" or opacity < 1.0 \
                        or obj.clip_plane is not None:
                    GL.glDepthMask(False)
                GL.glEnable(GL.GL_POLYGON_OFFSET_FILL)
                # lettering in front of its background, which is in front
                # of the plane it stands on
                GL.glPolygonOffset(*((-2.0, -2.0) if lettering
                                     else (1.0, 1.0)))
                GL.glBindVertexArray(gpu.tri_vao)
                GL.glDrawElements(GL.GL_TRIANGLES, gpu.tri_count,
                                  GL.GL_UNSIGNED_INT, ctypes.c_void_p(0))
                GL.glDisable(GL.GL_POLYGON_OFFSET_FILL)
                GL.glDepthMask(True)

            # `not gpu.tri_count` is a curve, a point cloud, an annotation:
            # something whose lines are the object rather than the outline
            # of a face. Those are never what "show edges" is asking about,
            # and switching them off would empty the drawing.
            if gpu.line_count and (selected or show_edges or not gpu.tri_count):
                if selected:
                    edge_color = (*color, 1.0)    # gold, or lit by a flash
                elif obj.kind in ("curve", "hatch"):
                    edge_color = (*line_color, 1.0)
                else:
                    # Keep surface boundaries legible without outlining
                    # every tangency in black over the studio lighting.
                    edge_color = (line_color[0] * 0.35, line_color[1] * 0.35,
                                  line_color[2] * 0.35,
                                  0.22 if mode == "rendered" else 1.0)
                lw = self.scene.screen_width_of(obj)
                self._draw_edges(gpu, omvp, edge_color,
                                 2.2 if selected else lw)
            if lettering and selected:
                dots = self._text_frame_dots(obj.shape.frame_box(), mvp)
                if len(dots):
                    # on its own background's edge, which stands in front
                    if obj.shape.background:
                        GL.glDisable(GL.GL_DEPTH_TEST)
                    self._draw_thick_segments(rebased(dots, gpu.anchor),
                                              omvp, (*gold, 1.0), 2.0)
                    GL.glEnable(GL.GL_DEPTH_TEST)

            # A drag that rebuilds this object every move (fillet,
            # push/pull) leaves the picked indices pointing into the
            # old topology, so its highlight goes quiet until release.
            # Off the shared selection, not this pane's gumball: the
            # drag lives in one pane and every pane draws highlights.
            rebuilding = self.selection.rebuilding == obj.id
            subs = self.selection.subobjects_of(obj.id, "edge") \
                if self.selection.subobjects and not rebuilding else []
            fsubs = self.selection.subobjects_of(obj.id, "face") \
                if self.selection.subobjects and not rebuilding else []
            shown = self._refine.shown(obj) if subs or fsubs else None
            if subs and len(shown.edge_of_segment):
                mask = np.isin(shown.edge_of_segment, subs)
                if mask.any():
                    segs = uploadable(shown, shown.local_edges[mask],
                                      gpu.anchor)
                    # Gold over a dark halo, the control-point markers'
                    # trick, through the screen-space quad shader: a
                    # width glLineWidth cannot cap to a hairline.
                    GL.glDisable(GL.GL_DEPTH_TEST)
                    self._draw_thick_segments(
                        segs, omvp, theme.CONTROL_POINT_EDGE,
                        EDGE_PICK_HALO_PX)
                    self._draw_thick_segments(
                        segs, omvp, (*theme.SELECTION_COLOR, 1.0),
                        EDGE_PICK_PX)
                    GL.glEnable(GL.GL_DEPTH_TEST)
            if fsubs and len(shown.face_of_triangle):
                mask = np.isin(shown.face_of_triangle, fsubs)
                if mask.any():
                    tris = shown.triangles[mask]
                    pts = uploadable(shown, shown.local[tris.ravel()],
                                     gpu.anchor)
                    self._preview.update(pts)
                    self._set_line_uniforms(omvp,
                                            (*theme.SELECTION_COLOR, 0.45))
                    GL.glBindVertexArray(self._preview.vao)
                    GL.glDrawArrays(GL.GL_TRIANGLES, 0, len(pts))
            if obj.clip_plane is not None and clips:
                for prog in (self._mesh_prog, self._line_prog,
                             self._thick_prog, self._point_prog,
                             self._iso_prog):
                    self._set_clip_uniforms(prog, oclips)
            if gpu.iso_count and show_isos:
                if selected:
                    iso_color = (*gold, 0.55)
                elif mode == "wireframe":
                    iso_color = (*color, 0.55)
                else:
                    iso_color = (color[0] * 0.30, color[1] * 0.30,
                                 color[2] * 0.30, 0.8)
                self._draw_isos(gpu, omvp, iso_color)
            if len(obj.mesh.points) and not obj.annotation:
                point_marks.append((omvp, obj.mesh.points, (*line_color, 1.0),
                                    selected, gpu.anchor))
        self._line_width(1.0)
        if clips and mode in CAP_MODES:
            self._draw_section_caps(mvp, view, clips, objects, locked_layers,
                                    mode)
        # Points sit on top. Disabling the depth test alone still let a
        # face drawn later paint over a point on it (#277).
        for matrix, points, color, selected, anchor in point_marks:
            if clips:
                self._set_clip_uniforms(self._line_prog,
                                        anchored_clips(clips, anchor))
            self._draw_point_markers(matrix, points, color, selected,
                                     anchor=anchor)
        if point_marks:
            self._line_width(1.0)

    def _ambient_occlusion(self, objects, visible, mvp, view, clips):
        """Build visibility for just the faces that can hide ambient light."""
        from ..core.text_object import TextShape

        if self._occlusion_failed:
            return 0.0
        casters = [(obj, gpu) for obj in objects
                   if (gpu := self._gpu.get(obj.id)) is not None and gpu.tri_count
                   and obj.kind not in ("hatch", "picture") and not obj.annotation
                   and obj.clip_plane is None
                   and not isinstance(obj.shape, TextShape)]
        if not casters:
            return 0.0
        in_view = {obj.id for obj in visible}
        faces = [pair for pair in casters if pair[0].id in in_view]

        def draw_faces(prog, matrix, batch, eye_view=None):
            flat = matrix.astype(np.float32)
            if eye_view is not None:
                flat_view = eye_view.astype(np.float32)
            self._set_clip_uniforms(prog, clips)
            for _, gpu in batch:
                a = gpu.anchor
                self._set_mvp(prog, flat if a is None else anchored(matrix, a))
                if eye_view is not None:
                    self._set_view(prog, flat_view if a is None
                                   else anchored(eye_view, a))
                if clips:
                    self._set_clip_uniforms(prog, anchored_clips(clips, a))
                GL.glBindVertexArray(gpu.tri_vao)
                GL.glDrawElements(GL.GL_TRIANGLES, gpu.tri_count,
                                  GL.GL_UNSIGNED_INT, ctypes.c_void_p(0))

        try:
            if self._occlusion is None:
                self._occlusion = occlusion.Occlusion(
                    _compile(MESH_VERT, occlusion.GEOMETRY_FRAG),
                    _compile(BG_VERT, occlusion.HORIZON_FRAG),
                    _compile(MESH_VERT, occlusion.HEIGHT_FRAG),
                    _compile(occlusion.GROUND_VERT, occlusion.GROUND_FRAG))
            pixel = self._occlusion.render(self, mvp, view, clips, casters,
                                           faces, draw_faces)
            self._draw_ground_shadow(mvp, clips)
            return pixel
        except Exception:
            # An optional pass must never take down the pane. Report once,
            # then retry only on a fresh GL context.
            self._occlusion_failed = True
            print("serp3d: ambient occlusion unavailable", file=sys.stderr)
            traceback.print_exc()
            return 0.0

    def _batched(self, objects, locked_layers, mode, light_background) -> list:
        """`objects` with runs of alike ones replaced by a `_Batch` each.

        Only neighbours are merged, so the draw order holds and coincident
        faces settle the way they did. What is special about an object keeps
        it out and it draws as ever: picked, a section plane, a hatch, its
        own material, dashes, far from home. Asked every frame rather than
        kept, because colours and locks can change without the scene saying
        so, and a batch that draws the wrong colour is worse than a slow one.
        """
        self._batch_draws += 1
        picked = {sub[0] for sub in self.selection.subobjects}
        looks = {}
        items, run, run_look = [], [], None
        built = []

        def finish():
            if len(run) < 2:
                items.extend(obj for obj, _gpu in run)
            else:
                items.append(self._batch_of(run, run_look, built))
            run.clear()

        # Text is filled in its ink colour and may sit on a background,
        # neither of which a batch draws.
        from ..core.text_object import TextShape
        for obj in objects:
            gpu = self._gpu.get(obj.id)
            look = None
            if (gpu is not None and getattr(gpu, "plain", False)
                    and obj.kind in BATCH_KINDS and not obj.material
                    and obj.clip_plane is None and not obj.annotation
                    and not isinstance(obj.shape, TextShape)
                    and obj.id not in picked
                    and obj.id not in self._flashes
                    and not self._looks_selected(obj.id)):
                locked = obj.locked or obj.layer_id in locked_layers
                key = (tuple(obj.color or ()), obj.layer_id, obj.print_width,
                       locked, obj.kind == "curve", gpu.tri_count > 0)
                look = looks.get(key)
                if look is None:
                    look = looks[key] = self._batch_look(
                        obj, locked, mode, light_background)
            if look is None:
                finish()
                items.append(obj)
                continue
            if look is not run_look:
                finish()
                run_look = look
            run.append((obj, gpu))
            if (gpu.mesh_key % BATCH_CUT_EVERY == 0
                    or len(run) >= BATCH_MAX_OBJECTS):
                finish()
        finish()
        if built:
            self._retire_outgrown(built)
        self._retire_batches()
        return items

    def _batch_of(self, run, look, built) -> _Batch:
        """The batch for a run, built the first time it is seen."""
        key = tuple(gpu.mesh_key for _obj, gpu in run)
        batch = self._batches.get(key)
        if batch is None:
            batch = _Batch([self._refine.shown(obj) for obj, _gpu in run],
                           key)
            self._batches[key] = batch
            built.append(key)
        batch.look = look
        batch.last_draw = self._batch_draws
        return batch

    def _retire_outgrown(self, built):
        """Give back, straight away, the batches that new ones in `built`
        leave with nothing to draw: one holding a mesh that has gone, by a
        delete or an edit, and the shorter run a new one grew out of, as a
        file loads in waves. Only a batch this draw passed over goes, and
        never for a longer run: a sheet whose details show different parts
        of a run builds the long one once and keeps it."""
        live = {gpu.mesh_key for gpu in self._gpu.values()}
        grown = {}
        for key in built:
            grown.setdefault(key[0], []).append(key)
        for key in [k for k, b in self._batches.items()
                    if b.last_draw != self._batch_draws
                    and (not live.issuperset(k)
                         or any(len(k) < len(new) and new[:len(k)] == k
                                for new in grown.get(k[0], ())))]:
            self._batches.pop(key).gpu.release()

    def _retire_batches(self):
        """Give back the batches that have stopped being drawn, now and then
        rather than every draw: selecting an object and letting go of it
        wants the same batches again."""
        if self._batch_draws % BATCH_KEEP_DRAWS:
            return
        oldest = self._batch_draws - BATCH_KEEP_DRAWS
        for key in [k for k, b in self._batches.items()
                    if b.last_draw < oldest]:
            self._batches.pop(key).gpu.release()

    def _batch_look(self, obj, locked, mode, light_background) -> tuple:
        """(fill, edges, edge width, isocurves): the colours the object loop
        works out, for an object with nothing special about it."""
        color = self.scene.color_of(obj)
        if locked:
            grey = (color[0] + color[1] + color[2]) / 3 * 0.55 + 0.18
            color = (grey, grey, grey)
        line = color
        if light_background:
            line = (min(color[0], 0.3), min(color[1], 0.3),
                    min(color[2], 0.33))
        edge = (*line, 1.0) if obj.kind == "curve" else (
            line[0] * 0.35, line[1] * 0.35, line[2] * 0.35, 1.0)
        iso = (*color, 0.55) if mode == "wireframe" else (
            color[0] * 0.30, color[1] * 0.30, color[2] * 0.30, 0.8)
        return (theme.shaded_fill(color), edge,
                self.scene.screen_width_of(obj), iso)

    def _draw_batch(self, batch, mvp, view, fill_alpha, show_edges, show_isos):
        """A batch, as the object loop would draw each object in it."""
        gpu = batch.gpu
        fill, edge, width, iso = batch.look
        if fill_alpha > 0 and gpu.tri_count:
            prog = self._mesh_prog
            self._use(prog)
            self._set_mvp(prog, mvp)
            self._set_view(prog, view)
            GL.glUniform1i(self._uloc(prog, "uFlat"), 0)
            GL.glUniform3f(self._uloc(prog, "uColor"), *fill)
            GL.glUniform1f(self._uloc(prog, "uAlpha"), fill_alpha)
            GL.glUniform1f(self._uloc(prog, "uMetallic"), 0.0)
            GL.glUniform1f(self._uloc(prog, "uRoughness"), 0.55)
            GL.glEnable(GL.GL_POLYGON_OFFSET_FILL)
            GL.glPolygonOffset(1.0, 1.0)
            GL.glBindVertexArray(gpu.tri_vao)
            GL.glDrawElements(GL.GL_TRIANGLES, gpu.tri_count,
                              GL.GL_UNSIGNED_INT, ctypes.c_void_p(0))
            GL.glDisable(GL.GL_POLYGON_OFFSET_FILL)
        if gpu.line_count and (show_edges or not gpu.tri_count):
            self._draw_edges(gpu, mvp, edge, width)
        if gpu.iso_count and show_isos:
            self._draw_isos(gpu, mvp, iso)

    def _draw_section_caps(self, mvp, view, clips, objects, locked_layers,
                           mode):
        """Close every solid a live clipping plane cuts with a cap, in its
        section's fill (see ui/section_caps.py for how).

        After the objects, so a cap is hidden behind whatever is in front
        of it; on the stencil, so only the inside of a solid is capped.
        """
        if not self._cap_prog or self._cap_quad is None:
            return
        planes = _caps.cap_planes(self._clip_frames())
        solids = []
        for obj in objects:
            gpu = self._gpu.get(obj.id)
            if (obj.kind == "solid" and gpu is not None and gpu.tri_count
                    and obj.mesh_ready and obj.mesh.bounds() is not None):
                solids.append((obj, gpu))
        if not planes or not solids:
            self._cut_lines.end_frame()
            return
        boxes = [obj.mesh.bounds() for obj, _gpu in solids]
        lows = np.array([b[0] for b in boxes], float)
        highs = np.array([b[1] for b in boxes], float)
        # Measured in the picture being made, along its own right: a
        # detail's, not the pane's or the model camera's.
        target = self._draw_target()
        width, height = target.width * target.ratio, target.height * target.ratio
        right = np.asarray(view, float)[0, :3]
        GL.glEnable(GL.GL_STENCIL_TEST)
        try:
            for i, plane in enumerate(planes):
                through = _caps.straddling(lows, highs, plane.origin,
                                           plane.normal)
                cut = [solids[k] for k in np.flatnonzero(through)]
                if not cut:
                    continue
                others = [p.equation for j, p in enumerate(planes) if j != i]
                ppu = _caps.pixels_per_unit(mvp, plane.origin, right,
                                            width, height)
                reach = max(float(np.linalg.norm(
                    np.asarray(corner, float) - np.asarray(plane.origin)))
                    for obj, _gpu in cut for corner in obj.mesh.bounds())
                by_id = {obj.id: (obj, gpu) for obj, gpu in cut}
                fills = {obj.id: self.scene.section_fill_of(obj)
                         for obj, _gpu in cut}
                looks = [(obj.id, _caps.cap_style(
                    fills[obj.id],
                    self._cap_color(obj, locked_layers, mode)))
                    for obj, _gpu in cut]
                for style, ids in _caps.group_by_style(looks):
                    self._count_into_stencil(
                        mvp, plane, [by_id[oid][1] for oid in ids])
                    self._lay_cap(mvp, plane, others, style, ppu,
                                  reach * 1.5 + 1.0)
                self._draw_cut_lines(mvp, plane, others,
                                     [(obj, fills[obj.id]) for obj, _ in cut])
        finally:
            self._cut_lines.end_frame()
            GL.glDisable(GL.GL_STENCIL_TEST)
            GL.glDisable(GL.GL_POLYGON_OFFSET_FILL)
            GL.glColorMask(True, True, True, True)
            GL.glDepthMask(True)
            GL.glEnable(GL.GL_DEPTH_TEST)
            # the clip distances as the objects had them, for _end_clips
            for k in range(_caps.MAX_PLANES):
                (GL.glEnable if k < len(clips) else GL.glDisable)(
                    GL.GL_CLIP_DISTANCE0 + k)

    def _cap_color(self, obj, locked_layers, mode):
        """The colour a cap shades from: the object's, greyed on a locked
        layer the way its faces are, and its render colour when rendered."""
        locked = obj.locked or obj.layer_id in locked_layers
        color = self.scene.color_of(obj)
        if locked:
            grey = (color[0] + color[1] + color[2]) / 3 * 0.55 + 0.18
            return (grey, grey, grey)
        if mode == "rendered":
            return self.scene.render_color_of(obj)
        return color

    def _count_into_stencil(self, mvp, plane, gpus):
        """How many of these solids each pixel of the plane lies inside, on
        the stencil: only this plane cutting, every face counted whether
        anything hides it or not, a back face one up and a front face one
        down."""
        GL.glClear(GL.GL_STENCIL_BUFFER_BIT)
        GL.glColorMask(False, False, False, False)
        GL.glDepthMask(False)
        GL.glDisable(GL.GL_DEPTH_TEST)
        GL.glStencilFunc(GL.GL_ALWAYS, 0, 0xFF)
        GL.glStencilOpSeparate(GL.GL_FRONT, GL.GL_KEEP, GL.GL_KEEP,
                               GL.GL_DECR_WRAP)
        GL.glStencilOpSeparate(GL.GL_BACK, GL.GL_KEEP, GL.GL_KEEP,
                               GL.GL_INCR_WRAP)
        GL.glEnable(GL.GL_CLIP_DISTANCE0)
        for k in range(1, _caps.MAX_PLANES):
            GL.glDisable(GL.GL_CLIP_DISTANCE0 + k)
        prog = self._count_prog
        self._use(prog)
        GL.glUniform1i(self._uloc(prog, "uClipCount"), 1)
        for gpu in gpus:
            GL.glUniformMatrix4fv(self._uloc(prog, "uMVP"), 1, GL.GL_TRUE,
                                  anchored(mvp, gpu.anchor))
            GL.glUniform4fv(self._uloc(prog, "uClips"), 1, np.asarray(
                anchored_clips([plane.equation], gpu.anchor), np.float32))
            GL.glBindVertexArray(gpu.tri_vao)
            GL.glDrawElements(GL.GL_TRIANGLES, gpu.tri_count,
                              GL.GL_UNSIGNED_INT, ctypes.c_void_p(0))

    def _lay_cap(self, mvp, plane, others, style, ppu, extent):
        """The sheet over the plane where the stencil says solid, cut by
        every other plane, hidden by anything nearer. Set back a touch, the
        way a face is, so its cut line lies on it the way an edge does."""
        GL.glColorMask(True, True, True, True)
        GL.glDepthMask(True)
        GL.glEnable(GL.GL_DEPTH_TEST)
        GL.glEnable(GL.GL_POLYGON_OFFSET_FILL)
        GL.glPolygonOffset(1.0, 1.0)
        GL.glStencilFunc(GL.GL_NOTEQUAL, 0, 0xFF)
        GL.glStencilOp(GL.GL_KEEP, GL.GL_KEEP, GL.GL_KEEP)
        for k in range(_caps.MAX_PLANES):
            (GL.glEnable if k < len(others) else GL.glDisable)(
                GL.GL_CLIP_DISTANCE0 + k)
        origin = np.asarray(plane.origin, float)
        prog = self._cap_prog
        self._use(prog)
        GL.glUniformMatrix4fv(self._uloc(prog, "uMVP"), 1, GL.GL_TRUE,
                              anchored(mvp, origin))
        GL.glUniform3f(self._uloc(prog, "uU"), *plane.u)
        GL.glUniform3f(self._uloc(prog, "uV"), *plane.v)
        GL.glUniform1i(self._uloc(prog, "uClipCount"), len(others))
        if others:
            GL.glUniform4fv(self._uloc(prog, "uClips"), len(others),
                            np.asarray(anchored_clips(others, origin),
                                       np.float32))
        period = self._cap_period(style.spacing_mm, ppu)
        pattern = style.pattern if period else _caps.PLAIN
        GL.glUniform1i(self._uloc(prog, "uPattern"), pattern)
        GL.glUniform1f(self._uloc(prog, "uPeriod"), period or 1.0)
        GL.glUniform1f(self._uloc(prog, "uAngle"), style.angle)
        GL.glUniform3f(self._uloc(prog, "uFill"), *style.fill)
        GL.glUniform4f(self._uloc(prog, "uLine"), *style.line)
        if pattern == _caps.FAMILIES:
            fam_a, fam_b, dashes = _caps.family_uniforms(style.families)
            GL.glUniform1i(self._uloc(prog, "uFamilyCount"),
                           len(style.families))
            GL.glUniform4fv(self._uloc(prog, "uFamA"), _caps.MAX_FAMILIES,
                            fam_a)
            GL.glUniform4fv(self._uloc(prog, "uFamB"), _caps.MAX_FAMILIES,
                            fam_b)
            GL.glUniform1fv(self._uloc(prog, "uDash"), len(dashes), dashes)
        self._cap_quad.draw(extent)
        GL.glDisable(GL.GL_POLYGON_OFFSET_FILL)

    def _draw_cut_lines(self, mvp, plane, others, cut):
        """The line round every cap one plane lays, where the plane meets
        each solid's faces, in the width and colour the solid's section
        says (#82). `cut` is (object, section fill) for every solid the
        plane passes through.

        Not on the stencil: half the line's width lies outside the cap.
        Cut by every other plane, as the cap is, but not by this one: the
        line lies on it, and would come and go with the rounding. Drawn a
        hair nearer than it is, so an edge or an isocurve that happens to
        lie on the plane too goes under it rather than through it in
        dashes. About the plane's origin, as the cap is, so a model far
        from the world's origin still draws in small float32 numbers. In a
        detail, at its print width on the sheet (#94).
        """
        groups: dict = {}
        px_per_mm = self._draw_target().px_per_mm
        for obj, fill in cut:
            style = _caps.cut_line_style(fill, px_per_mm)
            if self._looks_selected(obj.id):
                # A picked solid shows where it is cut, in gold: on a
                # sheet the cut can be all there is to see of it, and its
                # own edges are gone with the half the plane took away.
                width = max(2.2, style[1] if style is not None else 0.0)
                style = ((*self._selection_color(obj.id), 1.0), width)
            if style is None:
                continue
            segs = self._cut_lines.segments(obj.id, obj.mesh, plane)
            if len(segs):
                groups.setdefault(style, []).append(segs)
        if not groups:
            return
        origin = np.asarray(plane.origin, float)
        GL.glDisable(GL.GL_STENCIL_TEST)
        GL.glEnable(GL.GL_POLYGON_OFFSET_FILL)      # the wide line's quads
        GL.glPolygonOffset(0.0, -2.0)
        try:
            for k in range(_caps.MAX_PLANES):
                (GL.glEnable if k < len(others) else GL.glDisable)(
                    GL.GL_CLIP_DISTANCE0 + k)
            self._set_clip_uniforms(self._thick_prog,
                                    anchored_clips(others, origin))
            for (color, width), parts in groups.items():
                self._draw_thick_segments(
                    (np.concatenate(parts) - origin).astype(np.float32),
                    anchored(mvp, origin), color, width)
        finally:
            GL.glDisable(GL.GL_POLYGON_OFFSET_FILL)
            GL.glEnable(GL.GL_STENCIL_TEST)

    def _draw_point_markers(self, mvp, points, color, selected: bool,
                            anchor=None):
        """Point crosses sized at each point's depth, not the orbit plane."""
        pts = rebased(points, anchor)
        depth = _marker_depths(mvp, pts, self.camera.distance)
        sizes = depth * (0.009 if selected else 0.007)
        axes = np.eye(3, dtype=np.float32) * sizes[:, None, None]
        segs = np.stack([pts[:, None] - axes, pts[:, None] + axes], axis=2)
        self._preview.update(segs.reshape(-1, 3).astype(np.float32))
        self._set_line_uniforms(mvp, color)
        self._line_width(2.6 if selected else 1.8)
        GL.glDisable(GL.GL_DEPTH_TEST)
        GL.glBindVertexArray(self._preview.vao)
        GL.glDrawArrays(GL.GL_LINES, 0, len(pts) * 6)
        GL.glEnable(GL.GL_DEPTH_TEST)

    def _end_clips(self, clips):
        for i in range(len(clips)):
            GL.glDisable(GL.GL_CLIP_DISTANCE0 + i)
        for prog in (self._mesh_prog, self._line_prog, self._thick_prog,
                     self._point_prog, self._iso_prog):
            self._set_clip_uniforms(prog, [])

    # ------------------------------------------------------------ point clouds

    def _cloud_budget(self, objects) -> int:
        """Which LOD levels this frame draws of the clouds in `objects`,
        and a note in the status bar when that is not all of them."""
        counts = []
        for obj in objects:
            gpu = self._gpu.get(obj.id)
            if gpu is not None and getattr(gpu, "cloud_count", 0):
                counts.append((gpu.cloud_levels, gpu.cloud_count))
        if not counts:
            if self.cloud_lod is not None:
                self.cloud_lod = None
            return 2
        level = cloud_level_budget(counts, self.point_budget)
        total = sum(c_all for _, c_all in counts)
        drawn = sum((c[level] if c is not None else c_all)
                    for c, c_all in counts)
        lod = (level, drawn, total)
        if lod != self.cloud_lod:
            self.cloud_lod = lod
            self._say_cloud_lod()
        return level

    def cloud_lod_note(self) -> str:
        """What the frame is doing about the point budget, for people."""
        lod = self.cloud_lod
        if lod is None or lod[1] >= lod[2]:
            return ""
        return (f"Point clouds thinned to level {lod[0]}: drawing "
                f"{lod[1]:,} of {lod[2]:,} points")

    def _say_cloud_lod(self):
        note = self.cloud_lod_note()
        win = self.window()
        bar = getattr(win, "statusBar", None)
        if bar is None or win is self:
            return
        try:
            if note:
                bar().showMessage(note, 6000)
            else:
                bar().clearMessage()
        except Exception:                                # noqa: BLE001
            pass                    # a status line is never worth a frame

    def _draw_cloud(self, gpu, obj, mvp, color, selected: bool,
                    max_level: int):
        count = gpu.cloud_count
        if gpu.cloud_levels is not None:
            count = gpu.cloud_levels[min(max_level, len(gpu.cloud_levels) - 1)]
        if count:
            prog = self._point_prog
            self._use(prog)
            self._set_mvp(prog, mvp)
            GL.glUniform1f(self._uloc(prog, "uPointSize"),
                           self.point_size * (1.5 if selected else 1.0))
            GL.glUniform3f(self._uloc(prog, "uColor"), *color)
            # Coloured points keep their colour, tinted when selected so
            # the scan still reads as a scan; uncoloured ones take the
            # object's colour, or the selection colour outright.
            if selected:
                mix = 0.6 if gpu.cloud_colored else 1.0
            else:
                mix = 0.0 if gpu.cloud_colored else 1.0
            GL.glUniform1f(self._uloc(prog, "uColorMix"), mix)
            GL.glBindVertexArray(gpu.cloud_vao)
            GL.glDrawArrays(GL.GL_POINTS, 0, int(count))
        if selected:
            mn, mx = obj.bbox()
            segs = rebased(_bbox_segments(mn, mx), gpu.anchor)
            self._preview.update(segs)
            self._set_line_uniforms(mvp, (*self._selection_color(obj.id), 1.0))
            self._line_width(1.0)
            GL.glBindVertexArray(self._preview.vao)
            GL.glDrawArrays(GL.GL_LINES, 0, len(segs))

    def _draw_ground_shadow(self, mvp, clips):
        """Composite the overhead map once on z=0, preserving background alpha."""
        ao = self._occlusion
        prog = ao.ground_prog
        self._use(prog)
        plane = anchored(mvp, (ao.center[0], ao.center[1], 0.0))
        plane[:, :2] *= ao.side * 0.5
        self._set_mvp(prog, plane)
        GL.glUniform1i(self._uloc(prog, "uHeight"), 2)
        GL.glBindVertexArray(self._bg_vao)
        try:
            for i in range(len(clips)):
                GL.glDisable(GL.GL_CLIP_DISTANCE0 + i)
            GL.glDisable(GL.GL_DEPTH_TEST)
            GL.glBlendFuncSeparate(GL.GL_SRC_ALPHA, GL.GL_ONE_MINUS_SRC_ALPHA,
                                   GL.GL_ZERO, GL.GL_ONE)
            GL.glDrawArrays(GL.GL_TRIANGLE_STRIP, 0, 4)
        finally:
            GL.glBlendFunc(GL.GL_SRC_ALPHA, GL.GL_ONE_MINUS_SRC_ALPHA)
            GL.glEnable(GL.GL_DEPTH_TEST)
            for i in range(len(clips)):
                GL.glEnable(GL.GL_CLIP_DISTANCE0 + i)

    def _draw_text_background(self, text, mvp, anchor, light: bool):
        """The patch of drawing colour text sits on, hiding what lies
        behind it: pulled a hair towards the eye, so it covers the lines in
        its own plane, with the lettering a hair further still."""
        a, b, c, d = text.frame_box()
        tris = rebased(np.array([a, b, c, a, c, d]), anchor)
        colour = (1.0, 1.0, 1.0) if light else theme.TEXT_BACKGROUND
        self._preview.update(tris)
        self._set_line_uniforms(mvp, (*colour, 1.0))
        GL.glEnable(GL.GL_POLYGON_OFFSET_FILL)
        GL.glPolygonOffset(-1.0, -1.0)
        GL.glBindVertexArray(self._preview.vao)
        GL.glDrawArrays(GL.GL_TRIANGLES, 0, len(tris))
        GL.glDisable(GL.GL_POLYGON_OFFSET_FILL)

    def _text_frame_dots(self, corners, mvp) -> np.ndarray:
        """The dotted frame round picked text, through its frame's
        `corners` as `mvp` takes them, its dots a fixed number of pixels
        apart however far the view is zoomed."""
        from ..core.text_object import dotted_frame
        clip = np.c_[corners, np.ones(len(corners))] @ np.asarray(
            mvp, float).T
        if (clip[:, 3] <= 1e-12).any():
            return np.zeros((0, 2, 3))    # a corner behind the eye
        width, height = self._target_size()
        screen = clip[:, :2] / clip[:, 3:] * (width / 2, height / 2)
        return dotted_frame(corners, screen, TEXT_FRAME_DOT_GAP_PX,
                            TEXT_FRAME_DOT_PX)

    def _draw_thick_segments(self, segments, mvp, color, width: float):
        """Fresh segments at an honest pixel width, capped drivers or not.

        The same uniforms _draw_edges sets on the thick program, minus
        the static mesh buffer.
        """
        if not len(segments):
            return
        self._preview_thick.update(np.asarray(segments, np.float32))
        prog = self._thick_prog
        self._use(prog)
        self._set_mvp(prog, np.asarray(mvp, np.float32))
        self._set_uniform(prog, "uViewport", GL.glUniform2f,
                          *self._target_size())
        self._set_uniform(prog, "uWidthPx", GL.glUniform1f, float(width))
        self._set_color4(prog, color)
        GL.glBindVertexArray(self._preview_thick.vao)
        GL.glDrawElements(GL.GL_TRIANGLES, self._preview_thick.count,
                          GL.GL_UNSIGNED_INT, ctypes.c_void_p(0))

    def _draw_edges(self, gpu, mvp, color, width: float):
        """Object edges at a given pixel width. Wide lines fall back to a
        screen-space quad shader where GL_LINES are capped (llvmpipe)."""
        if width <= self._max_line_width + 0.25 or not gpu.thick_count:
            self._set_line_uniforms(mvp, color)
            self._line_width(width)
            GL.glBindVertexArray(gpu.line_vao)
            GL.glDrawArrays(GL.GL_LINES, 0, gpu.line_count)
            return
        prog = self._thick_prog
        self._use(prog)
        # asarray, not astype: astype copies even when the dtype already
        # matches, and a fresh array every object defeated _set_mvp entirely —
        # this is the path llvmpipe takes for every wide line it draws.
        self._set_mvp(prog, np.asarray(mvp, np.float32))
        self._set_uniform(prog, "uViewport", GL.glUniform2f,
                          *self._target_size())
        self._set_uniform(prog, "uWidthPx", GL.glUniform1f, float(width))
        self._set_color4(prog, color)
        GL.glBindVertexArray(gpu.thick_vao)
        GL.glDrawElements(GL.GL_TRIANGLES, gpu.thick_count,
                          GL.GL_UNSIGNED_INT, ctypes.c_void_p(0))

    def _drawing_through(self):
        """The detail the running command is drawing through, or None.

        Never for a paper command: one of those inside a detail is still
        writing on the paper. A curve command says "any" and means it — in a
        detail it draws in the model, on bare paper it draws on the sheet — so
        the entered detail is what decides for it. Everything that has to turn
        one space into the other asks this, so there is one answer.
        """
        if self.space == "model" or self.point_space == "paper":
            return None
        return self.layout_view._entered()

    def active_cplane(self):
        """The plane being drawn on right now.

        Inside a detail that is the plane the detail looks at, because that is
        where its picks land: on the world plane instead, a rectangle drawn in
        a front view has both corners on one line of it and comes out
        degenerate, and a circle comes out lying flat, edge-on to the view it
        was drawn in.
        """
        detail = self._drawing_through()
        if detail is None:
            return self.cplane
        from .layout_view import detail_plane
        return detail_plane(detail)

    def _detail_eye(self):
        """The detail everything is being seen through, as a camera, or None.

        Unlike `_drawing_through` this does not care what a running command
        wants: picking an object inside a detail is looking at the model
        whether anything is running or not.
        """
        if self.space == "model":
            return None
        detail = self.layout_view._entered()
        if detail is None:
            return None
        from .layout_view import DetailEye
        return DetailEye(self.layout_view, detail)

    def _eye(self):
        """What screen positions are measured through: a detail, or the
        camera. Everything that projects to pick or to snap asks this."""
        return self._detail_eye() or self.camera

    def _live_gumball(self):
        """The gumball a press, a hover or a keystroke is talking to.

        On bare paper what is picked is a sheet item, and the sheet's own
        gumball moves it in millimetres. Anywhere else — the model window, or
        inside a detail, where what is picked is a model object — it is the
        model's. One question, asked in every place that routes to a handle,
        so the three of them can never disagree about which one is live.
        """
        if self.space != "model" and self.layout_view._entered() is None:
            return self.layout_view.gumball
        return self.gumball

    def _pick_mode(self) -> str:
        """The display mode picking should believe.

        Inside a detail that is the detail's own: a wireframe view has no
        faces to hit, whatever the model window behind it is set to.
        """
        if self.space != "model":
            detail = self.layout_view._entered()
            if detail is not None:
                return detail.display_mode
        return self.display_mode

    def _on_paper(self, pts) -> np.ndarray:
        """Points as paper millimetres, wherever they came from.

        A model point picked through a detail has to come back out through
        the same window it went in, or it lands on the sheet at the model's
        own numbers.
        """
        arr = np.asarray(pts, float).reshape(-1, 3)
        entered = self._drawing_through()
        if entered is None:
            return arr
        from ..core.layout import detail_project
        out = np.zeros_like(arr)
        for i, p in enumerate(arr):
            out[i, :2] = detail_project(entered, p)
        return out

    def _snap_to_draw(self):
        """The snap to mark: the one under a point being picked, or under a
        grip or sheet item being dragged, which lands where a pick would."""
        if self.point_mode or (self.space != "model"
                               and self.layout_view.dragging()):
            return self._active_snap
        return None

    def _draw_preview(self, mvp):
        pts = self._preview_data
        markers = self._marker_points
        if self.space != "model" and self._drawing_through() is not None:
            pts = self._on_paper(pts) if len(pts) else pts
            markers = [self._on_paper([m])[0] for m in markers]
        snap = self._snap_to_draw()
        # An elevator standing before the first point has no leg drawn
        # against it, so without the axis itself on screen Ctrl looks like
        # it did nothing at all.
        held = (self._locked_axis()
                if self.point_mode and self.space == "model" else None)
        guides = (self.point_guides
                  if self.point_mode and self.space == "model" else None)
        tracked, live = self._guides_to_draw()
        if (len(pts) == 0 and not markers and snap is None and held is None
                and not guides and not tracked and live is None):
            return
        segs = [pts] if len(pts) else []

        def marker_size(point):
            if self.space != "model":
                return 5.0 / max(self.layout_view.px_per_mm, 1e-6)
            local = rebased([point], self._frame_anchor)
            return _marker_depths(mvp, local, self.camera.distance)[0] * 0.008

        for m in markers:
            m = np.asarray(m, float)
            for axis in np.eye(3) * marker_size(m):
                segs.append(np.stack([m - axis, m + axis]))
        GL.glDisable(GL.GL_DEPTH_TEST)
        if held is not None:
            # under everything else, and faint: it is the rule being drawn
            # against, not a thing being drawn
            self._preview.update(rebased(
                _axis_guide(held[0], held[1], self.camera.distance * 4.0),
                self._frame_anchor))
            self._draw_lines(self._preview, mvp,
                             (*theme.SELECTION_COLOR, 0.35), 1.0)
        if tracked or live is not None:
            self._draw_smart_guides(mvp, tracked, live)
        on_line = snap is not None and snap[1] == "tan"
        for base, axis in guides or ():
            # a tangent line to move along: the colour of the control points
            # it belongs to, and plainer than a lock, since it only pulls.
            # Brighter and heavier while the point is on it, so letting go
            # of the line is as plain as catching it.
            self._preview.update(rebased(
                _axis_guide(base, axis, self.camera.distance * 4.0),
                self._frame_anchor))
            self._draw_lines(self._preview, mvp,
                             (*theme.CONTROL_POINT, 1.0 if on_line else 0.6),
                             2.0 if on_line else 1.0)
        if segs:
            allpts = np.concatenate(segs)
            self._preview.update(rebased(allpts, self._frame_anchor))
            self._draw_lines(self._preview, mvp,
                             (*theme.SELECTION_COLOR, 0.9), 1.6)
        if snap is not None:
            if self.space != "model":
                # A snap inside a detail is a model point drawn on the paper,
                # so bring it back through the window. Both it and a native
                # paper snap use page axes for a visible square marker.
                if self._drawing_through() is not None:
                    at = self._on_paper([snap[0]])[0]
                else:
                    at = np.asarray(snap[0], float)
                axes = (np.array([1.0, 0.0, 0.0]), np.array([0.0, 1.0, 0.0]))
                # Wider than a detail's corner grip, which is painted over
                # the top of it: a marker the grip's size was hidden by the
                # grip it landed on, so a snapped corner looked unsnapped.
                reach = marker_size(at) * 1.8
            else:
                at = np.asarray(snap[0], float)
                axes = self.camera.right_up()
                reach = marker_size(at) * 0.95
            segs = _snap_marker(snap[1], at, *axes, reach)
            self._preview.update(rebased(segs, self._frame_anchor))
            self._draw_lines(self._preview, mvp,
                             _snap_marker_color(self.space), 2.0)
        GL.glEnable(GL.GL_DEPTH_TEST)

    def _guides_to_draw(self):
        """(tracked points, the live hit) while a model pick is under way."""
        sg = self.snaps.guides
        if not (self.point_mode and sg.enabled
                and sg.space == self._guide_key()):
            return (), None
        tracked = tuple(sg.tracked)
        if sg.borrowed_edge is not None and sg.parallels:
            tracked = tracked + (sg.borrowed_edge,)
        return tracked, sg.live

    def _draw_smart_guides(self, mvp, tracked, live):
        """The guide the cursor is on, dashed, and the tracked points.

        Only the live guide is drawn: a tracked point is a small cross until
        the cursor comes near one of its lines, so a handful of them never
        cross-hatch the view.
        """
        w, h = self.width(), self.height()
        model = self.space == "model"

        def place(points):
            """On a sheet everything is drawn in paper millimetres, a model
            point seen through a detail brought out onto the page first."""
            arr = np.asarray(points, float).reshape(-1, 3)
            return arr if model else self._on_paper(arr)

        def pixel(at):
            if model:
                return float(cv_marker_size(at, self.camera, w, h, 1.0)[0])
            return 1.0 / max(self.layout_view.px_per_mm, 1e-9)

        if live is not None:
            px = pixel(np.asarray(live.point, float))
            for top, foot in live.plumbs:
                # where a guide comes down from a point above the plane
                a, b = place([top, foot])
                self._preview.update(rebased(
                    _dashes(a, b, 2.0 * px, 4.0 * px, 0.0).reshape(-1, 3),
                    self._frame_anchor))
                self._draw_lines(self._preview, mvp,
                                 (*theme.GUIDE_OTHER, 0.35), 1.0)
            for start, end, kind, source in live.draw:
                a, b = place([start, end])
                self._preview.update(rebased(
                    _dashes(a, b, 6.0 * px, 4.0 * px, 44.0 * px).reshape(
                        -1, 3), self._frame_anchor))
                # the last point's guides sit a shade back from the ones you
                # chose to track
                self._draw_lines(self._preview, mvp,
                                 (*_GUIDE_COLOURS.get(kind, theme.GUIDE_OTHER)[:3],
                                  0.7 if source == "last" else 0.95), 1.0)
        edges = [t for t in tracked if not hasattr(t, "point")]
        tracked = [t for t in tracked if hasattr(t, "point")]
        if edges:
            # the edge whose direction is on offer, lit in the guides' colour
            self._preview.update(rebased(place(edges), self._frame_anchor))
            self._draw_lines(self._preview, mvp, (*theme.GUIDE_PARALLEL, 0.8),
                             2.0)
        if tracked:
            pts = place([t.point for t in tracked])
            if model:
                right, up = self.camera.right_up()
                sizes = cv_marker_size(pts, self.camera, w, h, 5.0)
            else:
                right, up = np.array([1.0, 0, 0]), np.array([0, 1.0, 0])
                sizes = np.full(len(pts), 5.0 * pixel(None))
            segs = np.concatenate([_snap_marker("tracked", p, right, up, s)
                                   for p, s in zip(pts, sizes)])
            self._preview.update(rebased(segs, self._frame_anchor))
            self._draw_lines(self._preview, mvp,
                             theme.TRACKED_POINT if model
                             else theme.TRACKED_POINT_PAPER, 1.5)

    def _draw_subd_cages(self, mvp):
        """A Sub-D with a face, edge or vertex held shows its cage, so what
        the gumball is moving can be seen: the cage's edges and vertices,
        the held vertices gold and on top. The rest is depth-tested, which
        hides the back of the cage behind its own surface."""
        held: dict = {}
        for oid, kind, idx in self.selection.subobjects:
            if kind in ("face", "edge", "vertex"):
                held.setdefault(oid, {}).setdefault(kind, []).append(idx)
        if not held:
            return
        w, h = self.width(), self.height()
        right, up = self.camera.right_up()
        for oid, parts in held.items():
            obj = self.scene.get(oid)
            if obj is None or obj.kind != "subd" or oid in self.cv_enabled:
                continue
            shape = obj.shape
            pts = np.asarray(shape.vertices, float)
            poly = pts[shape.topology.cage.edges].reshape(-1, 3)
            self._preview.update(rebased(poly, self._frame_anchor))
            self._draw_lines(self._preview, mvp, theme.CONTROL_NET, 1.0)
            moving = set(shape.part_vertices(
                parts.get("face", ()), parts.get("edge", ()),
                parts.get("vertex", ())).tolist())
            for on_top in (False, True):
                keep = [i for i in range(len(pts)) if (i in moving) == on_top]
                if not keep:
                    continue
                if on_top:
                    GL.glDisable(GL.GL_DEPTH_TEST)
                at = pts[keep]
                half = cv_marker_size(at, self.camera, w, h,
                                      CV_HELD_PX if on_top else CV_MARK_PX)
                fill = (theme.SELECTION_COLOR + (1.0,) if on_top
                        else theme.CONTROL_POINT + (1.0,))
                quads = cv_marker_quads(at, right, up, half)
                self._preview.update(rebased(quads, self._frame_anchor))
                self._set_line_uniforms(mvp, fill)
                GL.glBindVertexArray(self._preview.vao)
                GL.glDrawArrays(GL.GL_TRIANGLES, 0, len(quads))
                edge = cv_marker_outline(at, right, up, half)
                self._preview.update(rebased(edge, self._frame_anchor))
                self._draw_lines(self._preview, mvp,
                                 theme.CONTROL_POINT_EDGE, 1.5)
                if on_top:
                    GL.glEnable(GL.GL_DEPTH_TEST)

    def _draw_control_points(self, mvp):
        self._draw_subd_cages(mvp)
        if not self.cv_enabled:
            return
        w, h = self.width(), self.height()
        right, up = self.camera.right_up()
        GL.glDisable(GL.GL_DEPTH_TEST)
        for obj_id in list(self.cv_enabled):
            obj = self.scene.get(obj_id)
            if obj is None:
                self.cv_enabled.discard(obj_id)
                continue
            pts, grid = self._cv_entry(obj)
            if pts is None or len(pts) < 2:
                continue
            # control polygon (or control net for surfaces, or a cage's
            # edges, which come as pairs of point indices)
            segs = []
            if isinstance(grid, np.ndarray):
                segs.append(pts[grid])
            elif grid is None:
                segs.append(np.stack([pts[:-1], pts[1:]], axis=1))
            else:
                nu, nv = grid
                net = pts.reshape(nu, nv, 3)
                for i in range(nu):
                    segs.append(np.stack([net[i, :-1], net[i, 1:]], axis=1))
                for j in range(nv):
                    segs.append(np.stack([net[:-1, j], net[1:, j]], axis=1))
            poly = np.concatenate(segs).reshape(-1, 3)
            self._preview.update(rebased(poly, self._frame_anchor))
            self._draw_lines(self._preview, mvp, theme.CONTROL_NET, 1.0)
            # Each point is a small square facing the screen, at the same size
            # on the glass wherever it is, with a dark border round it so it
            # reads on a pale object as well as against the background. The
            # held ones are gold and larger, so you can see which of them the
            # gumball has hold of.
            picked = set(self.selection.subobjects_of(obj_id, "cv"))
            for held in (False, True):
                keep = [i for i in range(len(pts)) if (i in picked) == held]
                if not keep:
                    continue
                at = pts[keep]
                half = cv_marker_size(at, self.camera, w, h,
                                      CV_HELD_PX if held else CV_MARK_PX)
                fill = (theme.SELECTION_COLOR + (1.0,) if held
                        else theme.CONTROL_POINT + (1.0,))
                quads = cv_marker_quads(at, right, up, half)
                self._preview.update(rebased(quads, self._frame_anchor))
                self._set_line_uniforms(mvp, fill)
                GL.glBindVertexArray(self._preview.vao)
                GL.glDrawArrays(GL.GL_TRIANGLES, 0, len(quads))
                edge = cv_marker_outline(at, right, up, half)
                self._preview.update(rebased(edge, self._frame_anchor))
                self._draw_lines(self._preview, mvp,
                                 theme.CONTROL_POINT_EDGE, 1.5)
        GL.glEnable(GL.GL_DEPTH_TEST)

    def _draw_combs(self, mvp):
        """Curvature combs: quills perpendicular to the curve, length
        proportional to curvature."""
        if not self.comb_enabled:
            return
        from ..core import geometry as _g
        from OCP.BRepLProp import BRepLProp_CLProps
        GL.glDisable(GL.GL_DEPTH_TEST)
        for obj_id in list(self.comb_enabled):
            obj = self.scene.get(obj_id)
            if obj is None or obj.kind != "curve":
                self.comb_enabled.discard(obj_id)
                continue
            quills = []
            envelope = []
            max_k = 1e-12
            samples = []
            for edge in _g.edges_of(obj.shape):
                ad = _g.occ.edge_adaptor(edge)
                t0, t1 = ad.FirstParameter(), ad.LastParameter()
                props = BRepLProp_CLProps(ad, 2, 1e-9)
                for i in range(81):
                    t = t0 + (t1 - t0) * i / 80
                    props.SetParameter(t)
                    p = props.Value()
                    k = props.Curvature()
                    n = _g.gp_Dir()
                    if k > 1e-12:
                        try:
                            props.Normal(n)
                        except Exception:
                            k = 0.0
                    samples.append((np.array([p.X(), p.Y(), p.Z()]),
                                    np.array([n.X(), n.Y(), n.Z()]), k))
                    max_k = max(max_k, k)
            scale = self.camera.distance * 0.12 / max_k
            prev_tip = None
            for (p, n, k) in samples:
                tip = p - n * k * scale
                quills.append(np.stack([p, tip]))
                if prev_tip is not None:
                    envelope.append(np.stack([prev_tip, tip]))
                prev_tip = tip
            for segs, color, width in (
                    (quills, (0.9, 0.45, 0.85, 0.55), 1.0),
                    (envelope, (0.9, 0.45, 0.85, 0.9), 1.4)):
                if segs:
                    arr = rebased(np.concatenate(segs),
                                  self._frame_anchor)
                    self._preview.update(arr)
                    self._set_line_uniforms(mvp, color)
                    self._line_width(width)
                    GL.glBindVertexArray(self._preview.vao)
                    GL.glDrawArrays(GL.GL_LINES, 0, len(arr))
        GL.glEnable(GL.GL_DEPTH_TEST)

    def _draw_direction_arrows(self, mvp):
        """Which way each curve runs, and which way each surface faces.

        Rhino's Dir. The arrows are a fixed length on the glass, like the
        control point markers, so a curve receding from you does not end up
        with hedgehogs at the near end and specks at the far one.
        """
        if not self.dir_enabled:
            return
        w, h = self.width(), self.height()
        right, up = self.camera.right_up()
        fwd = np.cross(right, up)
        GL.glDisable(GL.GL_DEPTH_TEST)
        for obj_id in list(self.dir_enabled):
            obj = self.scene.get(obj_id)
            if obj is None:
                self.dir_enabled.discard(obj_id)
                continue
            arrows = self._dir_entry(obj)
            if not len(arrows):
                continue
            at = arrows[:, 0]
            length = cv_marker_size(at, self.camera, w, h, ARROW_PX)
            segs = arrow_segments(at, arrows[:, 1], fwd, right, length)
            self._preview.update(rebased(segs, self._frame_anchor))
            self._draw_lines(self._preview, mvp, theme.DIRECTION_ARROW, 1.5)
        GL.glEnable(GL.GL_DEPTH_TEST)

    def _draw_clip_normals(self, mvp):
        """One arrow per clipping plane, pointing toward the visible side.

        A clipping plane is a rectangle and a rectangle looks the same from
        both sides, so until this was drawn there was nothing on screen that
        said which half of the model the plane was about to take. Drawn over
        the top of everything, because a plane lying flat against a face is
        exactly when you need to be told. Seen head on, a ring with a cross
        or a dot stands in for the arrow (`clip_end_on_marks`).
        """
        frames = self._clip_frames(shown=True)
        if not frames:
            return
        w, h = self.width(), self.height()
        passes = clip_normal_arrows(frames, self.camera, w, h)
        passes += [(segs, color) for _kind, segs, color
                   in clip_end_on_marks(frames, self.camera, w, h)]
        GL.glDisable(GL.GL_DEPTH_TEST)
        for segs, color in passes:
            # Through the screen-space quad shader: macOS and llvmpipe cap
            # glLineWidth at one pixel, and a hairline ring is no sign.
            self._draw_thick_segments(
                rebased(segs, self._frame_anchor).reshape(-1, 2, 3),
                mvp, color, CLIP_MARK_LINE_PX)
        GL.glEnable(GL.GL_DEPTH_TEST)

    def _draw_selection_box(self, w, h):
        if not self._box_active or self._press_pos is None \
                or self._box_end is None:
            return
        def ndc(px, py):
            return (2 * px / max(w, 1) - 1, 1 - 2 * py / max(h, 1), 0.0)
        a = ndc(self._press_pos.x(), self._press_pos.y())
        b = ndc(self._box_end.x(), self._box_end.y())
        corners = np.array([
            a, (b[0], a[1], 0), (b[0], a[1], 0), b,
            b, (a[0], b[1], 0), (a[0], b[1], 0), a,
        ], np.float32)
        crossing = self._box_end.x() < self._press_pos.x()
        color = ((0.9, 0.9, 0.9, 0.8) if crossing
                 else (*theme.SELECTION_COLOR, 0.9))
        GL.glDisable(GL.GL_DEPTH_TEST)
        self._preview.update(corners)
        self._draw_lines(self._preview, np.eye(4, dtype=np.float32),
                         color, 1.0)
        GL.glEnable(GL.GL_DEPTH_TEST)

    def _draw_frame_guides(self, w, h):
        """Cinema aspect-ratio frame guides with dimmed letterbox."""
        if not self.frame_aspect:
            return
        margin = 0.04
        avail_w = w * (1 - 2 * margin)
        avail_h = h * (1 - 2 * margin)
        if avail_w / avail_h > self.frame_aspect:
            fh = avail_h
            fw = fh * self.frame_aspect
        else:
            fw = avail_w
            fh = fw / self.frame_aspect
        x0, x1 = (w - fw) / 2, (w + fw) / 2
        y0, y1 = (h - fh) / 2, (h + fh) / 2

        def ndc(px, py):
            return (2 * px / w - 1, 1 - 2 * py / h, 0.0)

        GL.glDisable(GL.GL_DEPTH_TEST)
        # dim outside the frame
        quads = [
            (0, 0, w, y0), (0, y1, w, h),
            (0, y0, x0, y1), (x1, y0, w, y1),
        ]
        for (qx0, qy0, qx1, qy1) in quads:
            a, b = ndc(qx0, qy0), ndc(qx1, qy0)
            c, d = ndc(qx1, qy1), ndc(qx0, qy1)
            tris = np.array([a, b, c, a, c, d], np.float32)
            self._preview.update(tris)
            self._set_line_uniforms(np.eye(4, dtype=np.float32),
                                    (0.02, 0.02, 0.03, 0.55))
            GL.glBindVertexArray(self._preview.vao)
            GL.glDrawArrays(GL.GL_TRIANGLES, 0, 6)
        # frame outline + centre cross
        corners = [ndc(x0, y0), ndc(x1, y0), ndc(x1, y1), ndc(x0, y1)]
        segs = []
        for i in range(4):
            segs.append(np.array([corners[i], corners[(i + 1) % 4]]))
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        cross = min(fw, fh) * 0.03
        segs.append(np.array([ndc(cx - cross, cy), ndc(cx + cross, cy)]))
        segs.append(np.array([ndc(cx, cy - cross), ndc(cx, cy + cross)]))
        pts = np.concatenate(segs).astype(np.float32)
        self._preview.update(pts)
        self._set_line_uniforms(np.eye(4, dtype=np.float32),
                                (0.95, 0.85, 0.55, 0.9))
        self._line_width(1.4)
        GL.glBindVertexArray(self._preview.vao)
        GL.glDrawArrays(GL.GL_LINES, 0, len(pts))
        GL.glEnable(GL.GL_DEPTH_TEST)

    def _draw_axis_triad(self, view, w, h):
        """Small world-axis indicator in the bottom-left corner (NDC space)."""
        rot = view[:3, :3]
        size = 0.055
        aspect = w / max(h, 1)
        cx, cy = -0.92, -0.86
        origin = np.array([cx, cy, 0.0], np.float32)
        segs, colors = [], []
        for axis, color in (((1, 0, 0), theme.GRID_AXIS_X),
                            ((0, 1, 0), theme.GRID_AXIS_Y),
                            ((0, 0, 1), (0.35, 0.55, 0.9, 0.9))):
            d = rot @ np.asarray(axis, np.float32)
            tip = origin + np.array([d[0] * size / aspect, d[1] * size, 0.0],
                                    np.float32)
            segs.append(np.stack([origin, tip]))
            colors.append(color)
        GL.glDisable(GL.GL_DEPTH_TEST)
        identity = np.eye(4, dtype=np.float32)
        for seg, color in zip(segs, colors):
            self._preview.update(seg.astype(np.float32))
            self._set_line_uniforms(identity, color)
            self._line_width(2.0)
            GL.glBindVertexArray(self._preview.vao)
            GL.glDrawArrays(GL.GL_LINES, 0, 2)
        GL.glEnable(GL.GL_DEPTH_TEST)
        self._line_width(1.0)

    # ------------------------------------------------------------- public API

    def set_ghost(self, shape):
        """Translucent preview of a pending command result (or None).

        A pending detail view is a window onto the model rather than a shape,
        so there is nothing to tessellate: the sheet draws it the way it draws
        the details already on it.
        """
        from ..core.layout import DetailView, Hatch, TextNote
        from ..core.picture import PictureShape
        from ..core.text_object import TextShape
        self._ghost_texts = ([shape] if isinstance(shape, TextShape)
                             else list(getattr(shape, "texts", ())))
        had_picture = (self._ghost_picture is not None
                       or self.layout_view._ghost_picture is not None)
        self._ghost_picture = None
        self.layout_view._ghost_picture = None
        had_note = (self.layout_view._ghost_note is not None
                    or self.layout_view._ghost_hatch is not None)
        self.layout_view._ghost_note = None
        self.layout_view._ghost_hatch = None
        if isinstance(shape, Hatch):
            # a sheet's hatch, about to be placed: drawn the way it will be
            self.layout_view.set_ghost_detail(None)
            self.layout_view._ghost_hatch = shape
            self._ghost = None
            self.update()
            return
        if isinstance(shape, TextNote):
            self.layout_view.set_ghost_detail(None)
            self.layout_view._ghost_note = shape
            self._ghost = None
            self.update()
            return
        if isinstance(shape, DetailView):
            self.layout_view.set_ghost_detail(shape)
            self._update_draw_readout()   # the frame's size is the readout
            self.update()
            return
        self.layout_view.set_ghost_detail(None)
        if isinstance(shape, PictureShape):
            self._ghost = None
            plane = dict(shape.plane)
            plane["alpha"] = float(shape.plane.get("alpha", 1.0)) * 0.55
            ghost = PictureShape(plane)
            if (self.space != "model"
                    and self.layout_view.entered_detail is None):
                self.layout_view._ghost_picture = ghost
            else:
                self._ghost_picture = plane
            self.update()
            return
        if shape is None:
            _forget_ghost_mesh()
            if self._ghost is not None or had_picture or had_note:
                self._ghost = None
                self.update()
            return
        # A solid hatch about to be placed is ghosted as a fill as strong
        # as the lines of any other, not as a tint: it is what it will be.
        from ..core.hatch import HatchGroup, HatchShape
        self._ghost_solid = (isinstance(shape, (HatchShape, HatchGroup))
                             and shape.solid) or isinstance(shape, TextShape)
        self._ghost = _ghost_mesh(shape)
        self.update()

    def _clip_frames(self, view: str | None = None, shown: bool = False):
        """The clipping planes as `view` sees them, the one being drawn
        unless another is named: see clip_plane_frames.

        A plane cuts whether it is shown or not: hiding it, or its layer,
        gets it out of the way of the model it is cutting, and pausing it
        is what stops it. `shown` asks for the ones on screen alone, which
        are the ones to draw an arrow on.

        Native plane geometry is read once a revision, shared by the cut
        and its arrow and by every view that asks; a sheet asks once for
        each detail on it, every frame. Layer visibility can change
        without a scene revision, as can a temporary pick offering hidden
        objects, so both are part of the key the arrows are kept under.
        """
        key = (self.scene.revision, self._visible_layers(),
               self.scene.showing_only)
        cache = getattr(self, "_clip_frames_cache", None)
        if cache is None or cache[0] != key:
            visible = {o.id for o in self.scene.visible_objects()}
            every, shown_frames = [], []
            for plane in (o for o in self.scene.all() if o.clip_plane):
                frame = _plane_frames([plane])      # one read a plane
                every.extend(frame)
                if plane.id in visible:
                    shown_frames.extend(frame)
            cache = (key, every, shown_frames, {})
            self._clip_frames_cache = cache
        view = self._view_drawn() if view is None else view
        frames = cache[3].get((view, shown))
        if frames is None:
            frames = [(o, n, _clipping.cuts(setting, view))
                      for setting, o, n in cache[2 if shown else 1]]
            cache[3][(view, shown)] = frames
        return frames

    def _clip_vectors(self, view: str | None = None) -> list:
        """vec4 clip equations from the planes that cut `view`, the one
        being drawn unless another is named. Keeps the half-space behind
        each plane's normal."""
        frames = self._clip_frames(view)
        cache = getattr(self, "_clip_cache", None)
        if cache is not None and cache[0] is frames:
            return cache[1]
        # Same frames the arrows are drawn from, so what the arrow promises
        # is what the shader does. Four is all the hardware guarantees.
        vecs = [clip_equation(o, n)
                for o, n, on in frames
                if on][:4]
        self._clip_cache = (frames, vecs)
        return vecs

    def _view_drawn(self) -> str:
        """The view being drawn, to a clipping plane: the detail while one
        is, this pane otherwise."""
        target = self._target
        if target is not None and target.view is not None:
            return target.view
        return self.view_key

    def clip_view(self) -> str | None:
        """The view a clipping plane is switched on or off in from this
        pane: the pane's own in the model, the detail you are inside on a
        sheet, and on bare paper none at all."""
        if self.space == "model":
            return self.view_key
        detail = self.layout_view._entered()
        return None if detail is None else detail.id

    def is_cut(self) -> bool:
        """Whether a clipping plane cuts this model pane, in sight or not:
        what the pane's title says, since a hidden plane cuts with nothing
        on screen to show it. A sheet's details are cut to be drawn so."""
        return self.space == "model" and any(
            on for _o, _n, on in self._clip_frames(self.view_key))

    def _set_clip_uniforms(self, prog, clips):
        self._use(prog)
        GL.glUniform1i(self._uloc(prog, "uClipCount"),
                       len(clips))
        if clips:
            GL.glUniform4fv(self._uloc(prog, "uClips"),
                            len(clips), np.asarray(clips, np.float32))

    def _ghost_geometry(self):
        """The pending result's triangles and lines, where they are drawn.

        The same journey the rubber band makes: a ghost of model geometry
        drawn through a detail has to come back out through that detail, or
        it lands on the sheet at the model's own numbers.
        """
        dm = self._ghost
        if dm is None:
            return None, None
        tris, segs = _ghost_corners(dm)
        if self.space != "model" and self._drawing_through() is not None:
            tris = None if tris is None else self._on_paper(tris)
            segs = None if segs is None else self._on_paper(segs)
        return tris, segs

    def _draw_ghost(self, mvp):
        if self._preview is None:
            return
        tris, segs = self._ghost_geometry()
        points = self._ghost.points if self._ghost is not None else []
        if (len(points) and self.space != "model"
                and self._drawing_through() is not None):
            points = self._on_paper(points)
        if tris is None and segs is None and not len(points):
            return
        gold = theme.SELECTION_COLOR
        # on a sheet everything is flat at z=0, so the order it is drawn in is
        # the only thing that says what is on top — same reason the rubber
        # band stops testing depth
        flat = self.space != "model"
        if flat:
            GL.glDisable(GL.GL_DEPTH_TEST)
        if tris is not None:
            pts = rebased(tris, self._frame_anchor)
            self._preview.update(pts)
            self._set_line_uniforms(mvp, (*gold, 0.85 if getattr(
                self, "_ghost_solid", False) else 0.22))
            GL.glDepthMask(False)
            GL.glBindVertexArray(self._preview.vao)
            GL.glDrawArrays(GL.GL_TRIANGLES, 0, len(pts))
            GL.glDepthMask(True)
        if segs is not None:
            segs = rebased(segs, self._frame_anchor)
            self._preview.update(segs)
            self._set_line_uniforms(mvp, (*gold, 0.85))
            self._line_width(1.6)
            GL.glBindVertexArray(self._preview.vao)
            GL.glDrawArrays(GL.GL_LINES, 0, len(segs))
            self._line_width(1.0)
        if not flat:
            for text in getattr(self, "_ghost_texts", ()):
                corners = rebased(text.frame_box(), self._frame_anchor)
                dots = self._text_frame_dots(corners.astype(float), mvp)
                if len(dots):
                    self._draw_thick_segments(dots, mvp, (*gold, 1.0), 2.0)
        if len(points):
            # Free vertices have no face or edge to draw. Use the same marks
            # as placed point objects, after taking model points onto paper.
            if flat:
                from .layout_view import point_marks
                marks = point_marks(points, self.layout_view._point_mark_size())
                self._preview.update(rebased(marks.reshape(-1, 3),
                                            self._frame_anchor))
                self._draw_lines(self._preview, mvp, (*gold, 0.85), 1.8)
            else:
                self._draw_point_markers(mvp, points, (*gold, 0.85), False,
                                         anchor=self._frame_anchor)
            self._line_width(1.0)
        if flat:
            GL.glEnable(GL.GL_DEPTH_TEST)

    def _draw_pending(self, mvp):
        """What the running command would make, and where you are drawing it.

        One call, because a paint path that draws the rubber band and forgets
        the ghost turns a rectangle into a line from corner to corner.
        """
        self._draw_ghost(mvp)
        self._draw_preview(mvp)
        self._draw_script_preview(mvp)

    def _draw_script_preview(self, mvp):
        """Script reviews are independent from the active command's ghost.

        The scene owns this transient overlay, so new/reopened viewports see
        the same preview and no hidden pane can retain an obsolete copy.
        """
        overlay = getattr(self.scene, "script_preview", None)
        if overlay is None or self.space != "model" or self._preview is None:
            return
        for (tris, segs, points), color in zip(overlay, ((.43, .87, .69), (.95, .40, .35))):
            if len(tris):
                self._preview.update(rebased(tris, self._frame_anchor))
                self._set_line_uniforms(mvp, (*color, .24))
                GL.glDepthMask(False)
                GL.glBindVertexArray(self._preview.vao)
                GL.glDrawArrays(GL.GL_TRIANGLES, 0, len(tris))
                GL.glDepthMask(True)
            if len(segs):
                GL.glDisable(GL.GL_DEPTH_TEST)
                self._preview.update(rebased(segs, self._frame_anchor))
                self._draw_lines(self._preview, mvp, (*color, .92), 1.8)
                GL.glEnable(GL.GL_DEPTH_TEST)
            if len(points):
                self._preview.update(rebased(points, self._frame_anchor))
                self._set_line_uniforms(mvp, (*color, .9))
                GL.glPointSize(4.0)
                GL.glBindVertexArray(self._preview.vao)
                GL.glDrawArrays(GL.GL_POINTS, 0, len(points))

    def set_preview(self, segments: np.ndarray | None,
                    markers: list | None = None):
        """Segments: (K,2,3) rubber-band lines; markers: picked points."""
        if segments is None or len(segments) == 0:
            self._preview_data = np.zeros((0, 3))
            self._draw_span = None
        else:
            # float64 until rebased: float32 out at survey coordinates is
            # a grid half a metre wide, and a short leg falls onto one node
            arr = np.asarray(segments, float)
            # the last leg runs from the newest picked point to the cursor:
            # that is the length worth showing while you draw
            self._draw_span = (arr[-1][0].copy(), arr[-1][1].copy())
            self._preview_data = arr.reshape(-1, 3)
        self._marker_points = list(markers or [])
        # A leg and a frame are two answers to the same question, so setting
        # either one puts the other away. This is the one every command comes
        # through, and it runs first.
        self._draw_frame = None
        # move the label with the preview that owns it, so it is already in
        # the right place when the frame goes out; paintGL repeats this only
        # to follow the camera when the view moves mid-pick
        self._update_draw_readout()
        self.update()

    def set_frame_readout(self, sides, at):
        """The sides of a box being dragged out, to read at the corner `at`.

        What a rubber band would have said, for the commands that cannot have
        one: their ghost is already under the cursor, so a band could only cut
        across it, and its length would measure a diagonal rather than the
        thing being drawn.
        """
        self._draw_frame = ((tuple(sides), at)
                            if sides and at is not None
                            and all(s > 1e-9 for s in sides) else None)
        self._update_draw_readout()

    def set_readout_visible(self, on: bool):
        """Whether this pane writes the number, as against drawing the band.

        The pane the cursor is in. See `_update_draw_readout` for why the
        other three are better off without it.
        """
        on = bool(on)
        if on != self._readout_wanted:
            self._readout_wanted = on
            self._update_draw_readout()
            self._show_pick()

    def set_point_mode(self, on: bool):
        self.point_mode = on
        self.setCursor(QCursor(Qt.CursorShape.CrossCursor if on
                               else Qt.CursorShape.ArrowCursor))
        if not on:
            self.set_preview(None)
            self.dir_lock = None
            self._lock_owner = None
            self._guide_hit = None
            self._pick_label.setVisible(False)
            self._rest_timer.stop()
            self._rest_ring.stop()
            self._rest = self._rest_done = None

    @staticmethod
    def _same_point(a, b) -> bool:
        if a is None or b is None:
            return a is None and b is None
        return bool(np.allclose(np.asarray(a, float),
                                np.asarray(b, float), atol=1e-9))

    def _locked_axis(self):
        """The held direction, if it still belongs to the point being picked.

        The lock remembers which point it was taken for rather than being
        cleared by whoever moves on, so a command that picks a run of points
        does not have to know the lock exists: the moment it sets a new base
        the old direction stops applying. An elevator taken before the first
        point remembers having had no base at all, which is a state the
        command leaves as soon as it takes one.
        """
        if self.dir_lock is None:
            return None
        if not self._same_point(self._lock_owner, self.snap_base):
            self.dir_lock = None
            self._lock_owner = None
            return None
        return self.dir_lock

    def locked_direction(self):
        """The held direction, for whoever is not the viewport.

        The command line needs it to turn a typed length into a point.
        """
        return self._locked_axis()

    def aim_direction(self, px: float | None = None,
                      py: float | None = None, guides: bool = True):
        """Where the rubber band is pointing, for a typed length to run along.

        Rhino's distance constraint. The base point and the cursor between
        them already say which way, so a number only has to say how far —
        which is how you draw a line 3400 long after clicking its start.
        Unlike Tab this freezes nothing: it answers for the number being
        typed now, and the next cursor move gives a different answer.

        Taken off `world_point_at` rather than the raw pixel, so the aim is
        the direction on screen: an object snap, the grid, and ortho have
        all had their say by then.
        """
        if px is None:
            if self._last_mouse is None:
                return None
            px, py = self._last_mouse.x(), self._last_mouse.y()
        aim = self.world_point_at(px, py, guides=guides)
        hit = self._guide_hit
        if aim is not None and hit is not None and hit.measure:
            # on a tracked point's guide the number is measured from that
            # point, along the guide: AutoCAD's tracking, and it needs no
            # base point, so a first point can start 20 past a corner
            return hit.along
        if self.snap_base is None or aim is None:
            return None
        base = np.asarray(self.snap_base, float)
        d = np.asarray(aim, float) - base
        if np.linalg.norm(d) < 1e-9:
            return None                     # cursor is on the base point
        return (tuple(base), tuple(normalize(d)))

    def lock_elevation(self, px: float | None = None,
                       py: float | None = None) -> bool:
        """Stand an axis up from the CPlane point under the cursor.

        Tab locks the direction you are already aiming in. This locks the one
        you cannot aim in at all, because a point above the CPlane has no
        cursor position that means it — which is why Rhino gives the job its
        own modifier. What it leaves behind is an ordinary lock, so the
        height comes from the mouse, or from a typed number, exactly as the
        distance along a Tab lock does.
        """
        if self.point_axis is not None:
            return False                    # the command owns its direction
        if px is None:
            if self._last_mouse is None:
                return False
            px, py = self._last_mouse.x(), self._last_mouse.y()
        # take the base off the CPlane, not off whatever is already held:
        # standing a second axis up from a point on the first one is a way
        # to get lost, and Rhino does not offer it either
        held, self.dir_lock = self.dir_lock, None
        base = self.world_point_at(px, py)
        if base is None:
            self.dir_lock = held
            return False
        self.dir_lock = (tuple(base), tuple(normalize(self.cplane.normal)))
        self._lock_owner = self.snap_base
        self.update()
        return True

    def toggle_direction_lock(self, px: float | None = None,
                              py: float | None = None) -> bool:
        """Freeze (or release) the direction from the base to the cursor.

        Ortho covers the four CPlane directions; this covers the one the
        cursor is actually in, which is what drawing off an existing wall
        needs. Returns True if a direction is now locked.
        """
        if self._locked_axis() is not None:
            self.dir_lock = None
            self._lock_owner = None
            self.update()
            return False
        # a command that picks along its own axis already owns the
        # direction — there is nothing left for Tab to decide
        if self.snap_base is None or self.point_axis is not None:
            return False
        if px is None:
            if self._last_mouse is None:
                return False
            px, py = self._last_mouse.x(), self._last_mouse.y()
        aim = self.world_point_at(px, py)
        if aim is None:
            return False
        base = np.asarray(self.snap_base, float)
        d = np.asarray(aim, float) - base
        if np.linalg.norm(d) < 1e-9:
            return False                    # cursor is on the base point
        self.dir_lock = (tuple(base), tuple(normalize(d)))
        self._lock_owner = self.snap_base
        self.update()
        return True

    DISPLAY_MODES = ("shaded", "wireframe", "ghosted", "zebra",
                     "curvature", "technical", "draft", "rendered",
                     "raytraced")
    #: Modes drawn by a renderer outside this widget, which has to start.
    LIVE_MODES = ("raytraced",)

    def set_display_mode(self, mode: str) -> bool:
        """Draw this pane in `mode`. False when raytraced could not start:
        the pane stays as it was, and `live_refusal` and the status bar
        say why."""
        if mode not in self.DISPLAY_MODES:
            raise ValueError(f"Unknown display mode '{mode}'")
        if mode == "raytraced":
            if self._live_source is None and not self._start_live_source():
                # The panel and title menu ticked it already: put them back.
                self.displayModeChanged.emit()
                self._say(self.live_refusal)
                return False
        else:
            self.close_live_source()
        if mode == "curvature":
            from ..core import tessellate as _tess
            if not _tess.curvature_enabled():
                _tess.set_curvature_enabled(True)
            # cached meshes without curvature data must regenerate
            for obj in self.scene.all():
                m = obj._mesh
                if m is not None and m.has_faces and not m.has_curvature:
                    obj._mesh = None
        self.display_mode = mode
        self.displayModeChanged.emit()
        self.update()
        return True

    # -- raytraced: a live renderer's frames --

    def _open_live_source(self):
        """A renderer for this pane's model, or None when there is none.
        The one way one is made, so a test can hand the pane a fake."""
        from .. import raytrace
        return raytrace.open_source(self.scene, self.width(), self.height())

    def _start_live_source(self) -> bool:
        from .. import raytrace
        try:
            source = self._open_live_source()
        except Exception as exc:                 # noqa: BLE001
            # A build that is there but will not load (no device, a driver
            # too old) is a message, not a crash in the middle of a click.
            traceback.print_exc()
            self.live_refusal = f"Raytraced mode could not start: {exc}"
            return False
        if source is None:
            self.live_refusal = (raytrace.why_unavailable()
                                 or "Raytraced mode is not available.")
            if raytrace.offers_download():
                self.cyclesWanted.emit()
            return False
        self.live_refusal = ""
        self._live_source = source
        # The pane can go without leaving the mode (its dock closed), and
        # the render has to stop with it. The slot holds the source, not
        # the pane, which is half torn down by then.
        self._live_closer = lambda *_: source.close()
        self.destroyed.connect(self._live_closer)
        self._live_sent_camera = None
        self._live_sent_revision = self.scene.revision   # opened on this one
        self._live_latest = self._live_seen = self._live_uploaded = None
        self._sync_live_source()
        self._live_timer.start()
        return True

    def _drop_live_source(self):
        """Stop the renderer and forget it. No GL here, so it is safe from
        anywhere, the middle of a paint included."""
        source, self._live_source = self._live_source, None
        self._live_timer.stop()
        if self._live_closer is not None:
            try:
                self.destroyed.disconnect(self._live_closer)
            except (RuntimeError, TypeError):
                pass
            self._live_closer = None
        self._live_latest = self._live_seen = self._live_uploaded = None
        if source is not None:
            try:
                source.close()
            except Exception:                    # noqa: BLE001
                traceback.print_exc()

    def close_live_source(self):
        """Leave nothing of raytraced mode running: the renderer, and the
        texture its frames went into."""
        self._drop_live_source()
        if self._live_tex and self.isValid():
            self.makeCurrent()
            GL.glDeleteTextures(1, [self._live_tex])
            self.doneCurrent()
        self._live_tex = 0
        self._live_tex_size = (0, 0)

    def _sync_live_source(self):
        """Tell the renderer what moved since it last heard. Each restarts
        its render, so only what changed: the camera, then the model."""
        source = self._live_source
        if source is None:
            return
        cam = self.camera
        # Perspective only: a parallel view (Top, Front...) renders in
        # perspective until the source has an orthographic camera.
        view = (tuple(float(c) for c in cam.position),
                tuple(float(c) for c in cam.target),
                tuple(float(c) for c in cam.right_up()[1]),
                float(cam.fov))
        if view != self._live_sent_camera:
            self._live_sent_camera = view
            source.set_camera(*view)
        if self.scene.revision != self._live_sent_revision:
            self._live_sent_revision = self.scene.revision
            source.scene_changed(self.scene)

    def _poll_live(self) -> bool:
        """Take the renderer's newest frame; True when it is one not seen
        before. Only a reference is kept: copying happens on upload, and
        only when a frame is new."""
        source = self._live_source
        if source is None:
            return False
        got = source.frame()
        if got is None or got[0] == self._live_seen:
            return False
        self._live_latest = got
        self._live_seen = got[0]
        return True

    def _poll_live_tick(self):
        try:
            fresh = self._poll_live()
        except Exception as exc:                 # noqa: BLE001
            self._live_broke(exc)
            return
        if fresh:
            self.update()

    def _live_broke(self, exc):
        """The renderer threw: stop asking it things, and go back to shaded
        once this paint is done (leaving frees GL, which wants the context
        to itself)."""
        traceback.print_exc()
        self._drop_live_source()
        note = f"Raytraced mode stopped: {exc}"

        def leave():
            if self.display_mode == "raytraced":
                self.set_display_mode("shaded")
            self._say(note)
        QTimer.singleShot(0, self, leave)

    def _say(self, note: str, ms: int = 8000):
        """A line on the window's status bar, when the pane has a window."""
        win = self.window()
        bar = getattr(win, "statusBar", None)
        if not note or bar is None or win is self:
            return
        try:
            bar().showMessage(note, ms)
        except Exception:                        # noqa: BLE001
            pass                    # a status line is never worth a crash

    # -- what the mode draws, and what the user says instead --

    #: Modes that leave surface isocurves off unless asked: rendered, as a
    #: render showing the wire cage of every surface is not a render (what
    #: GitHub #5 was looking at), and raytraced, which draws no lines.
    _ISO_OFF_MODES = ("rendered", "raytraced")

    def shows_isocurves(self, mode: str | None = None) -> bool:
        """Whether surface isocurves are drawn in this pane.

        The mode decides until somebody says otherwise, and then they do.
        `mode` is for a detail on a sheet, which draws in its own mode
        rather than the pane's; the override is still the pane's own.
        """
        if self._iso_override is not None:
            return self._iso_override
        return (mode or self.display_mode) not in self._ISO_OFF_MODES

    def shows_edges(self, mode: str | None = None) -> bool:
        """Whether surface and mesh edges are drawn in this pane. Every mode
        wants them; the override is there for the odd render that doesn't."""
        return True if self._edge_override is None else self._edge_override

    def set_isocurves(self, on: bool | None):
        """True or False to overrule the mode, None to follow it again."""
        self._iso_override = None if on is None else bool(on)
        self.displayModeChanged.emit()
        self.update()

    def set_edges(self, on: bool | None):
        self._edge_override = None if on is None else bool(on)
        self.displayModeChanged.emit()
        self.update()

    def _aspect(self) -> float:
        """The window's width over its height, which the fit needs: a wide
        window has room at the sides that a square one does not."""
        return self.width() / max(self.height(), 1)

    def _zooms_the_sheet(self):
        """The layout view, when a zoom means what is on screen and not the
        camera.

        On a sheet the camera is the one thing you cannot see, so a zoom that
        drove it moved nothing and looked broken. Answered here rather than in
        each command, because everything that zooms — the commands, the RPC,
        opening a file — comes through these three methods.
        """
        return None if self.space == "model" else self.layout_view

    def zoom_extents(self):
        lv = self._zooms_the_sheet()
        if lv is not None and lv.zoom_extents():
            return
        self.camera.zoom_extents(self.scene.bbox(), self._aspect())
        self.update()

    def _subobject_points(self):
        """World positions of the held sub-objects, or None.

        A held control point, edge or face is a selection the way a whole
        object is, and Zoom Selected used to answer "Nothing selected"
        over the top of a gumball standing on one. Control points follow
        the gumball's rule: only points a pane is showing count, because
        PointsOff leaves the selection as it found it.
        """
        out = []
        for oid, kind, idx in getattr(self.selection, "subobjects", []):
            obj = self.scene.get(oid)
            if obj is None:
                continue
            if kind == "cv":
                if oid not in self.cv_enabled:
                    continue
                pts = self._cv_points(obj)
                if pts is not None and 0 <= idx < len(pts):
                    out.append(np.asarray(pts[idx], float).reshape(1, 3))
            elif kind == "edge":
                mask = obj.mesh.edge_of_segment == idx
                if mask.any():
                    out.append(np.asarray(
                        obj.mesh.edge_segments[mask], float).reshape(-1, 3))
            elif kind == "face":
                tris = obj.mesh.triangles[obj.mesh.face_of_triangle == idx]
                if len(tris):
                    out.append(np.asarray(
                        obj.mesh.vertices[tris.ravel()], float))
        return np.concatenate(out) if out else None

    def selected_bbox(self):
        """The selection's model-space bounds, None when nothing is picked.

        Whole objects and held sub-objects both count, framed together.
        """
        objs = [o for i in self.selection.ids
                if (o := self.scene.get(i)) is not None]
        # o.bbox(), not geometry.bbox(o.shape): objects remember their own
        # bounds, and zooming to a whole drawing would otherwise measure
        # every one of them again.
        corners = [np.array(o.bbox(), float) for o in objs]
        held = self._subobject_points()
        if held is not None:
            corners.append(np.array([held.min(axis=0), held.max(axis=0)]))
        if not corners:
            return None
        boxes = np.array(corners)
        return (tuple(boxes[:, 0].min(axis=0)),
                tuple(boxes[:, 1].max(axis=0)))

    def zoom_selected(self) -> bool:
        """Frame the selection. False when nothing is selected."""
        lv = self._zooms_the_sheet()
        if lv is not None:
            return lv.zoom_selected()
        box = self.selected_bbox()
        if box is None:
            return False
        self.camera.zoom_extents(box, self._aspect())
        self.update()
        return True

    def zoom_to_points(self, p1, p2):
        """Frame the axis-aligned window spanned by two picked points."""
        lv = self._zooms_the_sheet()
        if lv is not None and lv.zoom_window(p1, p2):
            return
        mn = np.minimum(np.asarray(p1, float), np.asarray(p2, float))
        mx = np.maximum(np.asarray(p1, float), np.asarray(p2, float))
        pad = max(float(np.linalg.norm(mx - mn)) * 0.05, 0.5)
        self.camera.zoom_extents((tuple(mn - pad), tuple(mx + pad)),
                                 self._aspect())
        self.update()

    def zoom_steps(self, steps: float):
        """Zoom in or out about the middle of the view, as the wheel does."""
        lv = self._zooms_the_sheet()
        if lv is not None and lv.zoom_steps(steps):
            return
        self.camera.zoom(steps)
        self.update()

    def standard_pose(self, name: str) -> tuple[float, float]:
        """(azimuth, elevation) of a named view in this pane: Isometric
        from the corner the pane was last told."""
        azimuth, elevation = STANDARD_VIEWS[name]
        if name == "isometric":
            azimuth = ISO_CORNERS.get(self.iso_corner, azimuth)
        return azimuth, elevation

    def set_iso_corner(self, corner: str):
        """Which corner Isometric looks from in this pane; turned to now
        when the pane is isometric already."""
        if corner not in ISO_CORNERS:
            raise ValueError(f"Unknown isometric corner '{corner}'")
        self.iso_corner = corner
        if self._view_name == "isometric":
            self.go_to_view("isometric")
        self._settings_changed()

    def place_camera(self, eye, target) -> bool:
        """Stand the camera at `eye` looking at `target`, the way the
        camera command's Place does. False when the two are one point."""
        direction = np.subtract(eye, target)
        dist = float(np.linalg.norm(direction))
        if not math.isfinite(dist) or dist < 1e-9:
            return False
        d = direction / dist
        cam = self.camera
        cam.target = np.asarray(target, float)
        cam.distance = dist
        cam.azimuth = math.atan2(d[1], d[0])
        cam.elevation = math.asin(float(np.clip(d[2], -1, 1)))
        self.update()
        return True

    def set_view(self, name: str):
        self.camera.set_standard_view(name)
        if name == "isometric":
            self.camera.azimuth, self.camera.elevation = \
                self.standard_pose(name)
        self._view_name = name
        self._take_the_views_plane(name)
        self.viewChanged.emit(name)
        self.update()

    def _take_the_views_plane(self, name: str):
        """Draw on the plane this view faces.

        A pane looking along the world XY plane sends its pick ray straight
        down it, parallel, never meeting it, so a Front or a Right pane could
        not name a point at all: the cursor moved and nothing was emitted, the
        click landed and there was nothing to place. Half a four-pane layout
        was somewhere you could look but not draw. Facing the plane you are
        drawing on is also what gives a line begun in Top and finished in
        Front its height, and what puts a grid in those panes instead of the
        world grid seen edge-on as a line.

        A plane set by hand is a decision already made and is left alone; the
        `cplane` command's World is how you hand the choice back to the view.
        """
        from ..core.cplane import PRESETS
        if self._own_cplane:
            return
        make = PRESETS.get(name)
        self.cplane = make() if make is not None else PRESETS["world"]()

    def screenshot(self, path: str) -> bool:
        img = self.grabFramebuffer()
        return img.save(path)

    def render_model_image(self, camera, px_w: int, px_h: int):
        """Render the model through `camera` at any size, offscreen.

        The turntable and the replay renderer draw here: same shaders,
        same theme, same display mode as the pane, at whatever resolution
        the clip wants rather than whatever size the window happens to be.
        """
        from PySide6.QtOpenGL import QOpenGLFramebufferObject
        self.makeCurrent()
        try:
            fbo = QOpenGLFramebufferObject(
                px_w, px_h,
                QOpenGLFramebufferObject.Attachment.CombinedDepthStencil)
            fbo.bind()
            GL.glViewport(0, 0, px_w, px_h)
            self._reset_gl_state()
            GL.glEnable(GL.GL_BLEND)
            GL.glBlendFunc(GL.GL_SRC_ALPHA, GL.GL_ONE_MINUS_SRC_ALPHA)
            GL.glEnable(GL.GL_DEPTH_TEST)
            GL.glClearColor(*theme.VIEWPORT_BG_BOTTOM, 1.0)
            GL.glClear(GL.GL_COLOR_BUFFER_BIT | GL.GL_DEPTH_BUFFER_BIT)
            GL.glDisable(GL.GL_DEPTH_TEST)
            self._use(self._bg_prog)
            GL.glUniform3f(self._uloc(self._bg_prog, "uTop"),
                           *theme.VIEWPORT_BG_TOP)
            GL.glUniform3f(self._uloc(self._bg_prog, "uBottom"),
                           *theme.VIEWPORT_BG_BOTTOM)
            GL.glBindVertexArray(self._bg_vao)
            GL.glDrawArrays(GL.GL_TRIANGLE_STRIP, 0, 4)
            GL.glEnable(GL.GL_DEPTH_TEST)
            self._sync_gpu()
            proj = camera.proj_matrix(px_w, px_h)
            view = camera.view_matrix()
            mvp64 = proj @ view
            self._draw_objects(mvp64, view)
            img = fbo.toImage()
            fbo.release()
            ratio = self.devicePixelRatioF()
            GL.glViewport(0, 0, int(self.width() * ratio),
                          int(self.height() * ratio))
            return img
        except Exception:                                  # noqa: BLE001
            return None
        finally:
            self.doneCurrent()

    def render_detail_image(self, detail, px_w: int, px_h: int):
        """Render a detail's 3D content offscreen (for PDF export)."""
        from PySide6.QtOpenGL import QOpenGLFramebufferObject
        self.makeCurrent()
        try:
            fbo = QOpenGLFramebufferObject(
                px_w, px_h,
                QOpenGLFramebufferObject.Attachment.CombinedDepthStencil)
            fbo.bind()
            GL.glViewport(0, 0, px_w, px_h)
            GL.glClearColor(0.98, 0.98, 0.97, 1.0)
            GL.glClear(GL.GL_COLOR_BUFFER_BIT | GL.GL_DEPTH_BUFFER_BIT)
            GL.glEnable(GL.GL_DEPTH_TEST)
            self._reset_gl_state()        # a different target, a fresh start
            self._sync_gpu()
            proj, view = self.layout_view.detail_matrices(detail, px_w, px_h)
            mvp64 = proj @ view
            # A raster for the PDF, so its own pixels are what a line is
            # measured in, and a sheet's millimetre is the detail's width
            # in them over its width on the sheet.
            with self._into_detail(px_w, px_h, 1.0,
                                   None if detail.perspective
                                   else detail.scale_denom,
                                   px_w / max(detail.w, 1e-9), detail.id):
                self._draw_objects(mvp64, view,
                                   mode_override=detail.display_mode,
                                   light_background=True,
                                   hidden_layers=detail.hidden_layers,
                                   hidden_objects=detail.hidden_objects)
            img = fbo.toImage()
            fbo.release()
            ratio = self.devicePixelRatioF()
            GL.glViewport(0, 0, int(self.width() * ratio),
                          int(self.height() * ratio))
            return img
        except Exception:
            return None
        finally:
            self.doneCurrent()

    # -------------------------------------------------------------- picking

    def window_checkpoint(self, label: str):
        if self.history is not None:
            self.history.checkpoint(label)

    def window_discard_checkpoint(self):
        if self.history is not None:
            self.history.discard_checkpoint()

    def set_space(self, space: str):
        """Switch between model space and a layout (by id)."""
        self.space = space
        self.layout_view.entered_detail = None
        if space != "model":
            self.layout_view._fitted_for = None
        self.set_preview(None)
        self.update()

    def world_point_at(self, px: float, py: float, guides: bool = True):
        """Point for the pixel: object snap if near one, else CPlane (z=0).

        On a sheet this is paper millimetres (x, y, 0) — except inside an
        entered detail, where a command asking for a model point gets the
        model point that detail is showing. `point_space` is what says which
        of the two the caller means.

        In the model, smart guides come after the object snaps and before
        the plane; `guides=False` leaves them out, for a number typed
        through the API, which no cursor is aiming."""
        self._guide_hit = None
        free = self._snaps_held_off()
        sg = self.snaps.guides
        steer = guides and not free and sg.enabled
        frame = self._guide_frame() if steer else None
        if frame is not None:
            sg.enter(frame.key)
        sg.live = None
        if self.space != "model":
            self._active_snap = None
            x, y = self.layout_view.screen_to_paper(px, py)
            entered = self._drawing_through()
            if entered is not None:
                # Inside a detail you are picking in the model, so the model's
                # own features are what to land on — through the detail,
                # because that is where they appear on screen. Before the grid,
                # for the reason it is before it in the model: the grid is
                # where a point goes when nothing better is near it.
                snap = None if free else self.snaps.find(
                    self._eye(), px, py, self.width(), self.height(),
                    base_point=self.snap_base,
                    pending_points=self.pending_points,
                    picked_points=self.picked_points,
                    clip=self._clip_vectors(entered.id))
                if snap is not None:
                    self._active_snap = snap
                    return snap[0]
                if frame is not None:
                    hit = self._resolve_guides(px, py, frame)
                    if hit is not None:
                        return self._take_guide(hit)
                from ..core.layout import detail_model_point
                return detail_model_point(
                    entered, x, y,
                    self.grid_snap_step if self.grid_snap else 0.0)
            snap = (None if free
                    else self.layout_view.note_snap(px, py, self.snaps))
            locked = self._locked_axis() or self.point_axis
            if locked is not None:
                base, axis = (np.asarray(v, float) for v in locked)
                unit = normalize(axis)
                hit = np.asarray(snap[0] if snap is not None else (x, y, 0.0))
                distance = float(np.dot(hit - base, unit))
                if snap is not None:
                    self._active_snap = snap
                else:
                    if frame is not None:
                        stop = sg.stop_on(frame.eye, self.width(),
                                          self.height(), px, py, base, unit,
                                          base + distance * unit,
                                          cplane=frame.cplane)
                        if stop is not None:
                            return self._take_guide(stop)
                    if self.grid_snap and self.grid_snap_step > 0:
                        distance = round(distance / self.grid_snap_step) \
                            * self.grid_snap_step
                return tuple(float(c) for c in base + distance * unit)
            if snap is not None:
                self._active_snap = snap
                return snap[0]
            shift = bool(QApplication.queryKeyboardModifiers()
                         & Qt.KeyboardModifier.ShiftModifier)
            ortho = self.snap_base is not None and (self.ortho != shift)
            if frame is not None and not ortho:
                hit = self._resolve_guides(px, py, frame)
                if hit is not None:
                    return self._take_guide(hit)
            if self.grid_snap and self.grid_snap_step > 0:
                step = self.grid_snap_step
                x, y = round(x / step) * step, round(y / step) * step
            if ortho:
                bx, by, _ = self.snap_base
                if self.point_frame:
                    x, y = square_corner(bx, by, x, y)
                elif abs(x - bx) >= abs(y - by):
                    y = by
                else:
                    x = bx
                way = np.array([x - bx, y - by, 0.0])
                if frame is not None and not self.point_frame \
                        and np.linalg.norm(way) > 1e-12:
                    stop = sg.stop_on(frame.eye, self.width(), self.height(),
                                      px, py, self.snap_base, way,
                                      (float(x), float(y), 0.0),
                                      cplane=frame.cplane)
                    if stop is not None:
                        return self._take_guide(stop)
            return (float(x), float(y), 0.0)
        # Alt held is a free click: no snap and no guide, the way Rhino's Alt
        # suspends its object snaps. A pull you cannot switch off leaves the
        # spots beside what it pulls to out of reach.
        locked = self._locked_axis() or self.point_axis
        if locked is not None:
            base, axis = (np.asarray(v, float) for v in locked)
            unit = normalize(axis)
            # A held direction used to switch the object snaps off, which
            # left no way to run a line out to the height of something
            # already drawn. The snap cannot pull the point off the line,
            # but it can say where along it the thing it found sits.
            snap = None if free else self.snaps.find(
                self.camera, px, py, self.width(), self.height(),
                base_point=self.snap_base,
                pending_points=self.pending_points,
                picked_points=self.picked_points,
                clip=self._clip_vectors(self.view_key))
            if snap is not None:
                self._active_snap = snap
                t = float(np.dot(np.asarray(snap[0], float) - base, unit))
                return tuple(float(c) for c in base + t * unit)
            self._active_snap = None
            origin, direction = self.camera.ray_through(
                px, py, self.width(), self.height())
            t = ray_line_parameter(origin, direction, base, axis)
            if t is None:
                return None
            if steer:
                # the line holds the cursor; a tracked point can only say
                # where along it to stop: the elevator at a corner's height
                stop = sg.stop_on(self.camera, self.width(), self.height(),
                                  px, py, base, unit, base + t * unit,
                                  cplane=self.cplane)
                if stop is not None:
                    return self._take_guide(stop)
            if self.grid_snap:
                t = round(t / self.grid_snap_step) * self.grid_snap_step
            return tuple(float(c) for c in base + t * unit)
        snap = None if free else self.snaps.find(
            self.camera, px, py, self.width(), self.height(),
            base_point=self.snap_base, pending_points=self.pending_points,
            picked_points=self.picked_points,
            clip=self._clip_vectors(self.view_key))
        if snap is not None:
            self._active_snap = snap
            return snap[0]
        self._active_snap = None
        # ortho constrains to the dominant CPlane axis from the base point;
        # Shift is the momentary override (toggles the persistent setting)
        shift = bool(QApplication.queryKeyboardModifiers()
                     & Qt.KeyboardModifier.ShiftModifier)
        ortho = self.snap_base is not None and (self.ortho != shift)
        # A command's own guide (Move's tangent line) is its offer for this
        # pick, so it takes the cursor before smart guides do, and like a
        # held line it stops level with the points you tracked.
        on = None if free else self._on_point_guide(px, py)
        if on is not None:
            if steer and self._point_guide_line is not None:
                line_base, line_unit = self._point_guide_line
                stop = sg.stop_on(self.camera, self.width(), self.height(),
                                  px, py, line_base, line_unit,
                                  np.asarray(on, float), cplane=self.cplane)
                if stop is not None:
                    return self._take_guide(stop)
            # marked like any other snap, so you can see it has caught
            self._active_snap = (on, "tan")
            return on
        if steer and not ortho:
            hit = self._resolve_guides(px, py, frame)
            if hit is not None:
                return self._take_guide(hit)
        origin, direction = self.camera.ray_through(px, py, self.width(),
                                                    self.height())
        hit = ray_plane(origin, direction, self.cplane.origin,
                        self.cplane.normal)
        if hit is None:
            return None
        if self.grid_snap:
            hit = np.asarray(
                self.cplane.snap_to_grid(hit, self.grid_snap_step))
        if ortho:
            bu, bv, bw = self.cplane.from_world(self.snap_base)
            u, v, _w = self.cplane.from_world(hit)
            # the constrained point lies on an axis THROUGH the base, so
            # every coordinate but the driven one is the base's — `bw`,
            # not the hit's, or a line started on a snapped corner off
            # the plane runs level in this view and diagonal in the next
            if self.point_frame:
                # A frame's corner on an axis through its first one is a
                # frame with no width, a line. Square for a frame is equal
                # sides, as Shift gives in any drawing program.
                hit = np.asarray(self.cplane.to_world(
                    *square_corner(bu, bv, u, v), bw))
            elif abs(u - bu) >= abs(v - bv):
                hit = np.asarray(self.cplane.to_world(u, bv, bw))
            else:
                hit = np.asarray(self.cplane.to_world(bu, v, bw))
            if steer and not self.point_frame:
                # ortho is a held direction chosen afresh each move, so it
                # takes its stops from tracked points as Tab's does
                way = hit - np.asarray(self.snap_base, float)
                if np.linalg.norm(way) > 1e-12:
                    stop = sg.stop_on(self.camera, self.width(),
                                      self.height(), px, py,
                                      self.snap_base, way, hit,
                                      cplane=self.cplane)
                    if stop is not None:
                        return self._take_guide(stop)
        return tuple(round(float(c), 9) for c in hit)

    def _note_rest(self, pos):
        """Start timing a rest, or keep timing one, or let one go.

        On a snap that can be tracked, resting tracks it; anywhere else,
        resting over an edge lends that edge's direction. A cursor that
        drifts a few pixels is still resting; one that moves on is not.
        """
        sg = self.snaps.guides
        if (not (sg.enabled and sg.rest and self.point_mode)
                or self._snaps_held_off()):
            self._forget_rest()
            return
        snap = self._active_snap
        if snap is not None and snap[1] in _TRACKABLE:
            key = ("snap", tuple(round(float(c), 9) for c in snap[0]))
        elif snap is None and sg.parallels:
            key = ("edge", round(pos.x() / 6.0), round(pos.y() / 6.0))
        else:
            self._forget_rest()
            return
        if key == self._rest_done:
            return
        if self._rest is not None and self._rest[0] == key:
            return
        self._rest = (key, (float(pos.x()), float(pos.y())), snap)
        self._rest_timer.start(int(sg.rest_ms))
        if key[0] == "snap" and not self._already_guides(snap[0]):
            at = self._readout_anchor(snap[0])
            if at is not None:
                self._rest_ring.start(at[0], at[1], sg.rest_ms / 1000.0)
        else:
            self._rest_ring.stop()

    def _forget_rest(self):
        self._rest_timer.stop()
        self._rest_ring.stop()
        self._rest = self._rest_done = None

    def _already_guides(self, point) -> bool:
        """The point is the last one picked or tracked already."""
        sg = self.snaps.guides
        if self.snap_base is not None and np.allclose(
                point, self.snap_base, atol=1e-9):
            return True
        return any(np.allclose(point, t.point, atol=1e-9) for t in sg.tracked)

    def _rested(self):
        """The rest ran out: track the snap, or borrow the edge."""
        rest, self._rest = self._rest, None
        if rest is None:
            return
        key, (px, py), snap = rest
        self._rest_done = key
        sg = self.snaps.guides
        if key[0] == "snap":
            if self._already_guides(snap[0]):
                self._rest_ring.stop()
                return
            self._track(snap[0], snap[1])
            self._rest_ring.pop()
            return
        frame = self._guide_frame()
        edge = frame.index.edge_at(frame.eye, px, py, self.width(),
                                   self.height(), EDGE_PICK_PX)
        if edge is None:
            return
        d = np.asarray(edge[1], float) - np.asarray(edge[0], float)
        if np.linalg.norm(d) < 1e-12:
            return
        sg.borrow(tuple(d / np.linalg.norm(d)), edge)
        self.guidesChanged.emit()
        self.update()

    def _track(self, point, kind):
        """Track a point, carrying on along any edge that ends there."""
        exts = None
        frame = self._guide_frame()
        self.snaps.guides.enter(frame.key)
        if kind == "end":
            exts = frame.index.edges_meeting(
                point, frame.eye, self.width(), self.height(),
                clip=frame.clip) or None
        added = self.snaps.guides.track(point, kind, ext=exts)
        self.guidesChanged.emit()
        self.update()
        return added

    def tap_guide(self, px: float, py: float) -> bool:
        """Track the spot a click here would land on, or let go of the
        tracked point already there (a tap of Ctrl). Returns whether
        anything changed."""
        sg = self.snaps.guides
        if not (self.point_mode and sg.enabled):
            return False
        frame = self._guide_frame()
        sg.enter(frame.key)
        near = sg.tracked_near(frame.eye, self.width(), self.height(),
                               px, py)
        if near is not None:
            del sg.tracked[near]
            sg.live = None
            self.guidesChanged.emit()
            self.update()
            return True
        pt = self.world_point_at(px, py)
        if pt is None:
            return False
        snap = self._active_snap
        kind = snap[1] if snap is not None and snap[1] in _TRACKABLE \
            else "point"
        self._track(pt, kind)
        self.world_point_at(px, py)     # its cross, without a mouse move
        return True

    def repick(self):
        """Work the pick out again where the cursor stands, for a key that
        changes it (Shift, Alt) while the mouse keeps still."""
        if not self.point_mode or self._last_mouse is None:
            return
        pos = self._last_mouse
        pt = self.world_point_at(pos.x(), pos.y())
        if pt is not None:
            self.mouseWorldMoved.emit(pt)
        self._show_pick(pt)
        self.update()

    def _snaps_held_off(self) -> bool:
        """Alt is held: this pick is free of snaps and guides."""
        return bool(QApplication.queryKeyboardModifiers()
                    & Qt.KeyboardModifier.AltModifier)

    def _take_guide(self, hit):
        """Land the pick where a smart guide put it, and say so to every
        pane: they draw the guide the cursor is on, wherever it is."""
        self._guide_hit = hit
        self._active_snap = (hit.point, hit.kind)
        self.snaps.guides.live = hit
        return tuple(hit.point)

    def _guide_key(self) -> str:
        """Which space this pane's pick is in, as smart guides name it."""
        if self.space == "model":
            return "model"
        entered = self._drawing_through()
        if entered is not None:
            return f"detail:{entered.id}"
        return f"paper:{self.space}"

    def _guide_frame(self) -> _GuideFrame:
        """The space this pick is in, with what smart guides need there."""
        key = self._guide_key()
        if key == "model":
            return _GuideFrame(key, self.camera, self.cplane, self.snaps,
                               self._clip_vectors(self.view_key),
                               self.grid_snap_step if self.grid_snap else 0.0)
        from .layout_view import DetailEye, PaperEye, detail_plane
        lv = self.layout_view
        entered = self._drawing_through()
        if entered is not None:
            return _GuideFrame(key, DetailEye(lv, entered),
                               detail_plane(entered), self.snaps,
                               self._clip_vectors(entered.id), 0.0)
        paper = lv._snaps()
        paper.sync()
        from ..core.cplane import CPlane
        return _GuideFrame(key, PaperEye(lv), CPlane(), paper, [],
                           self.grid_snap_step if self.grid_snap else 0.0)

    def _resolve_guides(self, px, py, frame):
        w, h = self.width(), self.height()
        return self.snaps.guides.resolve(
            frame.eye, w, h, px, py, frame.cplane, self.snap_base,
            meeting=self._edges_at_base(frame),
            edges_near=lambda r: frame.index.edges_near(
                frame.eye, px, py, w, h, r, clip=frame.clip),
            grid_step=frame.grid)

    def _edges_at_base(self, frame=None) -> tuple:
        """Directions of the edges that end at the last point, which offer
        themselves to draw parallel or square to. Worked out once per point."""
        base = self.snap_base
        if base is None or not self.snaps.guides.parallels:
            return ()
        frame = frame or self._guide_frame()
        key = (frame.key, tuple(base), frame.index.scene.revision)
        if self._meeting is None or self._meeting[0] != key:
            self._meeting = (key, tuple(frame.index.edges_meeting(
                base, frame.eye, self.width(), self.height(),
                clip=frame.clip)))
        return self._meeting[1]

    def pick_name(self) -> str:
        """What the cursor is on, said the way the label says it."""
        snap = self._active_snap
        if snap is None:
            return ""
        if self._guide_hit is not None and snap[1] == self._guide_hit.kind:
            return self._guide_hit.label
        return _SNAP_NAMES.get(snap[1], "")

    def _show_pick(self, _pt=None):
        """Put the name of what the cursor is on beside it, above the leg's
        length when there is one. Only in the pane the cursor is in."""
        label = self._pick_label
        name = (self.pick_name() if self.point_mode and self._readout_wanted
                else "")
        if not name:
            if not label.isHidden():
                label.setVisible(False)
            return
        hit = self._guide_hit
        if hit is not None and hit.measure and hit.along is not None:
            # on a tracked point's guide a typed number runs from that point,
            # so the distance from it is the one worth reading
            far = float(np.linalg.norm(np.asarray(hit.point, float)
                                       - np.asarray(hit.along[0], float)))
            name = f"{name} · {self._readout_length(far)}"
        label.setText(name)
        label.adjustSize()
        w, h = label.width(), label.height()
        leg = self._draw_readout
        if not leg.isHidden():
            x, y = leg.x(), leg.y() - h - 3
        else:
            anchor = self._readout_anchor(self._active_snap[0])
            if anchor is None:
                label.setVisible(False)
                return
            x, y = int(anchor[0]) + 18, int(anchor[1]) - 14 - h
        label.move(max(2, min(x, self.width() - w - 2)),
                   max(2, min(y, self.height() - h - 2)))
        label.setVisible(True)
        label.raise_()

    def _on_point_guide(self, px, py, radius_px: float = 12.0):
        """The point of a guide line the command offered (a tangent line,
        while moving a blend's point) that the cursor is within reach of,
        nearest first. A pull, not a lock: away from the line the cursor
        goes where it would have gone. With grid snap on it steps along the
        line from its base, as it does along a held direction."""
        self._point_guide_line = None
        if not self.point_guides:
            return None
        origin, direction = self.camera.ray_through(px, py, self.width(),
                                                    self.height())
        best = None
        for base, axis in self.point_guides:
            base = np.asarray(base, float)
            unit = normalize(np.asarray(axis, float))
            t = ray_line_parameter(origin, direction, base, unit)
            if t is None:
                continue
            p = base + t * unit
            scr = self.camera.project(p[None, :], self.width(),
                                      self.height())[0]
            gap = math.hypot(float(scr[0]) - px, float(scr[1]) - py)
            if gap <= radius_px and (best is None or gap < best[0]):
                best = (gap, base, unit, t)
        if best is None:
            return None
        _, base, unit, t = best
        self._point_guide_line = (base, unit)
        if self.grid_snap and self.grid_snap_step > 0:
            t = round(t / self.grid_snap_step) * self.grid_snap_step
        return tuple(float(c) for c in base + t * unit)

    def _reject_boxes(self, boxes: list, x0, y0, x1, y1, w, h) -> np.ndarray:
        """Mask over `boxes`: True where one projects clear of the rect.

        Every box at once, in one projection, because clicking asks this of
        every object in the scene. Projecting eight corners is a few dozen
        flops wrapped in enough numpy call overhead to dwarf them, so done
        per object the overhead *is* the cost of the click — the same reason
        `_cull` tests the whole draw list in a single array operation.
        """
        if not len(boxes):
            return np.zeros(0, bool)
        return self._reject_extents(np.array([b[0] for b in boxes], float),
                                    np.array([b[1] for b in boxes], float),
                                    x0, y0, x1, y1, w, h)

    def _reject_extents(self, mins, maxs, x0, y0, x1, y1, w, h) -> np.ndarray:
        """The same test over boxes already in (N, 3) min/max arrays."""
        n = len(mins)
        if not n:
            return np.zeros(0, bool)
        corners = np.where(_BOX_CORNERS[None, :, :],
                           maxs[:, None, :], mins[:, None, :])
        scr = self._eye().project(corners.reshape(-1, 3),
                                  w, h).reshape(n, 8, 3)
        xs, ys = scr[:, :, 0], scr[:, :, 1]
        outside = ((xs.max(axis=1) < x0) | (xs.min(axis=1) > x1)
                   | (ys.max(axis=1) < y0) | (ys.min(axis=1) > y1))
        behind = scr[:, :, 2] <= 0
        # A box crossing the camera plane projects nonsense, so the screen
        # test above cannot be trusted for it and it has to be kept. One
        # wholly behind the camera is not that case: it cannot be under the
        # cursor at all. Working inside a model, that is most of the model.
        return (outside & ~behind.any(axis=1)) | behind.all(axis=1)

    def _pick_reject(self, mesh, x0, y0, x1, y1, w, h) -> bool:
        """True if the mesh's bbox projects fully outside a screen rect."""
        b = mesh.bounds()
        if b is None:
            return True
        return bool(self._reject_boxes([b], x0, y0, x1, y1, w, h)[0])

    def _pick_candidates(self, objects: list, x0, y0, x1, y1, w, h) -> list:
        """`objects`, minus the ones whose bounds project clear of the rect.

        Callers filter for selectability first: asking an object for its mesh
        tessellates it, and one that can never be picked should not be made
        to pay for that.
        """
        boxed = [(obj, _pick_bounds(obj)) for obj in objects]
        boxed = [(obj, b) for obj, b in boxed if b is not None]
        if not boxed:
            return []
        drop = self._reject_boxes([b for _, b in boxed], x0, y0, x1, y1, w, h)
        return [obj for (obj, _), d in zip(boxed, drop) if not d]

    def _near_primitives(self, index, x0, y0, x1, y1, w, h, offset=None):
        """Which of an indexed mesh's primitives can reach a screen rect.

        Narrowing the drawing to the objects near the cursor does nothing
        when one object *is* the drawing — a scanned mesh of millions of
        triangles. Its chunks are rejected by exactly the test that rejects
        whole objects, so a chunk straddling the camera plane is kept for
        the same reason an object is.

        None means "all of them": either the mesh is small enough to have no
        index, or nothing was rejected and subsetting would be pure cost.
        """
        if index is None:
            return None
        # An index is built in the mesh's own coordinates; its boxes come
        # out to the world here, and there are hundreds of them where
        # there are millions of triangles.
        mins, maxs = index.mins, index.maxs
        if offset is not None and np.any(offset):
            mins, maxs = mins + offset, maxs + offset
        drop = self._reject_extents(mins, maxs, x0, y0, x1, y1, w, h)
        if not drop.any():
            return None
        return index.gather(~drop)

    def _near_triangles(self, mesh, x0, y0, x1, y1, w, h) -> tuple:
        """(triangles worth testing, where each sits in the mesh or None).

        The second half matters wherever the answer is an index — a winner
        found at position 3 of a narrowed set is not triangle 3 of the mesh.
        """
        sub = self._near_primitives(mesh.triangle_index(),
                                    x0, y0, x1, y1, w, h, mesh.origin)
        return (mesh.triangles if sub is None else mesh.triangles[sub]), sub

    def _near_segments(self, mesh, x0, y0, x1, y1, w, h) -> tuple:
        """(edge segments worth testing, where each sits in the mesh).

        In the world's coordinates, like everything that is about to be
        projected onto the screen. The narrowing happens in the mesh's
        own, where its index is, and only what survives is moved out:
        a handful of segments rather than a survey.
        """
        sub = self._near_primitives(mesh.segment_index(),
                                    x0, y0, x1, y1, w, h, mesh.origin)
        near = mesh.local_edges if sub is None else mesh.local_edges[sub]
        return mesh.to_world(near), sub

    def _near_segments_local(self, mesh, x0, y0, x1, y1, w, h) -> tuple:
        """The same, left in the mesh's own coordinates for a caller that
        works there (the pick moves the ray, not the mesh)."""
        sub = self._near_primitives(mesh.segment_index(),
                                    x0, y0, x1, y1, w, h, mesh.origin)
        return ((mesh.local_edges if sub is None
                 else mesh.local_edges[sub]), sub)

    def _selection_color(self, obj_id: str) -> tuple:
        """The gold to draw a selected object in: full, or dimmed while the
        selection is held because Properties is showing something else. The
        object chooser's row stays full gold, because it is what you are
        pointing at."""
        if self.selection.held and obj_id != self._choice_hover:
            return theme.HELD_SELECTION_COLOR
        return theme.SELECTION_COLOR

    def flash(self, ids):
        """Light these objects in the change colour for a moment, fading
        back to their own: what Join or Explode made, so it is seen."""
        now = time.monotonic()
        self._flashes.update({obj_id: now for obj_id in ids})
        self._flash_tick()

    def _flash_tick(self):
        now = time.monotonic()
        self._flashes = {i: t for i, t in self._flashes.items()
                         if now - t < theme.CHANGE_FLASH_SECONDS}
        self.update()
        if self._flashes:
            QTimer.singleShot(16, self._flash_tick)

    def _flash_amount(self, obj_id: str) -> float:
        """1 while the flash holds, then fading to 0 when it is over."""
        start = self._flashes.get(obj_id)
        if start is None:
            return 0.0
        elapsed = time.monotonic() - start
        if elapsed >= theme.CHANGE_FLASH_SECONDS:
            return 0.0
        fade = theme.CHANGE_FLASH_SECONDS - theme.CHANGE_FLASH_HOLD
        return min(1.0, 1.0 - (elapsed - theme.CHANGE_FLASH_HOLD) / fade)

    def _looks_selected(self, obj_id: str) -> bool:
        """Drawn in the selection colour: either it is selected, or it is
        the row the object chooser is sitting on. Pointing at a row has to
        light the object itself, because a list of names does not tell you
        which of the things on screen is which."""
        return (self.selection.is_selected(obj_id)
                or obj_id == self._choice_hover)

    def set_choice_hover(self, obj_id: str | None):
        """Light one object as if it were selected, or nothing for None.

        In every pane, not just this one. The row you are pointing at is
        very often the object hidden behind the one in front, which in this
        view is exactly the object you cannot see: the Front pane is where
        it shows up, and lighting it there is the whole point.
        """
        for view in self._sibling_views():
            if obj_id != view._choice_hover:
                view._choice_hover = obj_id
                view.update()

    def _sibling_views(self) -> list:
        """Every pane in this window, this one included, or just this one
        when there is no window to ask."""
        panes = getattr(self.window(), "all_viewports", None)
        views = panes() if panes is not None else [self]
        return views if self in views else [*views, self]

    def pick_object(self, px: float, py: float) -> str | None:
        hits = self.pick_objects(px, py)
        return hits[0] if hits else None

    def point_on(self, obj_id: str, px: float, py: float):
        """The point on an object nearest the ray through a pixel, or None.

        Where a click landed on what it picked, for a command that needs
        to know which part was meant, trim above all (#31). Of the points
        the ray passes through, the nearest to the eye is the one seen.
        Asked only when a command wants it: an exact distance on a large
        solid is not free, and a plain click should not pay for it.
        """
        obj = self.scene.get(obj_id)
        if obj is None:
            return None
        shape = obj.shape
        if hasattr(shape, "face") and callable(shape.face):
            shape = shape.face()                  # a picture's own plane
        try:
            from OCP.BRepExtrema import BRepExtrema_DistShapeShape
            from OCP.gp import gp_Pnt
            from ..core import geometry as g
            origin, direction = self._eye().ray_through(
                px, py, self.width(), self.height())
            origin = np.asarray(origin, float)
            direction = np.asarray(direction, float)
            direction /= np.linalg.norm(direction) or 1.0
            lo, hi = obj.bbox()
            reach = (float(np.linalg.norm(np.subtract(hi, lo)))
                     + float(np.linalg.norm(np.add(lo, hi) / 2 - origin)) + 1.0)
            ray = g.make_line(tuple(origin), tuple(origin + direction * reach))
            dist = BRepExtrema_DistShapeShape(shape, ray)
            if not dist.IsDone() or dist.NbSolution() == 0:
                return None
            best, best_t = None, float("inf")
            for i in range(1, dist.NbSolution() + 1):
                p = dist.PointOnShape1(i)
                t = p.Distance(gp_Pnt(*origin))
                if t < best_t:
                    best, best_t = (p.X(), p.Y(), p.Z()), t
            return best
        except Exception:                                   # noqa: BLE001
            return None                 # a mesh, a cloud: no exact point

    def pick_objects(self, px: float, py: float) -> list[str]:
        """Every object under the pixel, nearest first."""
        return [obj_id for _depth, obj_id in self.pick_hits(px, py)]

    def pick_hits(self, px: float, py: float) -> list[tuple[float, str]]:
        """Every object under the pixel as (depth, id), nearest first.

        A click takes the first of these and always has. Holding the button
        still offers the whole list instead, so the thing behind the thing
        in front is reachable without hiding half the scene first. The
        depths come out with it because two objects in the same place are
        a different matter from one behind another, and only the numbers
        tell them apart (see ids_in_the_same_place).
        """
        w, h = self.width(), self.height()
        eye = self._eye()
        origin, direction = eye.ray_through(px, py, w, h)
        found: list[tuple[float, str]] = []
        from ..core.text_object import TextShape

        r = PICK_RADIUS_PX
        selectable = [obj for obj in self._shown_here()
                      if self.scene.is_selectable(obj.id)
                      and self.selection.filter_allows(obj.kind)]
        for obj in self._pick_candidates(selectable, px - r, py - r,
                                         px + r, py + r, w, h):
            mesh = self._refine.shown(obj)
            depth = np.inf
            hit = False
            if mesh.is_cloud:
                # Nearest point within the pick radius, over an even
                # sample of the cloud: a box test would select a room-sized
                # scan from anywhere inside it, which is everywhere.
                pt_depth = self._nearest_cloud_point(mesh, eye, px, py, w, h)
                if pt_depth is not None:
                    found.append((pt_depth, obj.id))
                continue
            shaded_faces = mesh.has_faces and (
                obj.kind in ("picture", "hatch")
                or self._pick_mode() != "wireframe")
            if shaded_faces:
                tris, _ = self._near_triangles(mesh, px - r, py - r,
                                               px + r, py + r, w, h)
                # The ray moves into the mesh's coordinates rather than
                # the mesh into the world's: a ray is three numbers and a
                # survey mesh is millions, and the distance along it,
                # which is the answer, is the same either way.
                here = origin - mesh.origin
                t = ray_triangle_hits(here, direction,
                                      mesh.local[tris[:, 0]].astype(float),
                                      mesh.local[tris[:, 1]].astype(float),
                                      mesh.local[tris[:, 2]].astype(float))
                tmin = t.min() if len(t) else np.inf
                if np.isfinite(tmin):
                    depth = tmin
                    hit = True
            if not hit and isinstance(obj.shape, TextShape):
                # text is picked anywhere inside its frame, not only on
                # the letters
                box = obj.shape.frame_box()
                t = ray_triangle_hits(np.asarray(origin, float), direction,
                                      box[[0, 0]], box[[1, 2]], box[[2, 3]])
                if np.isfinite(t.min()):
                    depth = float(t.min())
                    hit = True
            # A shaded object is clicked by its faces, but a flat one seen
            # edge on has none on screen: a clipping plane from the side
            # could only be caught with a band over a corner. When every
            # face near the click is edge on, a miss tries the edges as a
            # wireframe click does. Only then: a face in plain view that
            # missed has no claim on the click, or the surface beside a
            # seam, or the box beside a floor, would take it by its edge.
            edges_on_show = not shaded_faces or (
                not hit and seen_edge_on(mesh.local, tris, direction))
            if len(mesh.local_edges) and edges_on_show:
                segs, _ = self._near_segments_local(mesh, px - r, py - r,
                                                    px + r, py + r, w, h)
                pts = mesh.to_world(segs.reshape(-1, 3))
                scr = eye.project(pts, w, h)
                a, b = scr[0::2], scr[1::2]
                d2 = _point_segment_dist2(np.array([px, py]), a[:, :2],
                                          b[:, :2])
                near = d2 < PICK_RADIUS_PX ** 2
                if near.any():
                    seg_depth = np.minimum(a[near, 2], b[near, 2]).min()
                    if seg_depth > 0:
                        # small bias so curves on surfaces stay selectable
                        seg_depth *= 0.999
                        if seg_depth < depth:
                            depth = seg_depth
                        hit = True
            if len(mesh.local_points):
                scr = eye.project(mesh.points.astype(float), w, h)
                d2 = ((scr[:, 0] - px) ** 2 + (scr[:, 1] - py) ** 2)
                near = d2 < PICK_RADIUS_PX ** 2
                if near.any():
                    pt_depth = scr[near, 2].min()
                    if pt_depth > 0:
                        # points win ties: they're drawn on top
                        pt_depth *= 0.998
                        if pt_depth < depth:
                            depth = pt_depth
                        hit = True
            if hit:
                found.append((depth, obj.id))
        # by depth alone, so objects at the same distance keep scene order
        found.sort(key=lambda d: d[0])
        return found

    # How many of a cloud's points a click or a band projects: enough that
    # a wall of points has one under the cursor, few enough to be instant.
    PICK_CLOUD_SAMPLE = 200_000

    def _cloud_pick_points(self, mesh) -> np.ndarray:
        """An even sample of a cloud, in the world's coordinates.

        Thinned first and moved out afterwards: a scan is held as offsets
        from where it stands, and building the whole of it in doubles to
        take every two-hundredth point would be the expensive half of a
        click. Only the points the view's clipping planes leave in sight.
        """
        n = len(mesh.local)
        stride = max(1, n // self.PICK_CLOUD_SAMPLE)
        pts = mesh.to_world(mesh.local[::stride]).astype(float)
        # what a clipping plane cut away is not there to be picked
        view = self.clip_view()
        clip = self._clip_vectors(view) if view is not None else []
        if clip:
            from ..core.snaps import in_sight
            pts = pts[in_sight(pts, clip)]
        return pts

    def _nearest_cloud_point(self, mesh, eye, px, py, w, h):
        """Depth of the cloud point nearest the cursor within the pick
        radius, or None when none is that close."""
        pts = self._cloud_pick_points(mesh)
        if not len(pts):
            return None
        scr = eye.project(pts, w, h)
        ahead = scr[:, 2] > 0
        d2 = (scr[:, 0] - px) ** 2 + (scr[:, 1] - py) ** 2
        # a scan point is small on screen; give it the same reach a curve has
        near = ahead & (d2 < (PICK_RADIUS_PX * 1.5) ** 2)
        if not near.any():
            return None
        return float(scr[near, 2].min())

    def _pick_subd_vertex(self, px, py, objs, eye, w, h):
        """(obj_id, cage vertex, depth, object size) for the Sub-D cage
        vertex nearest the pixel within the pick radius, where it is drawn
        (on the surface, or on the cage in box mode); None if none is."""
        best, best_d2 = None, PICK_RADIUS_PX ** 2
        for obj in objs:
            if obj.kind != "subd" or obj.id in self.cv_enabled:
                continue
            shape = obj.shape
            pts = shape.part_points(vertices=range(len(shape.vertices)))
            if not len(pts):
                continue
            scr = eye.project(pts, w, h)
            d2 = (scr[:, 0] - px) ** 2 + (scr[:, 1] - py) ** 2
            d2[scr[:, 2] <= 0] = np.inf
            i = int(np.argmin(d2))
            if d2[i] <= best_d2:
                lo, hi = shape.bbox()
                size = float(np.linalg.norm(np.subtract(hi, lo)))
                best, best_d2 = (obj.id, i, float(scr[i, 2]), size), d2[i]
        return best

    def pick_subobject(self, px: float, py: float):
        """(obj_id, "edge"|"face"|"vertex", index) under the pixel, or
        None. A vertex is a Sub-D cage's."""
        w, h = self.width(), self.height()
        eye = self._eye()
        origin, direction = eye.ray_through(px, py, w, h)
        # edges first (they are the smaller target)
        r = PICK_RADIUS_PX
        selectable = [obj for obj in self._shown_here()
                      if self.scene.is_selectable(obj.id)]
        near_cursor = self._pick_candidates(selectable, px - r, py - r,
                                            px + r, py + r, w, h)
        # Every segment under the cursor, gathered before anything is chosen:
        # which edge wins depends on how close the closest one came, and that
        # is not known until all the objects have been looked at.
        found = []
        for obj in near_cursor:
            mesh = self._refine.shown(obj)
            if not len(mesh.local_edges):
                continue
            segs, sub = self._near_segments(mesh, px - r, py - r,
                                            px + r, py + r, w, h)
            if not len(segs):
                continue
            scr = eye.project(segs.reshape(-1, 3), w, h)
            a, b = scr[0::2], scr[1::2]
            d2 = _point_segment_dist2(np.array([px, py]), a[:, :2],
                                      b[:, :2])
            near = (a[:, 2] > 0) & (b[:, 2] > 0) & (d2 <= PICK_RADIUS_PX ** 2)
            if not near.any():
                continue
            # Sorted by how close to the cursor, so the band below is a slice.
            order = np.flatnonzero(near)
            order = order[np.argsort(d2[order], kind="stable")]
            found.append((obj, mesh, sub, order, d2[order],
                          np.minimum(a[:, 2], b[:, 2])))

        best_edge, best_edge_depth = None, np.inf
        if found:
            closest = math.sqrt(min(float(f[4][0]) for f in found))
            band = (closest + PICK_DEPTH_BAND_PX) ** 2
            for obj, mesh, sub, order, sorted_d2, depth in found:
                k = int(np.searchsorted(sorted_d2, band, side="right"))
                if not k:
                    continue
                within = order[:k]
                seg = int(within[np.argmin(depth[within])])
                if float(depth[seg]) >= best_edge_depth:
                    continue
                i = int(sub[seg]) if sub is not None else seg
                if len(mesh.edge_of_segment) > i:
                    best_edge_depth = float(depth[seg])
                    best_edge = (obj.id, "edge",
                                 int(mesh.edge_of_segment[i]))
        # Faces by nearest ray-triangle hit. A wireframe view draws none, so
        # there is nothing there to take the click, and nothing for an edge
        # to be hidden behind either.
        best_face = None
        best_t = np.inf
        if self._pick_mode() != "wireframe":
            for obj in near_cursor:         # same rect, already narrowed
                mesh = self._refine.shown(obj)
                if not mesh.has_faces or not len(mesh.face_of_triangle):
                    continue
                tris, sub = self._near_triangles(mesh, px - r, py - r,
                                                 px + r, py + r, w, h)
                if not len(tris):
                    continue
                t = ray_triangle_hits(
                    origin, direction,
                    mesh.vertices[tris[:, 0]].astype(float),
                    mesh.vertices[tris[:, 1]].astype(float),
                    mesh.vertices[tris[:, 2]].astype(float))
                i = int(np.argmin(t))
                if np.isfinite(t[i]) and t[i] < best_t:
                    best_t = t[i]
                    if sub is not None:
                        i = int(sub[i])      # back to the mesh's own numbering
                    best_face = (obj.id, "face",
                                 int(mesh.face_of_triangle[i]))
        vertex = self._pick_subd_vertex(px, py, near_cursor, eye, w, h)
        if vertex is not None:
            oid, index, depth, size = vertex
            if best_face is None:
                return (oid, "vertex", index)
            hit = origin + direction * best_t
            face_depth = float(eye.project(np.asarray([hit], float),
                                           w, h)[0, 2])
            # A cage vertex in smooth display is on the surface, so it is
            # as deep as the face under the cursor give or take how much
            # the surface curves in a few pixels; one round the back is a
            # whole object deeper.
            if depth <= face_depth + 0.05 * size:
                return (oid, "vertex", index)
        if best_edge is None:
            return best_face
        if best_face is None:
            return best_edge
        # Both are under the cursor, so the nearer one wins. The two are
        # measured differently — the edge by how far in front of the camera
        # it projects, the face by how far along the ray it was struck — so
        # put the hit point through the same projection before comparing.
        hit = origin + direction * best_t
        face_depth = float(eye.project(np.asarray([hit], float), w, h)[0, 2])
        if best_edge_depth * EDGE_PICK_BIAS <= face_depth:
            return best_edge
        return best_face

    # ---------------------------------------------------------------- events

    def begin_inline_text(self, obj_id, text, anchor, changed, finished):
        """Edit lettering in a multiline overlay beside its visible anchor."""
        from .text_editor import InlineTextEditor

        self.end_inline_text()
        editor = InlineTextEditor(self)
        editor.setObjectName("model_text_content")
        editor.setPlaceholderText("Type text…  Esc to finish")
        editor.setPlainText(text)
        editor.setStyleSheet(
            "QPlainTextEdit { background: rgba(27,28,32,238); color: #f2f2f2;"
            " border: 1px solid #d0a85c; border-radius: 4px; padding: 7px; }"
        )
        editor.textChanged.connect(lambda: changed(editor.toPlainText()))
        editor.finished.connect(finished)
        self._inline_text_editor = editor
        self._inline_text_id = obj_id

        if self.space == "model":
            screen = self.camera.project(
                np.asarray([anchor], float), self.width(), self.height())[0]
        else:
            screen = self.layout_view.paper_to_screen(anchor[0], anchor[1])
        width, height = 320, 120
        x = max(8, min(int(screen[0]) + 12, self.width() - width - 8))
        y = max(8, min(int(screen[1]) - height - 12,
                       self.height() - height - 8))
        editor.setGeometry(x, y, width, height)
        editor.show()
        editor.raise_()
        editor.setFocus()
        return editor

    def set_inline_text(self, obj_id, text):
        editor = self._inline_text_editor
        if (editor is None or self._inline_text_id != obj_id
                or editor.toPlainText() == text):
            return
        editor.blockSignals(True)
        editor.setPlainText(text)
        editor.blockSignals(False)

    def set_inline_text_typography(self, obj_id, values):
        """Keep the direct editor visually matched to the selected text."""
        editor = self._inline_text_editor
        if editor is None or self._inline_text_id != obj_id:
            return
        from PySide6.QtGui import QFontDatabase
        font = QFontDatabase.font(values["font_family"],
                                  values["font_style"], 12)
        alignment = {
            "left": Qt.AlignmentFlag.AlignLeft,
            "center": Qt.AlignmentFlag.AlignHCenter,
            "right": Qt.AlignmentFlag.AlignRight,
        }[values["alignment"]]
        # Changing the document font or block format can emit textChanged.
        # That signal means the user edited content, so keep presentation-only
        # synchronization out of the content callback.
        editor.blockSignals(True)
        try:
            editor.setFont(font)
            editor.setAlignment(alignment)
        finally:
            editor.blockSignals(False)

    def end_inline_text(self):
        editor = self._inline_text_editor
        self._inline_text_editor = None
        self._inline_text_id = None
        if editor is not None:
            editor.hide()
            editor.deleteLater()

    def mouseDoubleClickEvent(self, ev):
        if (self.space != "model" and not self.point_mode
                and ev.button() == Qt.MouseButton.LeftButton):
            pos = ev.position()
            note = self.layout_view.double_click(pos.x(), pos.y())
            if note is not None:
                self.paperTextEditRequested.emit(note.id)
            self.update()
            return
        if (self.space == "model" and not self.point_mode
                and ev.button() == Qt.MouseButton.LeftButton):
            obj_id = self.pick_object(ev.position().x(), ev.position().y())
            obj = self.scene.get(obj_id) if obj_id else None
            if obj is not None:
                from ..core.text import TextShape
                if isinstance(obj.shape, TextShape):
                    self.textEditRequested.emit(obj.id)
                    ev.accept()
                    return
        super().mouseDoubleClickEvent(ev)

    def mousePressEvent(self, ev):
        if (ev.button() == Qt.MouseButton.LeftButton
                and self._inline_text_editor is not None):
            # A click back in the drawing commits direct text editing before
            # the same click selects or starts interacting with the model.
            self._inline_text_editor.finished.emit()
        # Whatever this click turns out to mean, it means it in the view you
        # asked for: two quick swipes are two quarter turns, not one and a
        # bit of whatever the animation had reached.
        self.land_flight()
        self._last_mouse = ev.position()
        if ev.button() == Qt.MouseButton.RightButton:
            self._rmb_press = ev.position()
        if ev.button() == Qt.MouseButton.MiddleButton:
            self._mmb_press = ev.position()
        if (ev.button() == self._nav_button() and self.space == "model"
                and ev.modifiers() & Qt.KeyboardModifier.AltModifier):
            # Alt and a swipe: the view waits where it is until you let go,
            # then turns to face the axis you swiped towards.
            self._swipe_press = ev.position()
        if ev.button() == Qt.MouseButton.LeftButton:
            pos = ev.position()
            # resolve a gumball armed for numeric entry before anything else
            if self.gumball.drag is not None and \
                    self.gumball.drag.get("armed"):
                if not self.gumball.commit_typed():
                    self.gumball.cancel_drag()
                self.update()
            if self.point_mode:
                # On a sheet, a command that can draw in the model needs a way
                # into a detail while it is running: without one its clicks
                # land on the paper, which is how a rectangle meant for the
                # model ends up drawn on the sheet.
                if self.space != "model" and self.point_space != "paper":
                    detail = self.layout_view.step_into_detail(pos.x(),
                                                               pos.y())
                    if detail is not None:
                        self.detailEntered.emit(detail)
                        self.update()
                        return
                # Ctrl stands an axis up from the CPlane rather than taking
                # the point: this click says where, the height comes after.
                if (ev.modifiers() & Qt.KeyboardModifier.ControlModifier
                        and self.space == "model"
                        and self._locked_axis() is None
                        and self.lock_elevation(pos.x(), pos.y())):
                    return
                pt = self.world_point_at(pos.x(), pos.y())
                if pt is not None:
                    self.pointPicked.emit(pt)
                return
            if self.space != "model":
                # Before anything the sheet does with a click: a handle
                # reaches past the frame it belongs to, and taking hold of one
                # there is not a click outside the detail.
                if self._take_gumball(pos, ev):
                    return
                if self.layout_view.click_outside_exits(pos.x(), pos.y()):
                    self.update()
                    return
                # Anything still inside an entered detail is a click on the
                # model seen through it, so it is taken the way a click in the
                # model window is: held until release, which is what tells a
                # pick from the start of a band.
                if self.layout_view._entered() is not None:
                    self._begin_hold(pos, ev.modifiers())
                    return
                add = bool(ev.modifiers() & (
                    Qt.KeyboardModifier.ShiftModifier
                    | Qt.KeyboardModifier.ControlModifier))
                if self.layout_view.press(pos.x(), pos.y(), add=add):
                    self.layoutSelectionChanged.emit()
                    self.update()
                return
            # A control point is asked for before a gumball handle. Both can
            # be under the cursor at once — the handles reach a long way out
            # from an object's centre and land on its own points on the way —
            # and of the two the point is the far more particular thing to be
            # pointing at: a handle is 78 pixels of arrow to aim anywhere
            # along, a point is the 8 pixels it is drawn in.
            cv = self._cv_hit(pos.x(), pos.y())
            if cv is None:
                if self._take_gumball(pos, ev):
                    return
            else:
                obj_id, index, world = cv
                held = self._pick_control_point(obj_id, index, ev.modifiers())
                self.update()
                if not held:               # shift-clicked it off again
                    return
                fwd = (self.camera.target - self.camera.position)
                fwd = fwd / max(np.linalg.norm(fwd), 1e-12)
                self._cv_drag = (obj_id, index, np.asarray(world), fwd)
                self.cvEditBegan.emit()
                return
            self._begin_hold(pos, ev.modifiers())
            if ev.modifiers() & Qt.KeyboardModifier.AltModifier:
                # Alt is the same question asked out loud: show me what is
                # under here, now, without the holding still.
                self._hold_timer.stop()
                self._offer_the_stack()

    def mouseMoveEvent(self, ev):
        pos = ev.position()
        if self._last_mouse is None:
            self._last_mouse = pos
        dx = pos.x() - self._last_mouse.x()
        dy = pos.y() - self._last_mouse.y()
        if self.space != "model":
            if self._move_gumball(pos, ev):  # dragging or lighting a handle
                self._last_mouse = pos
                return
            if ev.buttons() & Qt.MouseButton.LeftButton \
                    and self._press_pos is not None:
                self._track_band(pos)        # sweeping the model in a detail
                self._last_mouse = pos
                return
            if ev.buttons() & Qt.MouseButton.LeftButton \
                    and self.layout_view.drag_selected(pos.x(), pos.y()):
                self._last_mouse = pos
                self.update()
                return
            if ev.buttons() & self._nav_button():
                orbit = not (ev.modifiers()
                             & Qt.KeyboardModifier.ShiftModifier)
                self.layout_view.drag(dx, dy, orbit)
                self.update()
            elif self.point_mode:
                pt = self.world_point_at(pos.x(), pos.y())
                if pt is not None:
                    self.mouseWorldMoved.emit(pt)
                self._show_pick(pt)
                self._note_rest(pos)
            self._last_mouse = pos
            return
        if ev.buttons() & self._nav_button():
            if self._swipe_press is not None:
                # Mid-swipe: the view holds still until the button comes up,
                # rather than orbiting away and then jumping to an axis.
                self._last_mouse = pos
                return
            shift = bool(ev.modifiers() & Qt.KeyboardModifier.ShiftModifier)
            ctrl = bool(ev.modifiers()
                        & Qt.KeyboardModifier.ControlModifier)
            action = drag_action(self.camera.projection, shift, ctrl)
            if action == "pan":
                self.camera.pan(dx, dy, self.height())
            elif action == "zoom":
                # The same speed the wheel zooms at, so the two agree.
                self.camera.zoom_drag(dy * self._mouse_speed("zoom_speed"))
            else:
                speed = self._mouse_speed("orbit_speed")
                self.camera.orbit(dx * speed, dy * speed)
            self.update()
        elif self._move_gumball(pos, ev):
            pass
        elif self._cv_drag is not None:
            obj_id, index, plane_pt, normal = self._cv_drag
            origin, direction = self.camera.ray_through(
                pos.x(), pos.y(), self.width(), self.height())
            hit = ray_plane(origin, direction, plane_pt, normal)
            if hit is not None:
                from ..core import geometry as _g
                obj = self.scene.get(obj_id)
                if obj is not None:
                    try:
                        if obj.kind == "surface":
                            new_shape = _g.move_surface_control_point(
                                obj.shape, index, tuple(hit))
                        else:
                            new_shape = _g.move_control_point(
                                obj.shape, index, tuple(hit))
                        self.scene.replace_shape(obj_id, new_shape)
                        self._cv_drag = (obj_id, index, plane_pt, normal)
                    except _g.GeometryError:
                        pass
        elif (self._press_pos is not None
                and ev.buttons() & Qt.MouseButton.LeftButton):
            self._track_band(pos)
        elif self.point_mode:
            pt = self.world_point_at(pos.x(), pos.y())
            if pt is not None:
                self.mouseWorldMoved.emit(pt)
                self._show_lock_readout(pt)
            self._show_pick(pt)
            self._note_rest(pos)
        self._last_mouse = pos

    def _show_lock_readout(self, pt):
        """How far up the held axis the cursor has got, when nothing else says.

        A command drawing a rubber band is already measuring the leg that
        matters, and the elevator must not talk over it. But the first point
        of a command has no leg to measure, and that is exactly where the
        elevator is used.
        """
        if len(self._preview_data):
            return
        held = self._locked_axis()
        if held is None:
            if self._draw_span is None:
                return
            self._draw_span = None
        else:
            self._draw_span = (np.asarray(held[0], float),
                               np.asarray(pt, float))
        self._update_draw_readout()

    def _take_gumball(self, pos, ev) -> bool:
        """Whether this press took hold of a gumball handle.

        The same on a sheet as in the model window: inside a detail the
        handles are drawn on the same objects, through the same eye, so a
        press on one means what it means anywhere else.
        """
        gb = self._live_gumball()
        handle = gb.hit_test(pos.x(), pos.y())
        if handle is None:
            return False
        if not gb.begin_drag(handle, pos.x(), pos.y(), ev.modifiers()):
            return False
        self._gumball_press = pos
        self.update()
        return True

    def _move_gumball(self, pos, ev) -> bool:
        """Whether the mouse move was the gumball's: a drag, or a hover."""
        gb = self._live_gumball()
        if gb.drag is not None \
                and ev.buttons() & Qt.MouseButton.LeftButton:
            label = gb.drag_to(pos.x(), pos.y(), ev.modifiers())
            if label:
                from PySide6.QtWidgets import QMainWindow
                win = self.window()
                if isinstance(win, QMainWindow):
                    win.statusBar().showMessage(label)
            self.update()
            return True
        if not ev.buttons() and not self.point_mode:
            if gb.update_hover(pos.x(), pos.y()):
                self.update()
            # Only a cursor actually on a handle is the gumball's: a sheet has
            # its own things to light up under one that is not.
            return gb.hover is not None
        return False

    def _track_band(self, pos):
        """Grow the selection band, once the press has moved far enough to be
        a sweep rather than a click."""
        if (abs(pos.x() - self._press_pos.x()) > 4
                or abs(pos.y() - self._press_pos.y()) > 4):
            self._hold_timer.stop()       # moving is not holding still
            self._box_active = True
            self._box_end = pos
            self.update()

    # ------------------------------------------- choosing between overlaps

    def _begin_hold(self, pos, mods):
        """Remember a left press, and start counting how long it sits there.

        Held still long enough and the objects under it are offered as a
        list instead of picked. Everything about letting go early is what
        it always was: a pick, or the start of a selection band.
        """
        self._press_pos = pos
        self._box_active = False
        self._hold_mods = mods
        if not self.point_mode:
            self._hold_timer.start()

    def _offer_the_stack(self, ids=None, pos=None, mods=None):
        """Open the object chooser, if there is anything to choose between.

        One object under the cursor is not a choice, so nothing happens and
        the release picks it the way it always did. That is what keeps a
        slow, deliberate click on a single object identical to a quick one.

        The hold and Alt ask it about everything under the cursor. A plain
        click asks it about what is in the same place, and hands that list
        in rather than letting this one read the ray again.
        """
        if pos is None:
            pos, mods = self._press_pos, self._hold_mods
        if pos is None or self._box_active or self.point_mode:
            return
        if ids is None:
            ids = self.pick_objects(pos.x(), pos.y())
        if len(ids) < 2:
            return
        from .object_chooser import ObjectChooser, chooser_rows
        rows = chooser_rows(self.scene, ids)
        if len(rows) < 2:
            return
        self._press_pos = None        # the release must not pick as well
        menu = ObjectChooser(rows, self)
        self._chooser = menu
        menu.rowHovered.connect(self.set_choice_hover)
        # a row chosen from the list is not a place on the object
        menu.objectChosen.connect(
            lambda obj_id: (setattr(self, "last_click_px", None),
                            self.objectClicked.emit(obj_id, mods)))
        menu.aboutToHide.connect(self._chooser_closed)
        # Down and to the right of the cursor, so that letting the button up
        # without moving lands in the gap rather than on the first row.
        menu.popup(self.mapToGlobal(pos.toPoint()) + QPoint(13, 11))

    def _choices_in_the_same_place(self, hits) -> list[str]:
        """The ids a plain click has to ask about, or an empty list.

        Objects in the same place that all come to the same selection are
        not a choice: a group answers for its members, so both rows would
        do the same thing and the click may as well do it.
        """
        together = ids_in_the_same_place(hits)
        if len(together) < 2:
            return []
        answers = {tuple(sorted(self.scene.expand_group_ids([i])))
                   for i in together}
        return together if len(answers) > 1 else []

    def _chooser_closed(self):
        self._chooser = None
        self.set_choice_hover(None)

    def _fire_chord(self, ev) -> bool:
        """Run the command bound to this button-and-modifiers, if any.

        Asked on release rather than on press, because these are the same
        buttons that orbit and pan: acting the moment the button went down
        would mean holding the modifiers cost you the drag. Nothing is
        bound out of the box, so this changes nothing until someone asks
        for it.
        """
        chords = (self.config.get("mouse", "chords", default={}) or {}
                  if self.config else {})
        if not chords:
            return False
        button = {Qt.MouseButton.MiddleButton: "middle",
                  Qt.MouseButton.RightButton: "right"}.get(ev.button())
        if button is None:
            return False
        mods = ev.modifiers()
        command = _cfg.chord_command(chords, _cfg.chord_key(
            button,
            ctrl=bool(mods & Qt.KeyboardModifier.ControlModifier),
            shift=bool(mods & Qt.KeyboardModifier.ShiftModifier),
            alt=bool(mods & Qt.KeyboardModifier.AltModifier)))
        if not command:
            return False
        self.chordActivated.emit(command)
        return True

    def mouseReleaseEvent(self, ev):
        self._hold_timer.stop()
        if self._finish_swipe(ev):
            return
        if ev.button() == Qt.MouseButton.RightButton:
            press = getattr(self, "_rmb_press", None)
            self._rmb_press = None
            pos = ev.position()
            if press is not None and \
                    (pos - press).manhattanLength() <= 4:
                # a click, not an orbit/pan drag
                if self._fire_chord(ev):
                    return
                self.enterShortcut.emit()      # Rhino-style Enter
                return
        if ev.button() == Qt.MouseButton.MiddleButton:
            press = getattr(self, "_mmb_press", None)
            self._mmb_press = None
            if press is not None and \
                    (ev.position() - press).manhattanLength() <= 4:
                # a click, not an orbit drag
                if self._fire_chord(ev):
                    return
                self.popupRequested.emit()     # recent commands
                return
        if ev.button() != Qt.MouseButton.LeftButton:
            if (ev.button() == self._nav_button()
                    and self.display_mode == "technical"):
                self.update()      # navigation ended: recompute HLR view
            return
        if self.space != "model":
            if self._live_gumball().drag is not None:
                self._release_gumball(ev)   # let go of a handle on the sheet
                return
            if self._press_pos is not None or self._box_active:
                self._finish_pick(ev)      # the press was inside a detail
                self.update()
                return
            self.layout_view.release_drag()
            self.layoutSelectionChanged.emit()
            self.update()
            return
        if self.gumball.drag is not None:
            self._release_gumball(ev)
            return
        if self._cv_drag is not None:
            self._cv_drag = None
            return
        self._finish_pick(ev)

    def _finish_swipe(self, ev) -> bool:
        """Let go of an Alt swipe: turn to face the axis, or leave it be.

        In a pane that is already parallel this is the named view entire, the
        same one the View menu sets, construction plane and label with it. In
        a perspective pane only the camera turns: you get Top with perspective
        still on, and an ordinary drag orbits straight back out of it, which
        is the whole reason to swipe rather than pick a view.

        A drag too short to count is handed back to whatever the button
        already meant, so an Alt middle click still opens the popup.
        """
        press = self._swipe_press
        if press is None or ev.button() != self._nav_button():
            # Some other button let go mid-swipe. The swipe is still on.
            return False
        self._swipe_press = None
        pos = ev.position()
        name = axis_view_after_swipe(self.camera.azimuth,
                                     self.camera.elevation,
                                     pos.x() - press.x(), pos.y() - press.y())
        if name is None:
            return False
        self._rmb_press = self._mmb_press = None
        # Parallel already, so arriving means becoming that named view.
        # Perspective stays perspective: only the angles are going anywhere.
        self.fly_to(STANDARD_VIEWS[name],
                    name if self.camera.projection == "parallel" else None)
        return True

    # -- turning to a view over time ------------------------------------------

    @property
    def flying(self) -> bool:
        """Mid-turn. Whatever reads the camera next may want to land it."""
        return self._flight is not None

    @property
    def flight_started_at(self) -> float | None:
        return self._flight[3] if self._flight else None

    def _flight_secs(self) -> float:
        ms = (float(self.config.get("display", "view_transition_ms",
                                    default=VIEW_FLIGHT_MS))
              if self.config else VIEW_FLIGHT_MS)
        return max(0.0, ms) / 1000.0

    def fly_to(self, pose, name: str | None = None):
        """Turn to a pose over the transition time, easing into it.

        Front and Back look the same on a symmetric model, so a cut says
        nothing about which way you went. The motion is what tells you.

        `name` also makes the pane that named view on arrival, plane, label
        and projection, which is what a view by name means. Without it only
        the camera moves. Either way `set_view` stays instant, because the
        RPC bridge and the scripts read the camera the moment they set it.
        """
        if self._flight_secs() <= 0.0:
            self._land_at(pose, name)
            return
        if name is not None:
            # Take the projection now rather than on arrival. The ease is
            # quickest at the start and still at the end, so a perspective
            # pane asked for Top stops foreshortening while everything is
            # already moving, instead of popping once it has settled.
            self.camera.projection = projection_for(name)
        self._flight = ((self.camera.azimuth, self.camera.elevation),
                        (float(pose[0]), float(pose[1])), name,
                        time.monotonic(), self._flight_secs())
        self._flight_tick.start(16)
        self.update()

    def advance_flight(self, now: float | None = None):
        """One frame of the turn. `now` is for tests; the timer has a clock."""
        if self._flight is None:
            return
        start, end, name, t0, secs = self._flight
        elapsed = (time.monotonic() if now is None else now) - t0
        t = elapsed / secs if secs > 0 else 1.0
        if t >= 1.0:
            self._land_at(end, name)
            return
        # By the clock rather than by the frame: a heavy scene drops frames
        # and still finishes in the same fifth of a second, where counting
        # frames would turn it into a slideshow.
        self.camera.azimuth, self.camera.elevation = pose_between(
            start, end, eased(t))
        self.update()

    def go_to_view(self, name: str) -> str | None:
        """A named view, turned to. `set_view` is the same view, arrived at.

        On a sheet the camera turned is a detail's, as with zooming, and what
        happened comes back to be said: the model camera is out of sight
        there, so turning it looked like nothing at all (#131).
        """
        lv = self._zooms_the_sheet()
        if lv is not None:
            return lv.go_to_view(name)
        self.fly_to(self.standard_pose(name), name)
        return None

    def land_flight(self):
        """Get there now, so the next thing you do happens in that view."""
        if self._flight is not None:
            _, end, name, _, _ = self._flight
            self._land_at(end, name)

    def _land_at(self, pose, name: str | None):
        self._flight = None
        self._flight_tick.stop()
        if name is not None:
            self.set_view(name)
        else:
            self.camera.azimuth, self.camera.elevation = pose
            self.update()

    def _release_gumball(self, ev):
        """Letting go of a handle: end the drag, or keep it live to type in.

        A click that never moved is someone asking to type an exact value, so
        the handle stays armed and Enter commits it.
        """
        press = getattr(self, "_gumball_press", None)
        moved = (press is not None
                 and (ev.position() - press).manhattanLength() > 4)
        gb = self._live_gumball()
        d = gb.drag
        if d["typed"] or (not moved and gb.accepts_typing()):
            gb.arm()
        else:
            gb.end_drag()
        self.update()

    def _finish_pick(self, ev):
        """What a left release does to the selection, band or single click.

        The same on a sheet as in the model window, because inside a detail it
        is the same objects being picked through the same kind of projection.
        """
        if self._box_active and self._press_pos is not None:
            x0, y0 = self._press_pos.x(), self._press_pos.y()
            x1, y1 = self._box_end.x(), self._box_end.y()
            crossing = x1 < x0            # drag right-to-left = crossing
            # The keys a band was started with say what it is for: letting
            # go of Ctrl+Shift a moment before the button is not changing
            # your mind, and read off the release it turned a sweep for
            # faces into one for the whole solid (#43). Keys first pressed
            # partway through the sweep still count.
            mods = self._hold_mods or ev.modifiers()
            ids = self._band_pick(x0, y0, x1, y1, crossing, mods)
            self._box_active = False
            self._press_pos = None
            self._box_end = None
            if ids is not None:
                self.boxSelected.emit(ids, mods)
            self.update()
            return
        if self._press_pos is not None:
            pos = ev.position()
            self._press_pos = None
            if self.point_mode:
                return
            mods = ev.modifiers()
            if (mods & Qt.KeyboardModifier.ControlModifier
                    and mods & Qt.KeyboardModifier.ShiftModifier):
                hit = self.pick_subobject(pos.x(), pos.y())
                if hit is not None:
                    self.selection.toggle_subobject(*hit)
                    self.update()
                return
            hits = self.pick_hits(pos.x(), pos.y())
            together = self._choices_in_the_same_place(hits)
            if together:
                # Nothing a camera angle can separate, so the click cannot
                # mean one of them rather than the other: ask, the way Alt
                # and the hold do, without having to know about either.
                self._offer_the_stack(together, pos, mods)
                return
            if hits:
                self.last_click_px = (pos.x(), pos.y())
                self.objectClicked.emit(hits[0][1], ev.modifiers())
            else:
                self.emptyClicked.emit(ev.modifiers())

    def _box_pick(self, x0, y0, x1, y1, crossing: bool) -> list[str]:
        rect = (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))
        w, h = self.width(), self.height()
        eye = self._eye()
        picked = []
        selectable = [obj for obj in self._shown_here()
                      if self.scene.is_selectable(obj.id)
                      and self.selection.filter_allows(obj.kind)]
        for obj in self._pick_candidates(selectable, *rect, w, h):
            mesh = obj.mesh
            if len(mesh.local_edges):
                segs = mesh.edge_segments
                if crossing:
                    # a crossing box asks whether *any* point falls inside,
                    # so the ones nowhere near it change no answer. A window
                    # box asks whether *every* point does, and a narrowed set
                    # would answer yes for a mesh hanging out of the box.
                    segs, _ = self._near_segments(mesh, *rect, w, h)
                    if not len(segs):
                        continue
                pts = segs.reshape(-1, 3)
            elif len(mesh.points):
                # A point has no edge to cross and no triangle to fall
                # inside. All of it is where it is, which answers both
                # kinds of box at once.
                pts = mesh.points
            elif mesh.is_cloud:
                pts = self._cloud_pick_points(mesh)
            elif len(mesh.vertices):
                pts = mesh.vertices
            else:
                continue
            scr = eye.project(pts.astype(float), w, h)
            valid = scr[:, 2] > 0
            if not valid.any():
                continue
            inside = ((scr[:, 0] >= rect[0]) & (scr[:, 0] <= rect[2])
                      & (scr[:, 1] >= rect[1]) & (scr[:, 1] <= rect[3])
                      & valid)
            if crossing:
                if inside.any():
                    picked.append(obj.id)
            else:
                if valid.all() and inside.all():
                    picked.append(obj.id)
        return picked

    def _band_pick(self, x0, y0, x1, y1, crossing, modifiers):
        """What a rubber band caught: object ids, or None if it took points.

        Control points win over objects, for the same reason a click on one
        beats the gumball handle lying over it: the points are on because the
        points are what you are working on, and the curve underneath them is
        one drag of the band away in any case. So the band asks for points
        first, and only when it caught none does it go on to ask what objects
        are inside it.
        """
        hits = self._box_pick_cvs(x0, y0, x1, y1)
        if hits:
            self._pick_boxed_cvs(hits, modifiers)
            return None
        if (modifiers & Qt.KeyboardModifier.ControlModifier
                and modifiers & Qt.KeyboardModifier.ShiftModifier):
            # the chord that clicks one face, edge or segment sweeps them
            # up by the band-full, adding to what is held (issue #30). It
            # is asking for parts, so it never falls through to objects.
            caught = self._box_pick_subobjects(x0, y0, x1, y1, crossing)
            if caught:
                self.selection.set_subobjects(
                    list(self.selection.subobjects) + caught)
            return None
        return self._box_pick(x0, y0, x1, y1, crossing)

    def _box_pick_cvs(self, x0, y0, x1, y1) -> list[tuple[str, int]]:
        """Control points inside the band, for objects showing their points.

        A point has no extent, so window and crossing come to the same thing
        here: either the band is round it or it is not.
        """
        if self.space != "model" or not self.cv_enabled:
            return []
        lo_x, hi_x = min(x0, x1), max(x0, x1)
        lo_y, hi_y = min(y0, y1), max(y0, y1)
        w, h = self.width(), self.height()
        out = []
        for obj_id in list(self.cv_enabled):
            obj = self.scene.get(obj_id)
            if obj is None:
                self.cv_enabled.discard(obj_id)
                continue
            pts = self._cv_points(obj)
            if pts is None or not len(pts):
                continue
            scr = self.camera.project(pts, w, h)
            inside = ((scr[:, 0] >= lo_x) & (scr[:, 0] <= hi_x)
                      & (scr[:, 1] >= lo_y) & (scr[:, 1] <= hi_y)
                      & (scr[:, 2] > 0))
            out.extend((obj_id, int(i)) for i in np.flatnonzero(inside))
        return out

    def _pick_boxed_cvs(self, hits, modifiers):
        """Take hold of the control points a band caught.

        The same rules as clicking one: a plain band replaces what is held,
        Shift adds to it, Ctrl takes those points back out.
        """
        sel = self.selection
        caught = [(obj_id, "cv", i) for obj_id, i in hits]
        if modifiers & Qt.KeyboardModifier.ControlModifier:
            drop = set(caught)
            sel.set_subobjects([e for e in sel.subobjects if e not in drop])
            return
        held = list(sel.subobjects) \
            if modifiers & Qt.KeyboardModifier.ShiftModifier else []
        if not held:
            # letting go of the objects too: a gumball holding a point and
            # the curve it belongs to would move both at once
            sel.set([])
        sel.set_subobjects(held + caught)

    def _box_pick_subobjects(self, x0, y0, x1, y1, crossing: bool) -> list:
        """The faces, edges and curve segments a band caught (issue #30).

        Each part is judged on its own drawing: an edge on the segments it
        was flattened to, a face on its triangles. A window holds a part
        only when every one of those lies inside. A crossing band holds
        it if any of them so much as touches, and touching is measured,
        not guessed from the ends: a long edge passes through a small
        band with neither end inside, and a band dropped in the middle
        of a big face has no corner of any triangle inside it. Two convex
        shapes overlap when a corner of one lies in the other or their
        sides cross, so that is what is asked.

        Whatever the click could take, the band can; a wireframe view
        offers no faces to either.
        """
        rect = (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))
        w, h = self.width(), self.height()
        eye = self._eye()
        faces_shown = self._pick_mode() != "wireframe"
        selectable = [obj for obj in self._shown_here()
                      if self.scene.is_selectable(obj.id)
                      and self.selection.filter_allows(obj.kind)]
        caught = []
        for obj in self._pick_candidates(selectable, *rect, w, h):
            mesh = obj.mesh
            if len(mesh.edge_of_segment) and len(mesh.local_edges):
                # only the segments whose chunk can reach the rect are
                # projected; a chunk thrown out is outside it, which is an
                # answer in itself for a window
                segs, sub = self._near_segments(mesh, *rect, w, h)
                owner = (mesh.edge_of_segment if sub is None
                         else mesh.edge_of_segment[sub])
                scr = eye.project(segs.reshape(-1, 3).astype(float),
                                  w, h).reshape(-1, 2, 3)
                ok = (scr[:, :, 2] > 0).all(axis=1)
                ends_in = _inside_rect(scr[:, :, :2], rect)
                if crossing:
                    which = _touching(owner, ok & ends_in.any(axis=1),
                                      lambda rest: _segments_touch_rect(
                                          scr[rest, 0, :2], scr[rest, 1, :2],
                                          rect))
                else:
                    which = _wholly(mesh.edge_of_segment, owner,
                                    ok & ends_in.all(axis=1))
                caught.extend((obj.id, "edge", int(i)) for i in which)
            if (faces_shown and len(mesh.face_of_triangle)
                    and len(mesh.triangles)):
                tris, sub = self._near_triangles(mesh, *rect, w, h)
                owner = (mesh.face_of_triangle if sub is None
                         else mesh.face_of_triangle[sub])
                if sub is None:
                    scr = eye.project(mesh.vertices.astype(float), w, h)
                    tri = scr[tris]                           # (T, 3, 3)
                else:
                    # project only the vertices the near triangles use
                    vid, inv = np.unique(tris, return_inverse=True)
                    scr = eye.project(mesh.vertices[vid].astype(float), w, h)
                    tri = scr[inv.reshape(tris.shape)]
                ok = (tri[:, :, 2] > 0).all(axis=1)
                corners_in = _inside_rect(tri[:, :, :2], rect)
                if crossing:
                    which = _touching(owner, ok & corners_in.any(axis=1),
                                      lambda rest: _triangles_touch_rect(
                                          tri[rest, :, :2], rect))
                else:
                    which = _wholly(mesh.face_of_triangle, owner,
                                    ok & corners_in.all(axis=1))
                caught.extend((obj.id, "face", int(i)) for i in which)
        return caught

    # -------------------------------------------------------- control points

    @property
    def cv_enabled(self) -> set:
        """The objects showing their control points — every pane, one set.

        A pane used to keep its own, and points on in the Top view left the
        Right view drawing a bare line: no markers to pick, and no gumball
        either, since a gumball will not stand on a point its own pane is not
        showing. A corner picked in one view was picked nowhere else. The
        drawing owns this, so all of its panes agree about it.
        """
        return self.scene.cv_enabled

    # ---------------------------------------------------------- view history

    def note_view_change(self, now: float | None = None):
        """Notice that the view has moved, and where it moved from.

        Called every time the pane paints, which is the one place every way
        of moving the camera meets: a drag, the wheel, a swipe to an axis,
        `top`, `zoomextents`, the SpaceMouse. Hooking each of those instead
        would mean finding all of them and finding each new one after that.

        What is recorded is a gesture rather than a frame. A drag arrives as
        a hundred small changes with no gap between them and is one thing you
        did, so a change within VIEW_SETTLE of the last one carries on the
        entry already there, and only a change after a pause starts a new one.
        """
        state = self.camera.state()
        if state == self._view_last:
            return
        when = time.monotonic() if now is None else now
        if when - self._view_moved_at > VIEW_SETTLE:
            self.view_history.record(self._view_last)
        self._view_last = state
        self._view_moved_at = when
        self.cameraMoved.emit()

    def _go_to_view_state(self, state) -> bool:
        if state is None:
            return False
        self.camera.restore(state)
        # so the next paint does not read this as somewhere new you went,
        # and so the next real move is a step of its own however soon it is
        self._view_last = self.camera.state()
        self._view_moved_at = 0.0
        self.update()
        return True

    def undo_view(self) -> bool:
        """Back to the view before the last change. False if there is none."""
        return self._go_to_view_state(
            self.view_history.undo(self.camera.state()))

    def redo_view(self) -> bool:
        """Forward again, after an undo_view. False if there is none."""
        return self._go_to_view_state(
            self.view_history.redo(self.camera.state()))

    @property
    def dir_enabled(self) -> set:
        """The objects showing direction arrows, for the same reason.

        Which way a curve runs is a fact about the curve, so every pane
        showing that curve says the same thing about it.
        """
        return self.scene.dir_enabled

    def _dir_entry(self, obj) -> np.ndarray:
        """(N, 2, 3): where each arrow stands and which way it points.

        Worked out from the shape, which is slow enough to be worth keeping,
        and thrown away when the shape changes: the whole point of Flip is
        that the arrows come back round the other way.
        """
        from ..core import geometry as _g
        entry = self._dir_cache.get(obj.id)
        key = obj.mesh.uid            # not id(obj.mesh) — see DisplayMesh.uid
        if entry is None or entry[0] != key:
            try:
                found = _g.direction_arrows(obj.shape, ARROW_COUNT)
            except _g.GeometryError:
                found = []
            entry = (key, np.asarray(found, float).reshape(-1, 2, 3))
            self._dir_cache[obj.id] = entry
        return entry[1]

    def _cv_points(self, obj) -> np.ndarray | None:
        return self._cv_entry(obj)[0]

    def _cv_entry(self, obj) -> tuple:
        """(points, grid) — grid is (nu, nv) for surfaces, None for curves."""
        from ..core import geometry as _g
        entry = self._cv_cache.get(obj.id)
        key = obj.mesh.uid            # not id(obj.mesh) — see DisplayMesh.uid
        if entry is None or entry[0] != key:
            try:
                if obj.kind == "surface":
                    pts, grid = _g.surface_control_points(obj.shape)
                    pts = np.asarray(pts, float)
                elif obj.kind == "subd":
                    pts = np.asarray(obj.shape.vertices, float)
                    grid = obj.shape.topology.cage.edges
                else:
                    pts = np.asarray(_g.get_control_points(obj.shape), float)
                    grid = None
            except _g.GeometryError:
                return (None, None)
            entry = (key, pts, grid)
            self._cv_cache[obj.id] = entry
        return (entry[1], entry[2])

    def _cv_hit(self, px, py):
        """(obj_id, index, world_pos) of a control point near the pixel.

        Points within a few pixels of each other all count as under the
        cursor and the front-most of those wins, the same rule the edges
        use. Closest-in-2D on its own handed the click to whichever point
        happened to land a pixel nearer, which on a surface seen face on is
        as often as not the one round the back.
        """
        w, h = self.width(), self.height()
        found = []
        for obj_id in list(self.cv_enabled):
            obj = self.scene.get(obj_id)
            if obj is None:
                self.cv_enabled.discard(obj_id)
                continue
            pts = self._cv_points(obj)
            if pts is None or not len(pts):
                continue
            scr = self.camera.project(pts, w, h)
            d2 = (scr[:, 0] - px) ** 2 + (scr[:, 1] - py) ** 2
            d2[scr[:, 2] <= 0] = np.inf
            near = np.flatnonzero(d2 <= CV_PICK_RADIUS_PX ** 2)
            if len(near):
                found.append((obj_id, pts, near, d2[near], scr[near, 2]))
        if not found:
            return None
        band = (math.sqrt(min(float(f[3].min()) for f in found))
                + PICK_DEPTH_BAND_PX) ** 2
        best, best_depth = None, np.inf
        for obj_id, pts, near, d2, depth in found:
            within = d2 <= band
            if not within.any():
                continue
            j = int(np.argmin(np.where(within, depth, np.inf)))
            if float(depth[j]) < best_depth:
                best_depth = float(depth[j])
                i = int(near[j])
                best = (obj_id, i, tuple(pts[i]))
        return best

    def _pick_control_point(self, obj_id, index, modifiers) -> bool:
        """Take hold of a clicked control point. True if it is now held.

        A control point you have clicked is a picked thing like an edge or a
        face, and until it went into the selection there was nothing for the
        gumball to anchor to: the only way to move a corner was to fling it
        about in the plane of the screen, with no axis and no typed distance.

        Picking one lets go of the curve, because a gumball holding the point
        and the polyline it belongs to would move both at once. Shift and
        Ctrl add a point to the ones already held, or put one back.
        """
        sel = self.selection
        entry = (obj_id, "cv", index)
        if modifiers & (Qt.KeyboardModifier.ShiftModifier
                        | Qt.KeyboardModifier.ControlModifier):
            sel.toggle_subobject(*entry)
            return entry in sel.subobjects
        if sel.ids or sel.subobjects != [entry]:
            sel.set([])                    # clears the sub-objects with them
            sel.toggle_subobject(*entry)
        return True

    def _mouse_speed(self, key: str) -> float:
        """A speed multiplier from the Mouse preferences; 1 when unset."""
        return (float(self.config.get("mouse", key, default=1.0))
                if self.config else 1.0)

    def _nav_button(self) -> Qt.MouseButton:
        """The mouse button used for orbit/pan (configurable)."""
        name = (self.config.get("mouse", "orbit_button", default="right")
                if self.config else "right")
        return (Qt.MouseButton.RightButton if name == "right"
                else Qt.MouseButton.MiddleButton)

    def _wheel_depth(self, px, py, origin, direction):
        """Forward depth at a perspective pixel, or None in open space.

        Use the visible meshes, including locked layers. Clicks apply
        selection filters and bias points and curves ahead of faces, and
        mix ray distance with forward depth, none of which suits a dolly.
        """
        from ..core.snaps import in_sight

        cam = self.camera
        w, h = self.width(), self.height()
        r = PICK_RADIUS_PX
        rect = px - r, py - r, px + r, py + r, w, h
        clips = self._clip_vectors()
        cosine = float(direction @ normalize(cam.target - origin))
        best = np.inf
        for i in cam.boxes_at(px, py, w, h, r):
            obj = self._camera_objects[i]
            if obj.clip_plane is not None or obj.id in self._tess_pending:
                continue
            mesh = self._refine.shown(obj)
            if mesh.is_cloud:
                depth = self._nearest_cloud_point(mesh, cam, px, py, w, h)
                if depth is not None:
                    best = min(best, depth)
                continue
            if mesh.has_faces:
                tris, _ = self._near_triangles(mesh, *rect)
                t = ray_triangle_hits(origin - mesh.origin, direction,
                                      mesh.local[tris[:, 0]].astype(float),
                                      mesh.local[tris[:, 1]].astype(float),
                                      mesh.local[tris[:, 2]].astype(float))
                if clips:
                    t = t[np.isfinite(t)]
                    t = t[in_sight(origin + t[:, None] * direction, clips)]
                best = min(best, t.min(initial=np.inf) * cosine)
            elif len(mesh.local_edges):
                segs, _ = self._near_segments(mesh, *rect)
                scr = cam.project(segs.reshape(-1, 3), w, h)
                # Undo the perspective divide before interpolating along
                # a sloping segment (one end can even be behind the eye).
                offset = (scr[:, :2] - (px, py)) * scr[:, 2:]
                d2, u = _segment_distance(np.zeros(2), offset[::2],
                                          offset[1::2])
                z = scr[::2, 2] * (1 - u) + scr[1::2, 2] * u
                near = (z > 0) & (d2 < (r * z) ** 2)
                if clips:
                    near &= in_sight(segs[:, 0] * (1 - u[:, None])
                                     + segs[:, 1] * u[:, None], clips)
                best = min(best, z[near].min(initial=np.inf))
            if len(mesh.local_points):
                pts = mesh.points
                scr = cam.project(pts, w, h)
                near = ((scr[:, 0] - px) ** 2 + (scr[:, 1] - py) ** 2 < r * r)
                near &= scr[:, 2] > 0
                if clips:
                    near &= in_sight(pts, clips)
                best = min(best, scr[near, 2].min(initial=np.inf))
        return float(best) if np.isfinite(best) else None

    def wheelEvent(self, ev):
        self.land_flight()          # zoom from where you were going, not from midway
        steps = ev.angleDelta().y() / 120.0
        if self.config and self.config.get("mouse", "invert_scroll",
                                           default=False):
            steps = -steps
        steps *= self._mouse_speed("zoom_speed")
        if self.space != "model":
            pos = ev.position()
            self.layout_view.wheel(steps, pos.x(), pos.y())
            self.update()
            return
        pos = ev.position()
        to_cursor = self.config is None or self.config.get(
            "mouse", "zoom_to_cursor", default=True)
        px, py = ((pos.x(), pos.y()) if to_cursor
                  else (self.width() / 2, self.height() / 2))
        origin, direction = self.camera.ray_through(
            px, py, self.width(), self.height())
        if self.camera.projection == "perspective":
            if not steps:
                return
            depth = None
            if steps > 0:
                self._refresh_camera_bounds()
                depth = self._wheel_depth(px, py, origin, direction)
            self.camera.dolly(steps, direction, depth)
            self.update()
            return
        anchor = ray_plane_any(
            origin, direction, self.camera.target,
            normalize(self.camera.target - self.camera.position))
        before = self.camera.distance
        self.camera.zoom(steps)
        if anchor is not None and to_cursor:
            f = self.camera.distance / before
            self.camera.target = anchor + (self.camera.target - anchor) * f
        self.update()

    _NUDGE_KEYS = {
        Qt.Key.Key_Left: (-1, 0, 0), Qt.Key.Key_Right: (1, 0, 0),
        Qt.Key.Key_Down: (0, -1, 0), Qt.Key.Key_Up: (0, 1, 0),
        Qt.Key.Key_PageDown: (0, 0, -1), Qt.Key.Key_PageUp: (0, 0, 1),
    }

    def _nudge(self, direction) -> bool:
        ids = [i for i in self.selection.ids
               if (o := self.scene.get(i)) is not None and not o.locked]
        if not ids:
            return False
        from ..core import geometry as g
        step = self.grid_snap_step if self.grid_snap else 1.0
        mods = QApplication.queryKeyboardModifiers()
        if mods & Qt.KeyboardModifier.ShiftModifier:
            step *= 10.0
        if mods & Qt.KeyboardModifier.ControlModifier:
            step *= 0.1
        vec = (self.cplane.xdir * direction[0]
               + self.cplane.ydir * direction[1]
               + self.cplane.normal * direction[2]) * step
        self.window_checkpoint("nudge")
        moved = translation(vec)
        for oid in ids:
            obj = self.scene.get(oid)
            self.scene.replace_shape(oid, g.translate(obj.shape, tuple(vec)),
                                     moved=(obj.shape, moved))
        self.update()
        return True

    def event(self, ev):
        # Qt spends Tab on focus navigation before keyPressEvent is reached,
        # so the direction lock has to be claimed here or clicking in the
        # viewport mid-pick would quietly cost you the key.
        #
        # Backtab is what X sends for Shift+Tab: a key of its own, not Tab
        # carrying a modifier. It has to count, because Shift is the ortho
        # override, so aiming square and then freezing that aim is one
        # gesture and the plain Tab is the one nobody presses.
        if (ev.type() == ev.Type.KeyPress and self.point_mode
                and self.space == "model"
                and ev.key() in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab)):
            self.tabPressed.emit()
            return True
        # and with a Sub-D in hand, Tab shows it smooth or as its cage
        if (ev.type() == ev.Type.KeyPress and not self.point_mode
                and self.space == "model" and ev.key() == Qt.Key.Key_Tab
                and self.subd_in_hand()):
            self.tabPressed.emit()
            return True
        # A live drag answers its own keys ahead of any shortcut bound to
        # them, or Backspace, there to take back a typed digit, would
        # delete what is being dragged (#211).
        if (ev.type() == ev.Type.ShortcutOverride
                and self._drag_answers_key(ev)):
            ev.accept()
            return True
        return super().event(ev)

    def subd_in_hand(self) -> bool:
        """Whether a Sub-D is selected, or a part of one is held."""
        sel = self.selection
        if any(o.kind == "subd" for o in sel.objects()):
            return True
        for oid, _kind, _i in sel.subobjects:
            obj = self.scene.get(oid)
            if obj is not None and obj.kind == "subd":
                return True
        return False

    def _drag_answers_key(self, ev) -> bool:
        gb = self._live_gumball()
        if gb.drag is None:
            return False
        if ev.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter,
                        Qt.Key.Key_Escape, Qt.Key.Key_Backspace):
            return True
        return bool(ev.text()) and ev.text() in "0123456789.-" \
            and gb.accepts_typing()

    def keyPressEvent(self, ev):
        # while a gumball drag is live, type an exact distance/angle/factor
        gb = self._live_gumball()
        if gb.drag is not None:
            key = ev.key()
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                if gb.commit_typed():
                    self.update()
                    return
            elif key == Qt.Key.Key_Escape:
                gb.cancel_drag()
                self.update()
                return
            elif key == Qt.Key.Key_Backspace:
                # Mid-drag it only ever edits the typed value: passed on,
                # the window would take it for Delete.
                if gb.type_char("back"):
                    self.update()
                return
            elif ev.text() in "0123456789.-" and ev.text() \
                    and gb.accepts_typing():
                gb.type_char(ev.text())
                self.update()
                return
        if self.space != "model":
            lv = self.layout_view
            if ev.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace) \
                    and lv.delete_selected():
                self.update()
                return
            if ev.key() == Qt.Key.Key_Escape and (lv.selected or lv.corners):
                # A first Escape lets go of the corner, a second of the
                # detail it belongs to.
                if lv.corners:
                    lv.corners = []
                else:
                    lv.selected = []
                self.layoutSelectionChanged.emit()
                self.update()
                return
        d = self._NUDGE_KEYS.get(ev.key())
        if d is not None and self.space == "model" and self.selection.ids \
                and self._nudge(d):
            return
        if ev.key() == Qt.Key.Key_Escape:
            if self.gumball.drag is not None:
                self.gumball.cancel_drag()
                self.update()
                return
            self.escapePressed.emit()
        else:
            super().keyPressEvent(ev)


def _axis_guide(base, direction, reach: float) -> np.ndarray:
    """The held axis, as a segment long enough to run out of the view.

    Both ways from the base, because the lock holds the whole line rather
    than a half-ray: the cursor is allowed back past the point it was
    taken from.
    """
    b = np.asarray(base, float)
    d = np.asarray(direction, float)
    d = d / max(float(np.linalg.norm(d)), 1e-12)
    return np.stack([b - reach * d, b + reach * d])


def _snap_marker(kind: str, c: np.ndarray, right: np.ndarray,
                 up: np.ndarray, s: float) -> np.ndarray:
    """Snap marker glyphs, as GL_LINES vertex pairs."""
    r = np.asarray(right, float) * s
    u = np.asarray(up, float) * s
    c = np.asarray(c, float)

    def loop(pts):
        return [np.stack([pts[i], pts[(i + 1) % len(pts)]])
                for i in range(len(pts))]

    if kind in ("end", "point"):           # square around the snapped point
        segs = loop([c - r - u, c + r - u, c + r + u, c - r + u])
    elif kind == "mid":                   # triangle
        segs = loop([c - r - u, c + r - u, c + u])
    elif kind == "center":                # octagon ~ circle
        pts = []
        for k in range(8):
            a = k * np.pi / 4
            pts.append(c + r * np.cos(a) + u * np.sin(a))
        segs = loop(pts)
    elif kind == "quad":                  # diamond
        segs = loop([c - r, c - u, c + r, c + u])
    elif kind == "int":                   # X
        segs = [np.stack([c - r - u, c + r + u]),
                np.stack([c - r + u, c + r - u])]
    elif kind == "appint":                # X with the middle missing
        # the gap is the point: the two curves cross here on screen and
        # nothing is joined, which is what separates this from `int`
        segs = [np.stack([c + d * 0.4, c + d])
                for d in (r + u, -(r + u), r - u, u - r)]
    elif kind == "tan":                   # a circle with a line across its top
        # the circle sits on the snapped point's line from below and the
        # bar touches its top: a tangent, drawn
        mid = c - u * 0.25
        pts = [mid + r * 0.65 * np.cos(k * np.pi / 4)
               + u * 0.65 * np.sin(k * np.pi / 4) for k in range(8)]
        segs = loop(pts) + [np.stack([c - r * 1.3 + u * 0.4,
                                      c + r * 1.3 + u * 0.4])]
    elif kind == "perp":                  # perpendicular glyph
        segs = [np.stack([c - r - u, c + r - u]),
                np.stack([c - u, c + u])]
    elif kind in ("cross", "curve"):      # two lines meeting: an X
        segs = [np.stack([c - r - u, c + r + u]),
                np.stack([c - r + u, c + r - u])]
    elif kind in ("tracked", "stop"):     # a tracked point: a plain cross
        segs = [np.stack([c - r, c + r]), np.stack([c - u, c + u])]
    elif kind == "guide":                 # on a guide: a small ring
        pts = [c + (r * np.cos(k * np.pi / 4) + u * np.sin(k * np.pi / 4))
               * 0.45 for k in range(8)]
        segs = loop(pts)
    else:                                 # near: slash
        segs = [np.stack([c - r - u, c + r + u]),
                np.stack([c - r, c + r])]
    return np.concatenate(segs)


# What the label beside the cursor calls each snap.
_SNAP_NAMES = {"end": "End", "point": "Point", "mid": "Mid",
               "center": "Center", "quad": "Quad", "int": "Int",
               "appint": "Apparent int", "perp": "Perp", "near": "Near",
               "tan": "Tangent"}

# A guide's colour says which way it runs: the grid's axis colours for X
# and Y, lavender for a direction borrowed from an edge, grey for the rest.
_GUIDE_COLOURS = {"x": theme.GRID_AXIS_X, "y": theme.GRID_AXIS_Y,
                  "par": theme.GUIDE_PARALLEL, "perp": theme.GUIDE_PARALLEL}


def _dashes(start, end, on: float, off: float, tail: float) -> np.ndarray:
    """A dashed line from `start` through `end` and `tail` on past it, as
    (K, 2, 3) segments. Dash lengths are world units, worked out from the
    pixel size where the line is looked at, so they read the same at any
    zoom."""
    a = np.asarray(start, float)
    b = np.asarray(end, float)
    d = b - a
    length = float(np.linalg.norm(d))
    if length < 1e-12 or on <= 0:
        return np.zeros((0, 2, 3))
    unit = d / length
    total = length + max(tail, 0.0)
    period = on + max(off, 0.0)
    starts = np.arange(0.0, total, period)
    stops = np.minimum(starts + on, total)
    return np.stack([a + starts[:, None] * unit, a + stops[:, None] * unit],
                    axis=1)


def _snap_marker_color(space: str) -> tuple[float, float, float, float]:
    """High-contrast snap ink for dark model views and pale paper."""
    if space == "model":
        return (1.0, 1.0, 1.0, 0.95)
    return (*theme.SELECTION_COLOR, 1.0)


def _inside_rect(pts: np.ndarray, rect) -> np.ndarray:
    """Which of these 2D points (..., 2) lie in the screen rect."""
    x, y = pts[..., 0], pts[..., 1]
    return ((x >= rect[0]) & (x <= rect[2])
            & (y >= rect[1]) & (y <= rect[3]))


def _wholly(owner_all: np.ndarray, owner: np.ndarray,
            inside: np.ndarray) -> np.ndarray:
    """The owners (edge or face ids) every one of whose pieces is inside.

    `owner_all` names each piece in the whole mesh and `owner` only the
    pieces that were worth testing; the count has to be taken over the
    whole, since a piece not worth testing is one that lies outside.
    """
    if not len(owner):
        return np.zeros(0, np.int32)
    n = int(owner_all.max()) + 1
    total = np.bincount(owner_all, minlength=n)
    held = np.bincount(owner[inside], minlength=n)
    return np.flatnonzero((total > 0) & (held == total))


def _touching(owner: np.ndarray, cheap: np.ndarray, expensive) -> np.ndarray:
    """The owners any piece of which touches the band.

    A piece with a corner inside settles its owner at once, and on a
    dense mesh that is nearly all of them; the dearer question, whether
    a piece touches with no corner inside, is only put to the pieces of
    owners not yet settled.
    """
    held = np.unique(owner[cheap])
    rest = np.flatnonzero(~np.isin(owner, held))
    if len(rest):
        more = np.unique(owner[rest[expensive(rest)]])
        held = np.union1d(held, more)
    return held


def _segments_touch_rect(a: np.ndarray, b: np.ndarray, rect) -> np.ndarray:
    """Which 2D segments a->b (N, 2) touch the screen rect at all.

    Liang-Barsky: the part of each segment inside the rect is the
    parameter range left after clipping against its four sides, and the
    segment touches when that range is not empty. An endpoint inside
    counts, and so does passing clean through with neither end in.
    """
    d = b - a
    t0 = np.zeros(len(a))
    t1 = np.ones(len(a))
    alive = np.ones(len(a), bool)
    for p, q in ((-d[:, 0], a[:, 0] - rect[0]), (d[:, 0], rect[2] - a[:, 0]),
                 (-d[:, 1], a[:, 1] - rect[1]), (d[:, 1], rect[3] - a[:, 1])):
        flat = np.abs(p) < 1e-12
        alive &= ~(flat & (q < 0))
        with np.errstate(divide="ignore", invalid="ignore"):
            t = np.where(flat, 0.0, q / np.where(flat, 1.0, p))
        enters = (~flat) & (p < 0)
        leaves = (~flat) & (p > 0)
        t0 = np.where(enters, np.maximum(t0, t), t0)
        t1 = np.where(leaves, np.minimum(t1, t), t1)
    return alive & (t0 <= t1)


def _triangles_touch_rect(tri: np.ndarray, rect) -> np.ndarray:
    """Which 2D triangles (T, 3, 2) overlap the screen rect at all.

    Two convex shapes overlap when a corner of one lies inside the other
    or a side of one crosses a side of the other, so all three are asked:
    a triangle corner in the rect, a triangle side through the rect, and
    a rect corner in the triangle, which is the band dropped wholly
    inside one big face.
    """
    if not len(tri):
        return np.zeros(0, bool)
    hit = _inside_rect(tri, rect).any(axis=1)
    for i in range(3):
        hit |= _segments_touch_rect(tri[:, i], tri[:, (i + 1) % 3], rect)
    corners = ((rect[0], rect[1]), (rect[2], rect[1]),
               (rect[2], rect[3]), (rect[0], rect[3]))
    a, b, c = tri[:, 0], tri[:, 1], tri[:, 2]
    for cx, cy in corners:
        p = np.array([cx, cy])
        s0 = _side(a, b, p)
        s1 = _side(b, c, p)
        s2 = _side(c, a, p)
        hit |= ((s0 >= 0) & (s1 >= 0) & (s2 >= 0)) | \
               ((s0 <= 0) & (s1 <= 0) & (s2 <= 0))
    return hit


def _side(a: np.ndarray, b: np.ndarray, p: np.ndarray) -> np.ndarray:
    """Which side of each 2D line a->b the point p falls; 0 is on it."""
    return ((b[:, 0] - a[:, 0]) * (p[1] - a[:, 1])
            - (b[:, 1] - a[:, 1]) * (p[0] - a[:, 0]))


def square_corner(bu, bv, u, v):
    """The far corner of a square dragged out from (bu, bv) toward (u, v).

    Its sides are as long as the longer of the two the cursor spans, on
    whichever side of the first corner the cursor is: the square grows to
    meet the cursor rather than shrinking away from it.
    """
    side = max(abs(u - bu), abs(v - bv))
    return (bu + math.copysign(side, u - bu),
            bv + math.copysign(side, v - bv))


def seen_edge_on(vertices, triangles, direction, slant=EDGE_ON_SLANT):
    """Whether every one of these triangles is seen edge on along `direction`.

    Edge on means the sight line runs within about six degrees of the
    triangle's plane, where a face 100 pixels deep shows as a sliver ten
    thick. A triangle with no area has no face to show and counts as edge on.
    """
    tri = np.asarray(triangles).reshape(-1, 3)
    if not len(tri):
        return True
    a, b, c = (vertices[tri[:, i]].astype(float) for i in range(3))
    n = np.cross(b - a, c - a)
    size = np.linalg.norm(n, axis=1)
    d = np.asarray(direction, float)
    d = d / (np.linalg.norm(d) or 1.0)
    facing = np.abs(n @ d)
    return bool(np.all(facing <= slant * np.maximum(size, 1e-300)))


def _point_segment_dist2(p: np.ndarray, a: np.ndarray,
                         b: np.ndarray) -> np.ndarray:
    """Squared distance from point p to 2D segments a->b (vectorized)."""
    return _segment_distance(p, a, b)[0]


def _segment_distance(p, a, b):
    """Squared distance and the fraction along each closest segment."""
    ab = b - a
    ap = p[None, :] - a
    denom = np.einsum("ij,ij->i", ab, ab)
    denom[denom < 1e-12] = 1e-12
    t = np.clip(np.einsum("ij,ij->i", ap, ab) / denom, 0.0, 1.0)
    closest = a + ab * t[:, None]
    d = p[None, :] - closest
    return np.einsum("ij,ij->i", d, d), t
