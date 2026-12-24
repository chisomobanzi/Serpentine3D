"""Screen-space horizon search and overhead shadows for Rendered surfaces.

Draw just the opaque faces into an eye-space normal and linear depth buffer.
The second pass measures how much of each surface's hemisphere is blocked.
Filtering that result in the material shader leaves MSAA, edges, selection
lines, the grid and the rest of the drawing on their original target.
An overhead view supplies the shadows under forms whose contact with a
surface is hidden from the camera. It stays current as the camera orbits.
"""

import numpy as np
from OpenGL import GL
from PySide6.QtOpenGL import QOpenGLFramebufferObject as Framebuffer


GEOMETRY_FRAG = """
#version 330 core
in vec3 vNormal;
in vec3 vPosView;
out vec4 frag;
void main() {
    vec3 n = normalize(vNormal);
    frag = vec4(gl_FrontFacing ? n : -n, -vPosView.z);
}
"""

# Red holds the topmost surface's height. Green is the footprint on z=0.
# Filtering the latter at a few scales gives the ground a soft shadow
# without alpha blending every triangle onto the drawing.
HEIGHT_FRAG = """
#version 330 core
uniform float uGround;
out vec2 frag;
void main() {
    float height = 1.0 - gl_FragCoord.z;
    frag = vec2(height, step(uGround, height));
}
"""

GROUND_VERT = """
#version 330 core
layout(location=0) in vec2 pos;
uniform mat4 uMVP;
out vec2 uv;
void main() {
    uv = pos * 0.5 + 0.5;
    gl_Position = uMVP * vec4(pos, 0.0, 1.0);
}
"""

GROUND_FRAG = """
#version 330 core
uniform sampler2D uHeight;
in vec2 uv;
out vec4 frag;
void main() {
    float coverage = 0.25 * textureLod(uHeight, uv, 3.0).g
                   + 0.35 * textureLod(uHeight, uv, 4.5).g
                   + 0.40 * textureLod(uHeight, uv, 5.8).g;
    frag = vec4(0.0, 0.0, 0.0, 0.55 * coverage);
}
"""

HORIZON_FRAG = """
#version 330 core
uniform sampler2D uGeometry;
uniform sampler2D uHeight;
uniform mat4 uToLight;
uniform vec2 uPixel;      // eye-space size of a pixel at unit depth
uniform vec2 uCenter;     // optical axis in pixels, including stereo shifts
uniform bool uPerspective;
out vec4 frag;

vec3 positionAt(ivec2 xy, float depth) {
    vec2 offset = vec2(xy) + 0.5 - uCenter;
    return vec3(offset * uPixel * (uPerspective ? depth : 1.0), -depth);
}

float overhead(vec3 p, vec3 normal, float noise) {
    vec3 n = normalize(mat3(uToLight) * normal);
    if (n.z <= 0.2) return 0.0;
    vec3 light = (uToLight * vec4(p, 1.0)).xyz + 0.5;
    float size = float(textureSize(uHeight, 0).x);
    float angle = 6.2831853 * noise;
    vec2 dir = vec2(cos(angle), sin(angle));
    float sum = 0.0;
    // A spiral of depth comparisons. Measure the height above the
    // receiving plane so a sloping face never casts on itself.
    for (int i = 0; i < 32; ++i) {
        float radius = 0.115 * (float(i) + 0.5) / 32.0;
        vec2 delta = dir * radius;
        ivec2 q = ivec2((light.xy + delta) * size);
        float h = texelFetch(uHeight, q, 0).r;
        if (h == 0.0) continue;  // Empty texels have no blocking surface.
        float rise = dot(n, vec3(delta, h - light.z)) - 1.25 / size;
        sum += smoothstep(0.0, 1.35 * radius, rise);
        dir = mat2(-0.73737, 0.67549, -0.67549, -0.73737) * dir;
    }
    return (0.48 / 32.0) * sum * smoothstep(0.2, 0.95, n.z);
}

void main() {
    ivec2 size = textureSize(uGeometry, 0);
    ivec2 xy = ivec2(gl_FragCoord.xy);
    vec4 center = texelFetch(uGeometry, xy, 0);
    if (center.w == 0.0) {
        frag = vec4(0.0);
        return;
    }
    vec3 p = positionAt(xy, center.w);
    float reach = 0.12 * float(min(size.x, size.y));
    float radius = reach * uPixel.y * (uPerspective ? center.w : 1.0);

    // Rotate the spokes and offset the radial steps independently. Reusing
    // the angle for both leaves diagonal stripes across soft shadows.
    float noise = fract(52.982 * fract(dot(gl_FragCoord.xy, vec2(0.06711, 0.00584))));
    float seed = fract(dot(gl_FragCoord.xy, vec2(0.75487767, 0.56984030)));
    float angle = noise * 0.78539816;
    vec2 dir = vec2(cos(angle), sin(angle));
    float blocked = 0.0;
    for (int i = 0; i < 8; ++i) {
        float jitter = fract(seed + float(i) * 0.618034);
        float horizon = 0.0;
        for (int j = 0; j < 7; ++j) {
            // Spend more samples close to the receiver, at fine joints.
            float t = (float(j) + jitter) / 7.0;
            ivec2 q = xy + ivec2(round(dir * (1.0 + reach * t * t)));
            if (any(lessThan(q, ivec2(0))) || any(greaterThanEqual(q, size))) continue;
            float depth = texelFetch(uGeometry, q, 0).w;
            if (depth == 0.0) continue;
            vec3 delta = positionAt(q, depth) - p;
            float d2 = dot(delta, delta);
            float falloff = max(0.0, 1.0 - d2 / (radius * radius));
            // Sine of elevation above the tangent plane. A small angular
            // bias rejects nearly coplanar neighbours on tessellated faces.
            float elevation = dot(center.xyz, delta) * inversesqrt(d2) - 0.07;
            horizon = max(horizon, elevation * falloff * falloff);
        }
        blocked += horizon;
        dir = 0.70710678 * vec2(dir.x - dir.y, dir.x + dir.y);
    }
    float ambient = min(0.78, blocked * (1.65 / 8.0));
    float shade = overhead(p, center.xyz, noise);
    frag = vec4(p, ambient + (1.0 - ambient) * shade);
}
"""

# Included in the mesh shader. Compare against the receiving plane rather
# than raw Z: a floor seen at a grazing angle should still filter smoothly.
SAMPLE = """
uniform sampler2D uOcclusion;
uniform vec4 uAOViewport;
uniform float uAOPixel;
float ambientVisibility(vec3 position, vec3 normal) {
    if (uAOPixel == 0.0 || uAlpha < 1.0) return 1.0;
    ivec2 size = textureSize(uOcclusion, 0);
    vec2 xy = (gl_FragCoord.xy - uAOViewport.xy) * uAOViewport.zw;
    float sum = 0.0, weight = 0.0;
    for (int y = -1; y <= 2; ++y) {
        for (int x = -1; x <= 2; ++x) {
            ivec2 q = ivec2(floor(xy - 0.5)) + ivec2(x, y);
            if (any(lessThan(q, ivec2(0))) || any(greaterThanEqual(q, size))) continue;
            vec4 tap = texelFetch(uOcclusion, q, 0);
            if (tap.z == 0.0) continue;
            vec2 offset = vec2(q) + 0.5 - xy;
            float gap = dot(tap.xyz - position, normal) * gl_FragCoord.w / uAOPixel;
            float w = exp2(-0.52 * dot(offset, offset) - 3.0 * gap * gap);
            sum += w * tap.w;
            weight += w;
        }
    }
    return 1.0 - sum / max(weight, 0.01);
}
"""


class Occlusion:
    """Reusable, single-sample targets for one viewport's GL context."""

    def __init__(self, geometry_prog, horizon_prog, height_prog, ground_prog):
        self.geometry_prog = geometry_prog
        self.horizon_prog = horizon_prog
        self.height_prog = height_prog
        self.ground_prog = ground_prog
        self.size = None
        self.shadow = None
        self.shadow_key = None

    def _resize(self, width, height):
        # Bound both storage and sample count on HiDPI screens and exports.
        scale = min(1.0, 1440 / max(width, height))
        size = tuple(max(1, round(d * scale)) for d in (width, height))
        if size != self.size:
            self.geometry = Framebuffer(*size, Framebuffer.Attachment.Depth,
                                        GL.GL_TEXTURE_2D, GL.GL_RGBA32F)
            self.result = Framebuffer(*size, Framebuffer.Attachment.NoAttachment,
                                      GL.GL_TEXTURE_2D, GL.GL_RGBA32F)
            if not (self.geometry.isValid() and self.result.isValid()):
                raise RuntimeError("OpenGL float framebuffer unavailable")
            self.size = size

    def _height_map(self, vp, casters, clips, draw_faces):
        """Top-down orthographic projection, independent of the current view."""
        # Translucent neighbours can change the order of opaque draws as
        # the camera moves. The tallest surface is independent of that order.
        key = (frozenset(gpu.mesh_key for _, gpu in casters),
               tuple(tuple(c) for c in clips))
        if key == self.shadow_key:
            GL.glBindTexture(GL.GL_TEXTURE_2D, self.shadow.texture())
            return
        bounds = np.array([obj.mesh.bounds() for obj, _ in casters], float)
        lo = bounds[:, 0].min(axis=0)
        hi = bounds[:, 1].max(axis=0)
        self.center = 0.5 * (lo + hi)
        # A cube keeps the units identical on all three axes. Leave a
        # border for the widest shadow kernel and for the ground mipmaps.
        self.side = 1.4 * max(float((hi - lo).max()), 1e-9)
        light = np.diag([2 / self.side, 2 / self.side, -2 / self.side, 1.0])
        light[:3, 3] = -light[:3, :3] @ self.center
        self.light = light
        if self.shadow is None:
            self.shadow = Framebuffer(512, 512, Framebuffer.Attachment.Depth,
                                      GL.GL_TEXTURE_2D, GL.GL_RG32F)
            if not self.shadow.isValid():
                raise RuntimeError("OpenGL shadow framebuffer unavailable")
        self.shadow.bind()
        GL.glViewport(0, 0, self.shadow.width(), self.shadow.height())
        GL.glClearBufferfv(GL.GL_COLOR, 0, np.zeros(4, np.float32))
        GL.glClear(GL.GL_DEPTH_BUFFER_BIT)
        vp._use(self.height_prog)
        GL.glUniform1f(vp._uloc(self.height_prog, "uGround"),
                       0.5 - self.center[2] / self.side)
        draw_faces(self.height_prog, light, casters)
        GL.glBindTexture(GL.GL_TEXTURE_2D, self.shadow.texture())
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MAG_FILTER, GL.GL_LINEAR)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MIN_FILTER,
                           GL.GL_LINEAR_MIPMAP_LINEAR)
        GL.glGenerateMipmap(GL.GL_TEXTURE_2D)
        self.shadow_key = key

    def render(self, vp, mvp, view, clips, casters, faces, draw_faces):
        """Restore the caller's target, which can be a scissored detail or
        an export FBO as well as the widget. The material pass reads unit
        1, the ground reads unit 2 and pictures keep unit 0.
        """
        viewport = GL.glGetIntegerv(GL.GL_VIEWPORT)
        draw = GL.glGetIntegerv(GL.GL_DRAW_FRAMEBUFFER_BINDING)
        read = GL.glGetIntegerv(GL.GL_READ_FRAMEBUFFER_BINDING)
        active = GL.glGetIntegerv(GL.GL_ACTIVE_TEXTURE)
        scissor = GL.glIsEnabled(GL.GL_SCISSOR_TEST)
        try:
            GL.glActiveTexture(GL.GL_TEXTURE1)
            x, y, width, height = map(int, viewport)
            self._resize(width, height)
            GL.glDisable(GL.GL_SCISSOR_TEST)
            GL.glDisable(GL.GL_BLEND)
            GL.glActiveTexture(GL.GL_TEXTURE2)
            self._height_map(vp, casters, clips, draw_faces)
            GL.glActiveTexture(GL.GL_TEXTURE1)
            GL.glViewport(0, 0, *self.size)
            self.geometry.bind()
            GL.glClearBufferfv(GL.GL_COLOR, 0, np.zeros(4, np.float32))
            GL.glClear(GL.GL_DEPTH_BUFFER_BIT)
            draw_faces(self.geometry_prog, mvp, faces, view)

            self.result.bind()
            GL.glDisable(GL.GL_DEPTH_TEST)
            for i in range(len(clips)):
                GL.glDisable(GL.GL_CLIP_DISTANCE0 + i)
            prog = self.horizon_prog
            vp._use(prog)
            GL.glBindTexture(GL.GL_TEXTURE_2D, self.geometry.texture())
            GL.glUniform1i(vp._uloc(prog, "uGeometry"), 1)
            GL.glUniform1i(vp._uloc(prog, "uHeight"), 2)
            # Compose in float64 so the eye and map origins cancel before
            # the cast, even for drawings far from the world origin.
            eye_to_world = np.linalg.inv(view)
            to_light = self.light @ eye_to_world
            to_light[:2] *= 0.5
            to_light[2] *= -0.5
            GL.glUniformMatrix4fv(vp._uloc(prog, "uToLight"), 1, GL.GL_TRUE,
                                  to_light.astype(np.float32))
            # The eyes of a stereo pair have off-axis projections.
            # Recover the projection from the actual camera for this draw.
            proj = mvp @ eye_to_world
            perspective = bool(proj[3, 2])
            offset = -proj[:2, 2] if perspective else proj[:2, 3]
            center = (1.0 + offset) * 0.5 * self.size
            pixel = 2.0 / (proj.diagonal()[:2] * self.size)
            GL.glUniform2f(vp._uloc(prog, "uPixel"), *pixel)
            GL.glUniform2f(vp._uloc(prog, "uCenter"), *center)
            GL.glUniform1i(vp._uloc(prog, "uPerspective"), int(perspective))
            GL.glBindVertexArray(vp._bg_vao)
            GL.glDrawArrays(GL.GL_TRIANGLE_STRIP, 0, 4)
            GL.glBindTexture(GL.GL_TEXTURE_2D, self.result.texture())
            vp._use(vp._mesh_prog)
            GL.glUniform1i(vp._uloc(vp._mesh_prog, "uOcclusion"), 1)
            GL.glUniform4f(vp._uloc(vp._mesh_prog, "uAOViewport"), x, y,
                           self.size[0] / width, self.size[1] / height)
            return pixel[1]
        finally:
            GL.glBindFramebuffer(GL.GL_DRAW_FRAMEBUFFER, draw)
            GL.glBindFramebuffer(GL.GL_READ_FRAMEBUFFER, read)
            GL.glViewport(*viewport)
            GL.glActiveTexture(active)
            GL.glEnable(GL.GL_DEPTH_TEST)
            GL.glEnable(GL.GL_BLEND)
            if scissor:
                GL.glEnable(GL.GL_SCISSOR_TEST)
            for i in range(len(clips)):
                GL.glEnable(GL.GL_CLIP_DISTANCE0 + i)
