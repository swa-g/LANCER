"""Procedural placeholder solids (box, UV sphere, cylinder, cone, pyramid)
built with GeomVertexData.

Moved verbatim from gui/viewport3d/primitives.py (PLAN.md Phase 0) — this
module was already Qt-free (only panda3d.core + math), so it belongs in the
sim/ package: BulletRigidBodyNode is itself a PandaNode, so this geometry can
be built and attached under a Simulation's root with no GraphicsEngine at all
(the physics-only training fast path). gui/viewport3d/primitives.py is now a
re-export shim.
"""

from __future__ import annotations

import math

from panda3d.core import (
    Geom, GeomNode, GeomTriangles, GeomVertexData, GeomVertexFormat,
    GeomVertexWriter, LineSegs, NodePath, Vec3, Vec4,
)


def _finish(vdata: GeomVertexData, tris: GeomTriangles, name: str) -> NodePath:
    geom = Geom(vdata)
    geom.addPrimitive(tris)
    node = GeomNode(name)
    node.addGeom(geom)
    return NodePath(node)


def make_box(size: float = 1.0, color=(0.55, 0.62, 0.85, 1.0)) -> NodePath:
    """Axis-aligned cube centered at the origin, edge length `size`."""
    h = size / 2.0
    col = Vec4(*color)
    fmt = GeomVertexFormat.getV3n3c4()
    vdata = GeomVertexData("box", fmt, Geom.UHStatic)
    vw = GeomVertexWriter(vdata, "vertex")
    nw = GeomVertexWriter(vdata, "normal")
    cw = GeomVertexWriter(vdata, "color")
    tris = GeomTriangles(Geom.UHStatic)

    # (normal, four corners CCW) per face
    faces = [
        (Vec3( 0,  0,  1), [(-h, -h, h), (h, -h, h), (h, h, h), (-h, h, h)]),
        (Vec3( 0,  0, -1), [(-h, h, -h), (h, h, -h), (h, -h, -h), (-h, -h, -h)]),
        (Vec3( 0,  1,  0), [(-h, h, -h), (-h, h, h), (h, h, h), (h, h, -h)]),
        (Vec3( 0, -1,  0), [(h, -h, -h), (h, -h, h), (-h, -h, h), (-h, -h, -h)]),
        (Vec3( 1,  0,  0), [(h, -h, -h), (h, h, -h), (h, h, h), (h, -h, h)]),
        (Vec3(-1,  0,  0), [(-h, -h, h), (-h, h, h), (-h, h, -h), (-h, -h, -h)]),
    ]
    i = 0
    for normal, corners in faces:
        for c in corners:
            vw.addData3(*c)
            nw.addData3(normal)
            cw.addData4(col)
        tris.addVertices(i, i + 1, i + 2)
        tris.addVertices(i, i + 2, i + 3)
        i += 4

    return _finish(vdata, tris, "box")


def make_cuboid(lx: float, ly: float, lz: float,
                color=(0.55, 0.62, 0.85, 1.0)) -> NodePath:
    """Axis-aligned box centered at the origin, dimensions lx × ly × lz.

    Like make_box but with independent side lengths — used for the ground slab
    (100 × 100 × 1 by default). Real per-side geometry (not a scaled unit cube)
    so lighting normals stay unit-length and shadows read correctly.
    """
    hx, hy, hz = lx / 2.0, ly / 2.0, lz / 2.0
    col = Vec4(*color)
    fmt = GeomVertexFormat.getV3n3c4()
    vdata = GeomVertexData("cuboid", fmt, Geom.UHStatic)
    vw = GeomVertexWriter(vdata, "vertex")
    nw = GeomVertexWriter(vdata, "normal")
    cw = GeomVertexWriter(vdata, "color")
    tris = GeomTriangles(Geom.UHStatic)

    faces = [
        (Vec3( 0,  0,  1), [(-hx, -hy, hz), (hx, -hy, hz), (hx, hy, hz), (-hx, hy, hz)]),
        (Vec3( 0,  0, -1), [(-hx, hy, -hz), (hx, hy, -hz), (hx, -hy, -hz), (-hx, -hy, -hz)]),
        (Vec3( 0,  1,  0), [(-hx, hy, -hz), (-hx, hy, hz), (hx, hy, hz), (hx, hy, -hz)]),
        (Vec3( 0, -1,  0), [(hx, -hy, -hz), (hx, -hy, hz), (-hx, -hy, hz), (-hx, -hy, -hz)]),
        (Vec3( 1,  0,  0), [(hx, -hy, -hz), (hx, hy, -hz), (hx, hy, hz), (hx, -hy, hz)]),
        (Vec3(-1,  0,  0), [(-hx, -hy, hz), (-hx, hy, hz), (-hx, hy, -hz), (-hx, -hy, -hz)]),
    ]
    i = 0
    for normal, corners in faces:
        for c in corners:
            vw.addData3(*c)
            nw.addData3(normal)
            cw.addData4(col)
        tris.addVertices(i, i + 1, i + 2)
        tris.addVertices(i, i + 2, i + 3)
        i += 4

    return _finish(vdata, tris, "cuboid")


def make_wireframe_box(lx: float, ly: float, lz: float,
                       color=(0.1, 1.0, 0.1, 1.0), thickness: float = 2.0) -> NodePath:
    """A box drawn as 12 flat edge lines (via LineSegs, same technique
    axes.py already uses for the origin axes), centered at the origin,
    dimensions lx x ly x lz — a debug/gizmo overlay, not a solid. Used to
    visualize a Bullet collision shape's real extents (see
    sim/vehicles/wheeled.py::WheeledActor.set_debug_visual)."""
    hx, hy, hz = lx / 2.0, ly / 2.0, lz / 2.0
    corners = [
        (-hx, -hy, -hz), (hx, -hy, -hz), (hx, hy, -hz), (-hx, hy, -hz),
        (-hx, -hy, hz), (hx, -hy, hz), (hx, hy, hz), (-hx, hy, hz),
    ]
    edges = [(0, 1), (1, 2), (2, 3), (3, 0), (4, 5), (5, 6), (6, 7), (7, 4), (0, 4), (1, 5), (2, 6), (3, 7)]
    ls = LineSegs("wireframe_box")
    ls.setColor(*color)
    ls.setThickness(thickness)
    for a, b in edges:
        ls.moveTo(*corners[a])
        ls.drawTo(*corners[b])
    return NodePath(ls.create())


def make_skid_mark(p0: Vec3, p1: Vec3, width: float = 0.15,
                    color=(0.05, 0.05, 0.05, 0.55)) -> NodePath:
    """A single flat, semi-transparent dark quad between two ground-contact
    points — one segment of a tyre skid-mark trail (see
    sim/vehicles/wheeled.py::WheeledActor._update_skid_marks). Width runs
    perpendicular to the p0->p1 direction in the XY plane (ground-flat);
    degenerates to a zero-size quad (harmless, just invisible) if p0==p1."""
    along = p1 - p0
    if along.length() < 1e-6:
        along = Vec3(0, 0.001, 0)
    across = Vec3(-along.y, along.x, 0)
    if across.length() > 1e-9:
        across.normalize()
    half = across * (width / 2.0)
    return make_quad(p0 - half, p1 - half, p1 + half, p0 + half, color)


def make_sphere(radius: float = 1.0, segs: int = 32, rings: int = 16,
                color=(0.85, 0.6, 0.5, 1.0)) -> NodePath:
    """UV sphere centered at the origin."""
    col = Vec4(*color)
    fmt = GeomVertexFormat.getV3n3c4()
    vdata = GeomVertexData("sphere", fmt, Geom.UHStatic)
    vw = GeomVertexWriter(vdata, "vertex")
    nw = GeomVertexWriter(vdata, "normal")
    cw = GeomVertexWriter(vdata, "color")
    tris = GeomTriangles(Geom.UHStatic)

    # (rings+1) latitude bands × (segs+1) longitude columns grid of vertices.
    for i in range(rings + 1):
        lat = math.pi * (i / rings - 0.5)      # -pi/2 .. +pi/2
        z, cr = math.sin(lat), math.cos(lat)
        for j in range(segs + 1):
            lon = 2.0 * math.pi * j / segs
            n = Vec3(cr * math.cos(lon), cr * math.sin(lon), z)
            vw.addData3(n * radius)
            nw.addData3(n)
            cw.addData4(col)

    stride = segs + 1
    for i in range(rings):
        for j in range(segs):
            a = i * stride + j
            b = a + stride
            tris.addVertices(a, b, a + 1)
            tris.addVertices(a + 1, b, b + 1)

    return _finish(vdata, tris, "sphere")


def make_cylinder(radius: float = 1.0, height: float = 2.0, segs: int = 24,
                  color=(0.6, 0.7, 0.85, 1.0)) -> NodePath:
    """Cylinder along +Z, centered at the origin (z spans −h/2 .. +h/2)."""
    hz = height / 2.0
    col = Vec4(*color)
    fmt = GeomVertexFormat.getV3n3c4()
    vdata = GeomVertexData("cylinder", fmt, Geom.UHStatic)
    vw = GeomVertexWriter(vdata, "vertex")
    nw = GeomVertexWriter(vdata, "normal")
    cw = GeomVertexWriter(vdata, "color")
    tris = GeomTriangles(Geom.UHStatic)
    idx = 0

    # Side wall — one quad per segment, radial normals.
    for i in range(segs):
        a0 = 2.0 * math.pi * i / segs
        a1 = 2.0 * math.pi * (i + 1) / segs
        c0 = (math.cos(a0), math.sin(a0))
        c1 = (math.cos(a1), math.sin(a1))
        quad = [
            ((radius * c0[0], radius * c0[1], -hz), Vec3(c0[0], c0[1], 0)),
            ((radius * c1[0], radius * c1[1], -hz), Vec3(c1[0], c1[1], 0)),
            ((radius * c1[0], radius * c1[1],  hz), Vec3(c1[0], c1[1], 0)),
            ((radius * c0[0], radius * c0[1],  hz), Vec3(c0[0], c0[1], 0)),
        ]
        for v, n in quad:
            vw.addData3(*v); nw.addData3(n); cw.addData4(col)
        tris.addVertices(idx, idx + 1, idx + 2)
        tris.addVertices(idx, idx + 2, idx + 3)
        idx += 4

    # Top and bottom caps (triangle fans).
    for z, nz, flip in ((hz, 1.0, False), (-hz, -1.0, True)):
        center = idx
        vw.addData3(0, 0, z); nw.addData3(Vec3(0, 0, nz)); cw.addData4(col); idx += 1
        ring = idx
        for i in range(segs + 1):
            a = 2.0 * math.pi * i / segs
            vw.addData3(radius * math.cos(a), radius * math.sin(a), z)
            nw.addData3(Vec3(0, 0, nz)); cw.addData4(col); idx += 1
        for i in range(segs):
            if flip:
                tris.addVertices(center, ring + i + 1, ring + i)
            else:
                tris.addVertices(center, ring + i, ring + i + 1)

    return _finish(vdata, tris, "cylinder")


def make_cone(radius: float = 1.0, height: float = 2.0, segs: int = 24,
              color=(0.85, 0.7, 0.5, 1.0)) -> NodePath:
    """Cone with apex at +z, circular base at −z, centered at the origin."""
    hz = height / 2.0
    col = Vec4(*color)
    fmt = GeomVertexFormat.getV3n3c4()
    vdata = GeomVertexData("cone", fmt, Geom.UHStatic)
    vw = GeomVertexWriter(vdata, "vertex")
    nw = GeomVertexWriter(vdata, "normal")
    cw = GeomVertexWriter(vdata, "color")
    tris = GeomTriangles(Geom.UHStatic)
    idx = 0
    apex = Vec3(0, 0, hz)

    # Side — one flat-shaded triangle per segment (per-face normal).
    for i in range(segs):
        a0 = 2.0 * math.pi * i / segs
        a1 = 2.0 * math.pi * (i + 1) / segs
        b0 = Vec3(radius * math.cos(a0), radius * math.sin(a0), -hz)
        b1 = Vec3(radius * math.cos(a1), radius * math.sin(a1), -hz)
        n = (b0 - apex).cross(b1 - apex)
        n.normalize()
        for v in (apex, b0, b1):
            vw.addData3(v); nw.addData3(n); cw.addData4(col)
        tris.addVertices(idx, idx + 1, idx + 2)
        idx += 3

    # Base cap (fan, normal −Z).
    center = idx
    vw.addData3(0, 0, -hz); nw.addData3(Vec3(0, 0, -1)); cw.addData4(col); idx += 1
    ring = idx
    for i in range(segs + 1):
        a = 2.0 * math.pi * i / segs
        vw.addData3(radius * math.cos(a), radius * math.sin(a), -hz)
        nw.addData3(Vec3(0, 0, -1)); cw.addData4(col); idx += 1
    for i in range(segs):
        tris.addVertices(center, ring + i + 1, ring + i)

    return _finish(vdata, tris, "cone")


def make_pyramid(base: float = 2.0, height: float = 2.0,
                 color=(0.8, 0.55, 0.7, 1.0)) -> NodePath:
    """Square-base pyramid, apex at +z, base at −z, centered at the origin."""
    hz = height / 2.0
    hb = base / 2.0
    col = Vec4(*color)
    fmt = GeomVertexFormat.getV3n3c4()
    vdata = GeomVertexData("pyramid", fmt, Geom.UHStatic)
    vw = GeomVertexWriter(vdata, "vertex")
    nw = GeomVertexWriter(vdata, "normal")
    cw = GeomVertexWriter(vdata, "color")
    tris = GeomTriangles(Geom.UHStatic)
    idx = 0
    apex = Vec3(0, 0, hz)
    corners = [Vec3(-hb, -hb, -hz), Vec3(hb, -hb, -hz),
               Vec3(hb, hb, -hz), Vec3(-hb, hb, -hz)]

    # Four side faces (per-face normal).
    for i in range(4):
        c0 = corners[i]
        c1 = corners[(i + 1) % 4]
        n = (c0 - apex).cross(c1 - apex)
        n.normalize()
        for v in (apex, c0, c1):
            vw.addData3(v); nw.addData3(n); cw.addData4(col)
        tris.addVertices(idx, idx + 1, idx + 2)
        idx += 3

    # Base quad (normal −Z).
    for c in corners:
        vw.addData3(c); nw.addData3(Vec3(0, 0, -1)); cw.addData4(col)
    tris.addVertices(idx, idx + 2, idx + 1)
    tris.addVertices(idx, idx + 3, idx + 2)

    return _finish(vdata, tris, "pyramid")


def make_wedge(length: float, width: float, height_near: float, height_far: float,
               color=(0.6, 0.6, 0.6, 1.0)) -> NodePath:
    """A box whose top face slopes linearly along +Y: `height_near` at
    y=-length/2, `height_far` at y=+length/2. Flat base at z=0 (NOT centered
    vertically like the other primitives — the base is the reference edge
    callers position against, e.g. a hood/trunk's bottom sitting flush with
    the main body's bottom). Used for the hood/trunk rake in the parametric
    car-body template (sim/vehicles/geometry.py)."""
    hw, hl = width / 2.0, length / 2.0
    col = Vec4(*color)
    fmt = GeomVertexFormat.getV3n3c4()
    vdata = GeomVertexData("wedge", fmt, Geom.UHStatic)
    vw = GeomVertexWriter(vdata, "vertex")
    nw = GeomVertexWriter(vdata, "normal")
    cw = GeomVertexWriter(vdata, "color")
    tris = GeomTriangles(Geom.UHStatic)

    bl_near, br_near = Vec3(-hw, -hl, 0), Vec3(hw, -hl, 0)
    bl_far,  br_far  = Vec3(-hw,  hl, 0), Vec3(hw,  hl, 0)
    tl_near, tr_near = Vec3(-hw, -hl, height_near), Vec3(hw, -hl, height_near)
    tl_far,  tr_far  = Vec3(-hw,  hl, height_far),  Vec3(hw,  hl, height_far)

    def quad(a, b, c, d, normal):
        i = quad.i
        for v in (a, b, c, d):
            vw.addData3(v); nw.addData3(normal); cw.addData4(col)
        tris.addVertices(i, i + 1, i + 2)
        tris.addVertices(i, i + 2, i + 3)
        quad.i += 4
    quad.i = 0

    quad(bl_near, br_near, br_far, bl_far, Vec3(0, 0, -1))                 # bottom
    quad(tl_near, tl_far, tr_far, tr_near, _plane_normal(tl_near, tr_near, tl_far))  # top (sloped)
    quad(bl_near, bl_far, tl_far, tl_near, Vec3(-1, 0, 0))                 # left
    quad(br_near, tr_near, tr_far, br_far, Vec3(1, 0, 0))                  # right
    quad(bl_near, tl_near, tr_near, br_near, Vec3(0, -1, 0))               # near end (flat rect, 0..height_near)
    quad(bl_far, br_far, tr_far, tl_far, Vec3(0, 1, 0))                    # far end (flat rect, 0..height_far)

    return _finish(vdata, tris, "wedge")


def make_frustum(base_length: float, base_width: float, top_length: float, top_width: float,
                 height: float, top_offset: float = 0.0,
                 color=(0.6, 0.6, 0.6, 1.0)) -> NodePath:
    """A frustum (truncated pyramid) with a rectangular base
    (base_length x base_width) at z=0 and a smaller rectangular top
    (top_length x top_width) at z=height — all FOUR sides sloped (unlike
    the old two-sided-only roof taper this replaces). `top_offset` shifts
    the top rectangle's center along +Y (front) relative to the base's
    center, so front/back slants can be asymmetric — e.g. a longer,
    shallower-raked windshield slant and a shorter rear-window slant, by
    pushing the top rectangle toward the rear. Flat base at z=0 (not
    vertically centered, same convention as make_wedge). Used for the
    greenhouse/roof in the parametric car-body template
    (sim/vehicles/geometry.py::build_car_body_visual)."""
    hbl, hbw = base_length / 2.0, base_width / 2.0
    htl, htw = top_length / 2.0, top_width / 2.0
    col = Vec4(*color)
    fmt = GeomVertexFormat.getV3n3c4()
    vdata = GeomVertexData("frustum", fmt, Geom.UHStatic)
    vw = GeomVertexWriter(vdata, "vertex")
    nw = GeomVertexWriter(vdata, "normal")
    cw = GeomVertexWriter(vdata, "color")
    tris = GeomTriangles(Geom.UHStatic)

    b_rl, b_rr = Vec3(-hbw, -hbl, 0), Vec3(hbw, -hbl, 0)
    b_fr, b_fl = Vec3(hbw, hbl, 0), Vec3(-hbw, hbl, 0)
    t_rl = Vec3(-htw, top_offset - htl, height)
    t_rr = Vec3(htw, top_offset - htl, height)
    t_fr = Vec3(htw, top_offset + htl, height)
    t_fl = Vec3(-htw, top_offset + htl, height)

    idx = 0

    def tri(a, b, c, normal):
        nonlocal idx
        for v in (a, b, c):
            vw.addData3(v); nw.addData3(normal); cw.addData4(col)
        tris.addVertices(idx, idx + 1, idx + 2)
        idx += 3

    def quad_flat(a, b, c, d, normal):
        tri(a, b, c, normal)
        tri(a, c, d, normal)

    def quad_sloped(a, b, c, d, hint):
        # Per-triangle normals (not a single shared quad normal): with an
        # offset top rectangle the four corners aren't guaranteed exactly
        # coplanar, so each triangle gets its own correctly-oriented
        # normal rather than assuming one flat face.
        tri(a, b, c, _oriented_normal(a, b, c, hint))
        tri(a, c, d, _oriented_normal(a, c, d, hint))

    quad_flat(b_rl, b_rr, b_fr, b_fl, Vec3(0, 0, -1))     # bottom
    quad_flat(t_fl, t_fr, t_rr, t_rl, Vec3(0, 0, 1))      # top
    quad_sloped(b_fl, b_fr, t_fr, t_fl, Vec3(0, 1, 0))    # front (windshield side)
    quad_sloped(b_rr, b_rl, t_rl, t_rr, Vec3(0, -1, 0))   # rear (backlight side)
    quad_sloped(b_rl, b_fl, t_fl, t_rl, Vec3(-1, 0, 0))   # left
    quad_sloped(b_fr, b_rr, t_rr, t_fr, Vec3(1, 0, 0))    # right

    return _finish(vdata, tris, "frustum")


def make_quad(p0: Vec3, p1: Vec3, p2: Vec3, p3: Vec3,
             color=(0.6, 0.6, 0.6, 1.0)) -> NodePath:
    """A single flat quad through 4 given corner points (in perimeter
    order) — absolute coordinates, not centered/based like the other
    primitives, so it can be laid exactly flush on another shape's face
    (e.g. a window pane sitting on a sloped roof panel — see
    sim/vehicles/geometry.py). Reparent with no further transform needed."""
    col = Vec4(*color)
    fmt = GeomVertexFormat.getV3n3c4()
    vdata = GeomVertexData("quad", fmt, Geom.UHStatic)
    vw = GeomVertexWriter(vdata, "vertex")
    nw = GeomVertexWriter(vdata, "normal")
    cw = GeomVertexWriter(vdata, "color")
    tris = GeomTriangles(Geom.UHStatic)

    normal = (p1 - p0).cross(p2 - p0)
    if normal.length() > 1e-9:
        normal.normalize()

    for v in (p0, p1, p2, p3):
        vw.addData3(v); nw.addData3(normal); cw.addData4(col)
    tris.addVertices(0, 1, 2)
    tris.addVertices(0, 2, 3)

    return _finish(vdata, tris, "quad")


def _plane_normal(p0: Vec3, p1: Vec3, p2: Vec3) -> Vec3:
    """Outward normal of the plane through p0/p1/p2, via cross product of
    two edges from p0 (same technique already used for the cone/pyramid
    side faces above)."""
    n = (p1 - p0).cross(p2 - p0)
    n.normalize()
    return n


def _oriented_normal(p0: Vec3, p1: Vec3, p2: Vec3, hint: Vec3) -> Vec3:
    """Like _plane_normal, but self-correcting: flips the sign if it comes
    out pointing opposite `hint` (a rough known-outward direction for that
    face). Avoids hand-deriving the correct cross-product argument order for
    every face of an asymmetric shape (make_wedge's top face got this wrong
    once already, caught only by an offscreen render, not by inspection)."""
    n = (p1 - p0).cross(p2 - p0)
    if n.length() > 1e-9:
        n.normalize()
    if n.dot(hint) < 0:
        n = -n
    return n


def make_wheel(radius: float, width: float, bevel_frac: float = 0.15,
              rim_size_frac: float = 1.0,
              tire_color=(0.16, 0.16, 0.17, 1.0), rim_color=(0.72, 0.72, 0.75, 1.0),
              segs: int = 28) -> NodePath:
    """A wheel: a tire (cylinder along local Z with chamfered/beveled
    sidewall-to-tread edges, not a hard 90-degree corner) plus a simple
    6-spoke rim disc (with an outer ring/lip closing the spoke tips into a
    proper wheel silhouette) set into each end face. Axis along local Z,
    matching make_cylinder's convention — callers roll it 90 degrees about
    Y to align with the wheel's axle (local X), same as the plain-cylinder
    wheel this replaces.

    `rim_size_frac`: the rim's own outer radius as a fraction of the tyre's
    visible (post-bevel) radius — 1.0 means the rim reaches all the way to
    the tyre's inner face (no sidewall visible beyond the unavoidable bevel
    chamfer, "rim radius = tyre radius"); smaller values shrink the whole
    rim disc inward, exposing tyre sidewall around it; 0.0 = no rim at all
    (a bare dark tyre). This is a wheel-to-rim SIZE ratio, not the width of
    the outer ring lip (that stays a fixed proportion of whatever the rim's
    own radius ends up being, not independently tunable).

    Colors lightened from an earlier near-black/mid-grey pass (0.05 tire /
    0.55 rim) per user feedback — too dark to tell the tire's face from its
    sides, and the rim read as too close to the tire's shade."""
    group = NodePath("wheel")
    bevel = min(width * bevel_frac, radius * 0.4)
    _build_tire(radius, width, bevel, segs, tire_color).reparentTo(group)

    if rim_size_frac > 1e-6:
        # tyre_visible_r matches the tire's own inner_r exactly (the tire's
        # end cap is that same radius) — rim_size_frac=1.0 makes the rim's
        # outer edge land exactly there, flush with no visible gap.
        tyre_visible_r = radius - bevel
        outer_r = tyre_visible_r * rim_size_frac
        hub_r = radius * 0.16 * rim_size_frac
        spoke_r = max(hub_r * 1.2, outer_r * 0.82)
        # Just OUTSIDE (not behind) the tire's own solid end cap: the cap
        # acts as a dark backstop seen through the gaps between spokes,
        # instead of seeing straight through the wheel to the opposite rim
        # (found by an isolated close-up render, not by reading the code).
        for z in (-width / 2 - 0.003, width / 2 + 0.003):
            rim = _build_rim(hub_r, spoke_r, outer_r, rim_color)
            rim.reparentTo(group)
            rim.setZ(z)
    return group


def _build_tire(radius: float, width: float, bevel: float, segs: int, color,
                bevel_segs: int = 5) -> NodePath:
    """Lathe body along Z: a rounded fillet (a `bevel_segs`-segment quarter-
    circle arc of radius `bevel`, not one straight diagonal) from the
    inner-radius cap edge up to the full tread radius on each side, so the
    sidewall corner reads as a smooth curve rather than a flat angular cut.
    Degrades to the old single-segment chamfer when bevel_segs=1."""
    hz = width / 2.0
    inner_r = radius - bevel
    col = Vec4(*color)
    fmt = GeomVertexFormat.getV3n3c4()
    vdata = GeomVertexData("tire", fmt, Geom.UHStatic)
    vw = GeomVertexWriter(vdata, "vertex")
    nw = GeomVertexWriter(vdata, "normal")
    cw = GeomVertexWriter(vdata, "color")
    tris = GeomTriangles(Geom.UHStatic)

    idx = 0

    def ring_band(z0, r0, z1, r1):
        nonlocal idx
        base = idx
        dz, dr = z1 - z0, r1 - r0
        tlen = math.hypot(dr, dz)
        nr, nz = (dz / tlen, -dr / tlen) if tlen > 1e-9 else (1.0, 0.0)
        for i in range(segs + 1):
            a = 2.0 * math.pi * i / segs
            c, s = math.cos(a), math.sin(a)
            n = Vec3(c * nr, s * nr, nz)
            vw.addData3(r0 * c, r0 * s, z0); nw.addData3(n); cw.addData4(col)
            vw.addData3(r1 * c, r1 * s, z1); nw.addData3(n); cw.addData4(col)
            idx += 2
        for i in range(segs):
            a0 = base + i * 2
            tris.addVertices(a0, a0 + 1, a0 + 3)
            tris.addVertices(a0, a0 + 3, a0 + 2)

    # Bottom fillet: quarter-circle centered at (z=-hz+bevel, r=inner_r),
    # sweeping from the cap edge (theta=-90 deg) to the tread wall
    # (theta=0). Top fillet mirrors it, centered at (z=hz-bevel, r=inner_r),
    # sweeping from the tread wall (theta=0) to the cap edge (theta=+90).
    profile = [(-hz, inner_r)]
    bc_z, bc_r = -hz + bevel, inner_r
    for i in range(1, bevel_segs + 1):
        theta = -math.pi / 2 + (math.pi / 2) * (i / bevel_segs)
        profile.append((bc_z + bevel * math.sin(theta), bc_r + bevel * math.cos(theta)))
    profile.append((hz - bevel, radius))
    tc_z, tc_r = hz - bevel, inner_r
    for i in range(1, bevel_segs + 1):
        theta = (math.pi / 2) * (i / bevel_segs)
        profile.append((tc_z + bevel * math.sin(theta), tc_r + bevel * math.cos(theta)))

    for (z0, r0), (z1, r1) in zip(profile[:-1], profile[1:]):
        ring_band(z0, r0, z1, r1)

    # Solid end caps (tire-colored, r=0..inner_r) act as a dark backstop
    # behind the rim's spokes, so the gaps between spokes read as shadow —
    # not a straight-through view to the wheel's opposite side. make_wheel
    # positions the rim just OUTSIDE these caps (not behind them, which
    # made the rim invisible in an earlier version — see make_wheel).
    for z, nz in ((-hz, -1.0), (hz, 1.0)):
        center = idx
        vw.addData3(0, 0, z); nw.addData3(Vec3(0, 0, nz)); cw.addData4(col); idx += 1
        ring = idx
        for i in range(segs + 1):
            a = 2.0 * math.pi * i / segs
            vw.addData3(inner_r * math.cos(a), inner_r * math.sin(a), z)
            nw.addData3(Vec3(0, 0, nz)); cw.addData4(col); idx += 1
        for i in range(segs):
            if nz < 0:
                tris.addVertices(center, ring + i + 1, ring + i)
            else:
                tris.addVertices(center, ring + i, ring + i + 1)

    return _finish(vdata, tris, "tire")


def _build_rim(hub_r: float, spoke_r: float, outer_r: float, color, num_spokes: int = 6,
              spoke_half_angle_deg: float = 12.0, segs_hub: int = 16, segs_ring: int = 32) -> NodePath:
    """A flat disc: a small solid hub circle at the center, `num_spokes`
    solid trapezoidal spokes out to `spoke_r` (the gaps between them read
    as the wheel's triangular cutouts), and a solid outer ring/lip from
    `spoke_r` to `outer_r` closing the spoke tips into one continuous wheel
    silhouette (added per user feedback against a reference image — bare
    spoke tips poking into the tire didn't read as a real rim). Flat
    (zero-thickness); relies on the app-wide two-sided rendering convention
    to show from either side, same as the window panes in geometry.py."""
    col = Vec4(*color)
    fmt = GeomVertexFormat.getV3n3c4()
    vdata = GeomVertexData("rim", fmt, Geom.UHStatic)
    vw = GeomVertexWriter(vdata, "vertex")
    nw = GeomVertexWriter(vdata, "normal")
    cw = GeomVertexWriter(vdata, "color")
    tris = GeomTriangles(Geom.UHStatic)
    normal = Vec3(0, 0, 1)

    idx = 0
    center = idx
    vw.addData3(0, 0, 0); nw.addData3(normal); cw.addData4(col); idx += 1
    ring = idx
    for i in range(segs_hub + 1):
        a = 2.0 * math.pi * i / segs_hub
        vw.addData3(hub_r * math.cos(a), hub_r * math.sin(a), 0)
        nw.addData3(normal); cw.addData4(col); idx += 1
    for i in range(segs_hub):
        tris.addVertices(center, ring + i, ring + i + 1)

    half = math.radians(spoke_half_angle_deg)
    for s in range(num_spokes):
        a_center = 2.0 * math.pi * s / num_spokes
        a0, a1 = a_center - half, a_center + half
        corners = [
            (hub_r * math.cos(a0), hub_r * math.sin(a0), 0),
            (hub_r * math.cos(a1), hub_r * math.sin(a1), 0),
            (spoke_r * math.cos(a1), spoke_r * math.sin(a1), 0),
            (spoke_r * math.cos(a0), spoke_r * math.sin(a0), 0),
        ]
        base = idx
        for v in corners:
            vw.addData3(*v); nw.addData3(normal); cw.addData4(col); idx += 1
        tris.addVertices(base, base + 1, base + 2)
        tris.addVertices(base, base + 2, base + 3)

    # Outer ring/lip: a solid annulus from spoke_r to outer_r, closing the
    # spoke tips into one continuous circular rim edge.
    ring_base = idx
    for i in range(segs_ring + 1):
        a = 2.0 * math.pi * i / segs_ring
        c, s = math.cos(a), math.sin(a)
        vw.addData3(spoke_r * c, spoke_r * s, 0); nw.addData3(normal); cw.addData4(col); idx += 1
        vw.addData3(outer_r * c, outer_r * s, 0); nw.addData3(normal); cw.addData4(col); idx += 1
    for i in range(segs_ring):
        a0 = ring_base + i * 2
        tris.addVertices(a0, a0 + 1, a0 + 3)
        tris.addVertices(a0, a0 + 3, a0 + 2)

    return _finish(vdata, tris, "rim")
