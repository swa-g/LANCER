"""Blender-style adaptive floor grid.

One flat card per plane (only the plane relevant to the current view is shown):
- Perspective / Top  -> ground plane (XY)
- Front / Back       -> XZ plane
- Left / Right       -> YZ plane

Rendering technique (the "infinite grid" shader, the same idea Blender uses):
the card is a single large quad; the fragment shader reconstructs the world
position of each fragment and draws antialiased grid lines analytically with
`fwidth`, so lines stay a constant ~1px wide at any zoom. Three line spacings
are drawn at once — a fading `minor` decade plus two solid coarser decades —
and which physical spacing each represents is chosen ONCE PER FRAME on the CPU
from the camera distance (see update_camera). Per-frame LOD (not per-fragment
derivative decisions) is what keeps it flicker-free. A distance falloff fades
the grid out toward the horizon so the finite card reads as infinite.

Axis lines themselves are drawn separately (axes.py) as thick coloured lines;
this grid only draws the neutral-grey lattice, matching Blender's look.
"""

from __future__ import annotations

import math

from panda3d.core import CardMaker, Shader, Vec3, Vec4, NodePath, TransparencyAttrib
from gui.viewport3d.primitives import make_cuboid

_XY_EXTENT = 1000.0            # ground plane: ±1km in X and Y
_HORIZ_EXTENT = 1000.0         # vertical planes: ±1km horizontally
_VERT_EXTENT = 100.0           # vertical planes: ±100m along Z

# Reference camera distance mapping to a "baseline" grid density. At this
# distance the minor decade sits mid-fade; matches OrbitCamera default (15).
_REFERENCE_DISTANCE = 15.0
_DENSITY_FACTOR = 4.0          # larger -> coarser lines at a given distance

# plane id -> (which two world components form the in-plane coords)
_PLANE_XY = 0
_PLANE_XZ = 1
_PLANE_YZ = 2


def format_spacing(v: float) -> str:
    """Human-readable metric length for a grid spacing (powers of 10):
    0.001->'1 mm', 0.1->'10 cm', 1->'1 m', 100->'100 m', 1000->'1 km'."""
    if v >= 1000.0:
        s, unit = v / 1000.0, "km"
    elif v >= 1.0:
        s, unit = v, "m"
    elif v >= 0.01:
        s, unit = v * 100.0, "cm"
    else:
        s, unit = v * 1000.0, "mm"
    if abs(s - round(s)) < 1e-6:
        return f"{int(round(s))} {unit}"
    return f"{s:g} {unit}"

_VERT = """
#version 150
in vec4 p3d_Vertex;
uniform mat4 p3d_ModelViewProjectionMatrix;
uniform mat4 p3d_ModelMatrix;
out vec3 worldPos;
void main() {
    worldPos = (p3d_ModelMatrix * p3d_Vertex).xyz;
    gl_Position = p3d_ModelViewProjectionMatrix * p3d_Vertex;
}
"""

_FRAG = """
#version 150
in vec3 worldPos;
out vec4 fragColor;

uniform int   u_plane;        // 0=XY, 1=XZ, 2=YZ
uniform float u_cell;         // minor decade spacing (metres, power of 10)
uniform float u_fadeMinor;    // 0..1 opacity of the fading minor decade
uniform vec2  u_camIn;        // camera position projected into plane coords
uniform float u_fadeStart;    // distance where horizon falloff begins
uniform float u_fadeEnd;      // distance where grid has fully faded

uniform vec3  u_minorColor;
uniform vec3  u_majorColor;

// Antialiased coverage of the nearest grid line for a given spacing.
// `fwidth` here only smooths one KNOWN spacing's edge (a safe, standard use);
// it never decides which spacing to draw — that is a per-frame CPU uniform.
float lineCoverage(vec2 coord, float spacing) {
    vec2 c = coord / spacing;
    vec2 d = fwidth(c);
    vec2 g = abs(fract(c - 0.5) - 0.5) / max(d, vec2(1e-6));
    float line = min(g.x, g.y);
    return 1.0 - clamp(line, 0.0, 1.0);
}

void main() {
    vec2 p;
    if (u_plane == 0)      p = worldPos.xy;
    else if (u_plane == 1) p = worldPos.xz;
    else                   p = worldPos.yz;

    float minorL = lineCoverage(p, u_cell)          * u_fadeMinor;
    float majorL = lineCoverage(p, u_cell * 10.0);
    float superL = lineCoverage(p, u_cell * 100.0);

    // Coarser decades dominate (thicker/brighter), minor fills between them.
    float coarse = max(majorL, superL);
    float alpha  = max(minorL, coarse);
    vec3  col    = mix(u_minorColor, u_majorColor, clamp(coarse, 0.0, 1.0));

    // Horizon falloff: fade with distance from the camera within the plane.
    float dist = length(p - u_camIn);
    float fade = 1.0 - clamp((dist - u_fadeStart) / max(u_fadeEnd - u_fadeStart, 1e-3), 0.0, 1.0);
    alpha *= fade;

    if (alpha <= 0.002) discard;
    fragColor = vec4(col, alpha);
}
"""

_SLAB_VERT = """
#version 150
in vec4 p3d_Vertex;
uniform mat4 p3d_ModelViewProjectionMatrix;
uniform mat4 p3d_ModelMatrix;
out vec3 worldPos;
void main() {
    worldPos = (p3d_ModelMatrix * p3d_Vertex).xyz;
    gl_Position = p3d_ModelViewProjectionMatrix * p3d_Vertex;
}
"""

_SLAB_FRAG = """
#version 150
in vec3 worldPos;
out vec4 fragColor;
uniform vec2 u_camIn;
uniform float u_fadeStart;
uniform float u_fadeEnd;
uniform vec4 u_color;
void main() {
    float dist = length(worldPos.xy - u_camIn);
    float fade = 1.0 - clamp((dist - u_fadeStart) / max(u_fadeEnd - u_fadeStart, 1e-3), 0.0, 1.0);
    if (fade <= 0.002) discard;
    fragColor = vec4(u_color.rgb, u_color.a * fade);
}
"""


class GridPlanes:
    """Holds the three plane cards and the shared adaptive-grid shader.
    Only the plane matching the current view is shown at a time."""

    def __init__(self, render: NodePath):
        self._shader = Shader.make(Shader.SL_GLSL, _VERT, _FRAG)
        self._planes = {}
        self._current = "persp"
        self.minor_cell = 1.0   # current minor decade spacing (m); updated per frame

        self._make_plane("xy", _PLANE_XY, _XY_EXTENT, _XY_EXTENT, render)
        self._make_plane("xz", _PLANE_XZ, _HORIZ_EXTENT, _VERT_EXTENT, render)
        self._make_plane("yz", _PLANE_YZ, _HORIZ_EXTENT, _VERT_EXTENT, render)

        # Create a solid fading floor slab below the XY grid
        self._floor_slab = make_cuboid(_XY_EXTENT * 2.0, _XY_EXTENT * 2.0, 0.01, (1.0, 1.0, 1.0, 1.0))
        self._floor_slab.reparentTo(render)
        self._floor_slab.setPos(0.0, 0.0, -0.006)
        self._slab_shader = Shader.make(Shader.SL_GLSL, _SLAB_VERT, _SLAB_FRAG)
        self._floor_slab.setShader(self._slab_shader)
        self._floor_slab.setShaderInput("u_color", Vec4(0.05, 0.06, 0.09, 1.0))
        self._floor_slab.setShaderInput("u_camIn", 0.0, 0.0)
        self._floor_slab.setShaderInput("u_fadeStart", 100.0)
        self._floor_slab.setShaderInput("u_fadeEnd", 400.0)
        self._floor_slab.setTransparency(TransparencyAttrib.MAlpha)
        self._floor_slab.setBin("transparent", 9)  # Render slightly before grid lines
        self._floor_slab.setDepthWrite(False)
        self._floor_slab.setLightOff()              # Disable light interactions
        self._floor_slab.setTwoSided(True)
        self._floor_slab_enabled = True

        self.set_view_plane("persp")

    def _make_plane(self, key: str, plane_id: int, ext_a: float, ext_b: float,
                    render: NodePath) -> None:
        cm = CardMaker("grid_" + key)
        # CardMaker builds in the XZ plane by default (x horizontal, z vertical).
        cm.setFrame(-ext_a, ext_a, -ext_b, ext_b)
        np = render.attachNewNode(cm.generate())

        # Orient each card so its surface lies in the target world plane.
        if plane_id == _PLANE_XY:      # ground: rotate XZ card down onto XY
            np.setP(-90)
        elif plane_id == _PLANE_YZ:    # rotate about Z so horizontal axis -> Y
            np.setH(90)
        # XZ needs no rotation (CardMaker is already XZ).

        np.setShader(self._shader)
        np.setShaderInput("u_plane", plane_id)
        np.setShaderInput("u_minorColor", Vec3(0.26, 0.26, 0.28))
        np.setShaderInput("u_majorColor", Vec3(0.42, 0.42, 0.45))
        # Defaults so the very first frame (rendered before the first
        # update_camera call) has every per-frame uniform present.
        np.setShaderInput("u_cell", 1.0)
        np.setShaderInput("u_fadeMinor", 0.5)
        np.setShaderInput("u_camIn", 0.0, 0.0)
        np.setShaderInput("u_fadeStart", 100.0)
        np.setShaderInput("u_fadeEnd", 400.0)
        np.setTransparency(TransparencyAttrib.MAlpha)
        np.setBin("transparent", 10)
        np.setDepthWrite(False)      # transparent overlay; axes drawn on top
        np.setDepthOffset(1)
        np.setLightOff()
        np.setTwoSided(True)
        np.hide()
        self._planes[key] = np

    def set_view_plane(self, view: str) -> None:
        """Show the grid plane appropriate to the active camera view."""
        self._current = view
        if view in ("front", "back"):
            active = "xz"
        elif view in ("left", "right"):
            active = "yz"
        else:                        # persp, top, user views
            active = "xy"
        for key, np in self._planes.items():
            (np.show() if key == active else np.hide())
        if hasattr(self, "_floor_slab") and self._floor_slab:
            if active == "xy" and getattr(self, "_floor_slab_enabled", True):
                self._floor_slab.show()
            else:
                self._floor_slab.hide()
        self._active_key = active

    def update_camera(self, cam, scene, distance: float) -> None:
        """Per-frame: pick the grid decade + fades from the camera distance,
        and set the horizon falloff distances. `cam`/`scene` are this
        viewport's camera NodePath and render root. Called every frame."""
        # Choose the minor decade: cell = 10^floor(log10(distance / F)).
        # As you zoom in (distance shrinks) finer decades appear; the minor
        # decade fades OUT across its decade so the transition to the next
        # coarser decade is seamless (verified continuous in CLAUDE.md notes).
        s = max(distance, 1e-3) / _DENSITY_FACTOR
        l = math.log10(s)
        e = math.floor(l)
        frac = l - e                        # 0..1 within the decade
        cell = 10.0 ** e
        fade_minor = 1.0 - frac             # full right after a decade boundary
        self.minor_cell = cell              # for the corner scale readout

        np = self._planes[self._active_key]
        np.setShaderInput("u_cell", float(cell))
        np.setShaderInput("u_fadeMinor", float(fade_minor))

        # Camera position projected into the active plane's 2D coords, so the
        # falloff is measured from directly under the camera.
        cam_pos = cam.getPos(scene)
        if self._active_key == "xy":
            cam_in = (cam_pos.x, cam_pos.y)
        elif self._active_key == "xz":
            cam_in = (cam_pos.x, cam_pos.z)
        else:
            cam_in = (cam_pos.y, cam_pos.z)
        np.setShaderInput("u_camIn", cam_in[0], cam_in[1])

        # Horizon falloff scales with zoom so more grid shows when zoomed out,
        # clamped to the card's real extent so it never fades past the edge.
        extent = _XY_EXTENT if self._active_key == "xy" else _HORIZ_EXTENT
        fade_end = min(distance * 25.0, extent * 0.98)
        fade_start = fade_end * 0.25
        np.setShaderInput("u_fadeStart", float(fade_start))
        np.setShaderInput("u_fadeEnd", float(fade_end))

        if self._active_key == "xy" and hasattr(self, "_floor_slab") and self._floor_slab:
            self._floor_slab.setShaderInput("u_camIn", cam_in[0], cam_in[1])
            self._floor_slab.setShaderInput("u_fadeStart", float(fade_start))
            self._floor_slab.setShaderInput("u_fadeEnd", float(fade_end))

    def set_floor_slab_enabled(self, on: bool) -> None:
        self._floor_slab_enabled = bool(on)
        if self._floor_slab:
            if self._floor_slab_enabled and self._active_key == "xy":
                self._floor_slab.show()
            else:
                self._floor_slab.hide()

    def set_floor_slab_color(self, color: Vec4) -> None:
        if self._floor_slab:
            self._floor_slab.setShaderInput("u_color", color)
