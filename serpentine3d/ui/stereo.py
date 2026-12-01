"""Anaglyph stereo: two eyes' pictures in one, for red/cyan glasses (#132).

The viewport draws the scene once per eye (`Camera.as_eye`), keeps each
picture in a texture, and lays them over each other here through a pair of
colour matrices, one per eye. Red goes to the left eye and cyan to the
right, the usual way round for glasses.

How the colours are shared out is the choice that matters to the eyes:

- ``dubois``: Eric Dubois's least-squares mix, the one that leaks least
  from one eye into the other and keeps some colour. The default.
- ``half``: the left eye sees brightness, the right eye colour.
- ``colour``: each eye keeps its own channels as drawn. Most colour, but a
  saturated part can vanish behind one filter and shimmer.
- ``grey``: brightness only, to both eyes. Least colour, least strain.

Everything is drawn in software from the ordinary frame, so any card that
draws the viewport at all can show it; no quad-buffered stereo needed.
"""

from __future__ import annotations

import numpy as np
from OpenGL import GL

MODES = ("dubois", "half", "colour", "grey")
LABELS = {"dubois": "Dubois", "half": "HalfColour", "colour": "Colour",
          "grey": "Grey"}

_LUMA = np.array([0.299, 0.587, 0.114])
_NONE = np.zeros(3)

# (left, right): rows are the red, green and blue that come out.
MATRICES = {
    "dubois": (np.array([[0.456, 0.500, 0.176],
                         [-0.040, -0.038, -0.016],
                         [-0.015, -0.021, -0.005]]),
               np.array([[-0.043, -0.088, -0.002],
                         [0.378, 0.734, -0.018],
                         [-0.072, -0.113, 1.226]])),
    "half": (np.array([_LUMA, _NONE, _NONE]),
             np.array([_NONE, [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]])),
    "colour": (np.array([[1.0, 0.0, 0.0], _NONE, _NONE]),
               np.array([_NONE, [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]])),
    "grey": (np.array([_LUMA, _NONE, _NONE]),
             np.array([_NONE, _LUMA, _LUMA])),
}

DEFAULT_MODE = "dubois"
# Eyes a thirtieth of the way to the target apart: the stereo
# photographer's rule of thumb, and at the default lens it puts the far
# distance about 2% of the pane's width behind the screen.
DEFAULT_SEPARATION = 3.0          # percent of the viewing distance
# Past a fifth of the distance the two pictures are too far apart to fuse.
SEPARATION_RANGE = (0.1, 20.0)


def combine(left, right, mode: str) -> np.ndarray:
    """One pixel's colour from what each eye sees: the shader's sum."""
    lm, rm = MATRICES[mode]
    out = lm @ np.asarray(left, float) + rm @ np.asarray(right, float)
    return np.clip(out, 0.0, 1.0)


_VERT = """
#version 330 core
layout(location=0) in vec2 pos;
out vec2 vUV;
void main() { vUV = pos * 0.5 + 0.5; gl_Position = vec4(pos, 0.0, 1.0); }
"""

_FRAG = """
#version 330 core
in vec2 vUV;
uniform sampler2D uLeft;
uniform sampler2D uRight;
uniform mat3 uLeftMix;
uniform mat3 uRightMix;
out vec4 frag;
void main() {
    vec3 l = texture(uLeft, vUV).rgb;
    vec3 r = texture(uRight, vUV).rgb;
    frag = vec4(clamp(uLeftMix * l + uRightMix * r, 0.0, 1.0), 1.0);
}
"""


class Anaglyph:
    """The GL half: two eye textures and the shader that lays them over.

    Made inside a current context and belonging to it; a new context
    needs a new one. The frame is multisampled, so each eye is resolved
    into its texture with a blit rather than copied.
    """

    def __init__(self, compile_program):
        self._prog = compile_program(_VERT, _FRAG)
        self._size = (0, 0)
        self._tex = [0, 0]
        self._fbo = [0, 0]

    def _ensure(self, w: int, h: int):
        if self._size == (w, h) and self._fbo[0]:
            return
        self._free_targets()
        for i in range(2):
            tex = GL.glGenTextures(1)
            GL.glBindTexture(GL.GL_TEXTURE_2D, tex)
            GL.glTexImage2D(GL.GL_TEXTURE_2D, 0, GL.GL_RGBA8, w, h, 0,
                            GL.GL_RGBA, GL.GL_UNSIGNED_BYTE, None)
            for p in (GL.GL_TEXTURE_MIN_FILTER, GL.GL_TEXTURE_MAG_FILTER):
                GL.glTexParameteri(GL.GL_TEXTURE_2D, p, GL.GL_NEAREST)
            for p in (GL.GL_TEXTURE_WRAP_S, GL.GL_TEXTURE_WRAP_T):
                GL.glTexParameteri(GL.GL_TEXTURE_2D, p, GL.GL_CLAMP_TO_EDGE)
            fbo = GL.glGenFramebuffers(1)
            GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, fbo)
            GL.glFramebufferTexture2D(GL.GL_FRAMEBUFFER,
                                      GL.GL_COLOR_ATTACHMENT0,
                                      GL.GL_TEXTURE_2D, tex, 0)
            self._tex[i], self._fbo[i] = int(tex), int(fbo)
        GL.glBindTexture(GL.GL_TEXTURE_2D, 0)
        self._size = (w, h)

    def keep(self, eye: int, frame_fbo: int, w: int, h: int):
        """Resolve what is drawn in `frame_fbo` into eye 0 (left) or 1."""
        self._ensure(w, h)
        GL.glBindFramebuffer(GL.GL_READ_FRAMEBUFFER, frame_fbo)
        GL.glBindFramebuffer(GL.GL_DRAW_FRAMEBUFFER, self._fbo[eye])
        GL.glBlitFramebuffer(0, 0, w, h, 0, 0, w, h,
                             GL.GL_COLOR_BUFFER_BIT, GL.GL_NEAREST)
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, frame_fbo)

    def compose(self, quad_vao: int, mode: str):
        """Lay the two eyes over whatever framebuffer is bound."""
        lm, rm = MATRICES.get(mode, MATRICES[DEFAULT_MODE])
        GL.glUseProgram(self._prog)
        for name, unit, tex in (("uLeft", 0, self._tex[0]),
                                ("uRight", 1, self._tex[1])):
            GL.glActiveTexture(GL.GL_TEXTURE0 + unit)
            GL.glBindTexture(GL.GL_TEXTURE_2D, tex)
            GL.glUniform1i(GL.glGetUniformLocation(self._prog, name), unit)
        # numpy is row-major, so hand the rows over as GL's columns
        for name, m in (("uLeftMix", lm), ("uRightMix", rm)):
            GL.glUniformMatrix3fv(GL.glGetUniformLocation(self._prog, name),
                                  1, GL.GL_TRUE,
                                  np.ascontiguousarray(m, np.float32))
        GL.glDisable(GL.GL_DEPTH_TEST)
        GL.glDisable(GL.GL_BLEND)
        GL.glBindVertexArray(quad_vao)
        GL.glDrawArrays(GL.GL_TRIANGLE_STRIP, 0, 4)
        GL.glBindVertexArray(0)
        GL.glBindTexture(GL.GL_TEXTURE_2D, 0)
        GL.glActiveTexture(GL.GL_TEXTURE0)
        GL.glUseProgram(0)

    def _free_targets(self):
        if self._fbo[0]:
            GL.glDeleteFramebuffers(2, self._fbo)
            GL.glDeleteTextures(2, self._tex)
        self._tex, self._fbo = [0, 0], [0, 0]
        self._size = (0, 0)

    def release(self):
        self._free_targets()
        if self._prog:
            GL.glDeleteProgram(self._prog)
            self._prog = 0
