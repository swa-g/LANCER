"""GLSL Lambert + shadow-map lighting for a Simulation's world root, rendered
into a Viewport3D. Reads state from a `sim.world.sim_world.SimWorld` (ground
size/position/color, sun direction) — this module owns everything that
requires a live GraphicsEngine (shaders, offscreen buffers, textures), which
is why it stays in gui/ rather than the Qt-free sim/ package (PLAN.md Phase 0
world split).

Moved byte-identical from the pre-split monolithic World — see
agent-files/AGENT-INSTRUCTIONS.md's "3D viewport" section for the full
dead-end trail (fixed-function lighting, Panda's built-in setShaderAuto() +
DirectionalLight.setShadowCaster()) before landing on this hand-rolled
shadow map. Don't re-attempt Panda's built-in shadow system here.
"""

from __future__ import annotations

from panda3d.core import (
    Vec3, Vec4, Point3, Texture, GraphicsPipe, WindowProperties, FrameBufferProperties,
    GraphicsOutput, OrthographicLens, Shader, RenderState, ShaderAttrib, BitMask32,
    CullFaceAttrib,
)

from sim.visuals.primitives import make_sphere

# ── Lambert + shadow-map lighting shader (GLSL 1.50 core) ─────────────────────
_LIT_VERT = """
#version 150
uniform mat4 p3d_ModelViewProjectionMatrix;
uniform mat4 p3d_ModelMatrix;
uniform vec3 u_light_pos;
uniform vec3 u_light_right;
uniform vec3 u_light_up;
uniform vec3 u_light_fwd;
uniform float u_light_halfsize;
uniform float u_light_near;
uniform float u_light_far;
in vec4 p3d_Vertex;
in vec3 p3d_Normal;
in vec4 p3d_Color;
out vec3 v_normal;
out vec4 v_color;
out vec3 v_light_ndc;   // shadow-map lookup coords: xy in [0,1] texture space, z in [0,1] depth
void main() {
    gl_Position = p3d_ModelViewProjectionMatrix * p3d_Vertex;
    vec3 world_pos = (p3d_ModelMatrix * p3d_Vertex).xyz;
    v_normal = normalize(mat3(p3d_ModelMatrix) * p3d_Normal);
    v_color = p3d_Color;

    vec3 rel = world_pos - u_light_pos;
    float lx = dot(rel, u_light_right) / u_light_halfsize;
    float ly = dot(rel, u_light_up) / u_light_halfsize;
    float ld = dot(rel, u_light_fwd);
    float lz = (ld - u_light_near) / (u_light_far - u_light_near);
    v_light_ndc = vec3(lx * 0.5 + 0.5, ly * 0.5 + 0.5, lz);
}
"""

_LIT_FRAG = """
#version 150
uniform vec3 u_sun_dir;     // surface → sun, world space, normalized
uniform vec3 u_sun_color;
uniform vec3 u_ambient;
uniform sampler2D u_shadow_map;
uniform float u_shadow_bias;
uniform float u_shadows_enabled;   // 0.0 or 1.0 — toggled by set_shadows_enabled()
in vec3 v_normal;
in vec4 v_color;
in vec3 v_light_ndc;
out vec4 p3d_FragColor;
void main() {
    float ndl = max(dot(normalize(v_normal), u_sun_dir), 0.0);

    float shadow = 1.0;
    vec3 sc = v_light_ndc;
    // Only shadow-test surfaces that actually face the light (ndl > 0). Back-
    // facing pixels are already dark from the ndl term, so testing them just
    // adds self-shadow acne. Slope-scaled bias grows as the surface grazes the
    // light (ndl → 0), killing the acne that blotched the sphere's terminator.
    if (u_shadows_enabled > 0.5 && ndl > 0.0 &&
        sc.x >= 0.0 && sc.x <= 1.0 && sc.y >= 0.0 && sc.y <= 1.0 && sc.z <= 1.0) {
        // SQUARED slope falloff: bias stays small for surfaces facing the light
        // (the ground where an object rests — so its cast shadow stays ATTACHED
        // to the contact point, no peter-panning gap), and only ramps up steeply
        // at the grazing terminator (ndl→0) where self-shadow acne forms.
        float slope = 1.0 - ndl;
        float bias = u_shadow_bias * (1.0 + 12.0 * slope * slope);
        // 5x5 PCF: average 25 depth comparisons for smooth, anti-aliased shadow
        // edges (25 gradations hide the shadow-map's texel stair-stepping) and to
        // fill isolated single-texel light leaks / holes.
        vec2 texel = 1.0 / vec2(textureSize(u_shadow_map, 0));
        float lit_count = 0.0;
        for (int dy = -2; dy <= 2; dy++) {
            for (int dx = -2; dx <= 2; dx++) {
                float closest = texture(u_shadow_map, sc.xy + vec2(dx, dy) * texel).r;
                lit_count += (sc.z - bias > closest) ? 0.0 : 1.0;
            }
        }
        shadow = lit_count / 25.0;
    }

    vec3 lit = v_color.rgb * (u_ambient + u_sun_color * ndl * shadow);
    p3d_FragColor = vec4(lit, v_color.a);
}
"""

# ── Shadow pass: trivial depth-only shader (must NOT be the Lambert shader
# above — that samples u_shadow_map, which would be simultaneously bound as
# this camera's own render target, a feedback loop that corrupts the depth).
_DEPTH_VERT = """
#version 150
uniform mat4 p3d_ModelViewProjectionMatrix;
in vec4 p3d_Vertex;
void main() { gl_Position = p3d_ModelViewProjectionMatrix * p3d_Vertex; }
"""
_DEPTH_FRAG = """
#version 150
out vec4 p3d_FragColor;
void main() { p3d_FragColor = vec4(1.0); }
"""

_AMBIENT = (0.35, 0.35, 0.40)
_SHADOW_TAG_KEY = "ShadowPass"
# Dedicated draw-mask bit for the shadow pass. The shadow camera renders ONLY
# this bit, so nodes with it cleared (the sun marker sphere) never cast — while
# the main viewport camera (all-bits mask) still shows them normally.
_SHADOW_CASTER_MASK = BitMask32.bit(1)

_SKY_COLOR = (64 / 255, 144 / 255, 224 / 255)

_SUN_COLOR      = (1.0, 0.98, 0.92)   # constant full daytime sun (no altitude fade)
_SUN_SPHERE_R   = 3.0     # radius of the "show sun" marker sphere
_SUN_SPHERE_D   = 90.0    # how far out along the sun direction to place the marker
_SUN_SPHERE_COL = (1.0, 0.92, 0.55, 1.0)

_SHADOW_MAP_SIZE   = 4096    # higher res → smaller texels → sharper, less-jagged shadow edges
_SHADOW_DISTANCE   = 200.0   # how far the shadow camera sits from the ground center along the sun direction
_SHADOW_XY_MARGIN  = 4.0     # small film padding beyond the ground footprint (TIGHT → sharp shadows)
_SHADOW_DEPTH_MARGIN = 45.0  # near/far padding (must clear tall objects + tilted-sun depth spread)
_SHADOW_BIAS       = 0.0006   # small — first-depth storage + ndl-gated slope bias prevent acne


class WorldView:
    """Attaches shader/shadow-map rendering to a SimWorld's root, inside one
    Viewport3D's scene, and owns the view-only bits (sky color, sun-marker
    sphere, ocean/grid-slab toggle) that aren't physics state."""

    def __init__(self, viewport, sim_world):
        self._vp = viewport
        self._sim_world = sim_world
        self._scene = viewport.scene
        self._root = sim_world.root

        # Own all lighting so the sun's shadows aren't washed out by the
        # viewport's default fill lights.
        viewport.disable_default_lights()
        self._root.reparentTo(self._scene)

        # ── Lighting shader ──────────────────────────────────────────────
        self._lit_shader = Shader.make(Shader.SL_GLSL, _LIT_VERT, _LIT_FRAG)
        self._root.setShader(self._lit_shader)
        self._root.setShaderInput("u_ambient", _AMBIENT)
        self._root.setShaderInput("u_sun_dir", Vec3(0, 0, 1))
        self._root.setShaderInput("u_sun_color", Vec3(0, 0, 0))
        self._root.setShaderInput("u_shadow_bias", _SHADOW_BIAS)
        self._root.setShaderInput("u_shadows_enabled", 1.0)

        # ── Shadow map: a second offscreen camera rendering scene depth from
        # the sun's point of view. `_root` is tagged ONCE so any content added
        # under it later automatically becomes a shadow caster, with no extra
        # per-object wiring.
        self._shadow_tex = Texture("world_shadow_depth")
        self._shadow_tex.setFormat(Texture.F_depth_component)
        fbprops = FrameBufferProperties()
        fbprops.setDepthBits(24)
        base = viewport.base
        self._shadow_buf = base.graphicsEngine.makeOutput(
            base.pipe, "world_shadow_buf", -100, fbprops,
            WindowProperties.size(_SHADOW_MAP_SIZE, _SHADOW_MAP_SIZE),
            GraphicsPipe.BFRefuseWindow, base.win.getGsg(), base.win)
        self._shadow_buf.addRenderTexture(
            self._shadow_tex, GraphicsOutput.RTMBindOrCopy, GraphicsOutput.RTPDepth)
        viewport.add_auxiliary_buffer(self._shadow_buf)   # gated by viewport visibility, like the main buffer

        self._shadow_lens = OrthographicLens()
        self._shadow_cam = base.makeCamera(self._shadow_buf)
        self._shadow_cam.reparentTo(self._scene)
        self._shadow_cam.node().setLens(self._shadow_lens)
        # Render ONLY the world content into the depth map — not the scene's
        # axes/grid (which live outside world_root and were casting stray
        # shadows). The caster mask further lets us exclude the sun marker.
        self._shadow_cam.node().setScene(self._root)
        self._shadow_cam.node().setCameraMask(_SHADOW_CASTER_MASK)

        # FIRST-depth shadow mapping: render both faces (MCullNone) so the depth
        # map stores each caster's NEAR (front, closest-to-light) surface. That
        # puts the cast shadow right at the object's ground CONTACT — no peter-
        # panning gap. Acne is instead prevented downstream in the Lambert
        # shader by the ndl>0 gate + squared slope-scaled bias.
        depth_shader = Shader.make(Shader.SL_GLSL, _DEPTH_VERT, _DEPTH_FRAG)
        depth_state = RenderState.make(
            ShaderAttrib.make(depth_shader),
            CullFaceAttrib.make(CullFaceAttrib.MCullNone),
            10,
        )
        self._shadow_cam.node().setTagStateKey(_SHADOW_TAG_KEY)
        self._shadow_cam.node().setTagState("caster", depth_state)
        self._root.setTag(_SHADOW_TAG_KEY, "caster")

        self._root.setShaderInput("u_shadow_map", self._shadow_tex)

        # ── View-only state (not physics) ────────────────────────────────
        self.shadows_enabled = True
        self.show_sun = False
        self.sky_color = _SKY_COLOR
        self.sky_enabled = True
        self.ocean_enabled = True
        self.ocean_color = (8 / 255, 16 / 255, 32 / 255)

        # "Show sun" marker sphere — an unlit bright ball at the sun's position.
        self._sun_sphere = make_sphere(_SUN_SPHERE_R, 20, 12, _SUN_SPHERE_COL)
        self._sun_sphere.reparentTo(self._root)
        self._sun_sphere.setShaderOff(1)
        self._sun_sphere.setLightOff(1)
        self._sun_sphere.hide(_SHADOW_CASTER_MASK)   # never a shadow caster (it sits between sun and ground)
        # Toggle main-view visibility via stash/unstash (not show()/hide(), which
        # would re-enable the shadow-caster bit cleared above).
        self._sun_sphere.stash()

        self.set_sky_enabled(True)
        self.set_ocean_enabled(True)
        self.set_ocean_color(self.ocean_color)
        self.sync()

    # ── Sync from SimWorld state ─────────────────────────────────────────

    def sync(self) -> None:
        """Re-pull ground/sun state from the SimWorld and refresh every
        rendering-side dependency (shadow frustum, sun marker, sun-color
        shader input). Called by the World facade after any SimWorld
        mutation (ground/sun changes) — not on every physics tick."""
        self._update_sun_shader()
        self._update_shadow_frustum()
        self._refresh_sun_sphere()

    def _update_sun_shader(self) -> None:
        col = _SUN_COLOR if self._sim_world.sun_enabled else (0.0, 0.0, 0.0)
        self._root.setShaderInput("u_sun_dir", self._sim_world.sun_dir)
        self._root.setShaderInput("u_sun_color", Vec3(*col))

    def _update_shadow_frustum(self) -> None:
        """Re-point the shadow camera along the current sun direction, sized
        to cover the current ground footprint, and feed the resulting
        right/up/forward light-space basis to the Lambert shader."""
        g = self._sim_world.ground
        cx, cy = g["cx"], g["cy"]
        d = self._sim_world.sun_dir

        span = (g["radius"] * 2.0) + 2.0 * _SHADOW_XY_MARGIN
        self._shadow_lens.setFilmSize(span, span)
        depth_half = g["radius"] + _SHADOW_DEPTH_MARGIN
        near = max(_SHADOW_DISTANCE - depth_half, 0.1)
        far = _SHADOW_DISTANCE + depth_half
        self._shadow_lens.setNearFar(near, far)

        self._shadow_cam.setPos(cx + d.x * _SHADOW_DISTANCE,
                                cy + d.y * _SHADOW_DISTANCE,
                                d.z * _SHADOW_DISTANCE)
        # Guard the lookAt() up-hint against the gimbal case (sun near-vertical).
        up_hint = Vec3(0, 1, 0) if abs(d.z) > 0.999 else Vec3(0, 0, 1)
        self._shadow_cam.lookAt(Point3(cx, cy, 0), up_hint)

        light_pos   = self._shadow_cam.getPos(self._scene)
        light_right = self._scene.getRelativeVector(self._shadow_cam, Vec3(1, 0, 0))
        light_up    = self._scene.getRelativeVector(self._shadow_cam, Vec3(0, 0, 1))
        light_fwd   = self._scene.getRelativeVector(self._shadow_cam, Vec3(0, 1, 0))
        light_right.normalize()
        light_up.normalize()
        light_fwd.normalize()

        self._root.setShaderInput("u_light_pos", light_pos)
        self._root.setShaderInput("u_light_right", light_right)
        self._root.setShaderInput("u_light_up", light_up)
        self._root.setShaderInput("u_light_fwd", light_fwd)
        self._root.setShaderInput("u_light_halfsize", span / 2.0)
        self._root.setShaderInput("u_light_near", near)
        self._root.setShaderInput("u_light_far", far)

    def _refresh_sun_sphere(self) -> None:
        """Show/place the sun marker sphere along the current sun direction."""
        if self.show_sun and self._sim_world.sun_enabled:
            g = self._sim_world.ground
            d = self._sim_world.sun_dir
            self._sun_sphere.setPos(g["cx"] + d.x * _SUN_SPHERE_D,
                                    g["cy"] + d.y * _SUN_SPHERE_D,
                                    d.z * _SUN_SPHERE_D)
            if self._sun_sphere.isStashed():
                self._sun_sphere.unstash()
        elif not self._sun_sphere.isStashed():
            self._sun_sphere.stash()

    # ── View-only toggles ────────────────────────────────────────────────

    def set_show_sun(self, on: bool) -> None:
        self.show_sun = bool(on)
        self._refresh_sun_sphere()

    def set_shadows_enabled(self, on: bool) -> None:
        self.shadows_enabled = bool(on)
        self._root.setShaderInput("u_shadows_enabled", 1.0 if self.shadows_enabled else 0.0)

    def set_sky_enabled(self, on: bool) -> None:
        self.sky_enabled = bool(on)
        if self.sky_enabled:
            self._vp.set_clear_color(*self.sky_color)
        else:
            self._vp.reset_clear_color()

    def set_sky_color(self, rgb) -> None:
        self.sky_color = tuple(rgb)
        if self.sky_enabled:
            self._vp.set_clear_color(*self.sky_color)

    def set_ocean_enabled(self, on: bool) -> None:
        self.ocean_enabled = bool(on)
        if hasattr(self._vp, "grid_planes") and self._vp.grid_planes:
            self._vp.grid_planes.set_floor_slab_enabled(self.ocean_enabled)

    def set_ocean_color(self, rgb) -> None:
        self.ocean_color = tuple(rgb)
        if hasattr(self._vp, "grid_planes") and self._vp.grid_planes:
            self._vp.grid_planes.set_floor_slab_color(Vec4(*self.ocean_color, 1.0))
