"""Vehicle geometry — unified parametric body system (2026-07-17 rewrite,
replacing the old body_template/skirt+cabin split). Every wheeled preset
now defines `bp["body_template"]` using one schema that covers cars, vans,
trucks, and buses alike: hood/trunk can be zero-length (no hood/trunk at
all — a van/bus is just cabin), the roof/greenhouse tier can have zero
height (a single slab-sided box, no separate glasshouse), and front/rear
glass spans are independent of the roof's own footprint. See
`agent-files/vehicle-body-generation-diagram.svg` for the reference layout
this follows.

`body_template` fields (all fractions are 0..1 unless noted; 0 means "this
part doesn't exist", 1 means "spans the full available length/width/height"):
  hood_frac, trunk_frac       — fraction of dims.length. cabin_l is derived
                                (L - hood_l - trunk_l), never independent.
  hood_height_frac            — the hood's tip "taper": 1.0 = no taper (tip
                                at full body_height), 0.0 = fully tapered to
                                a point. trunk_height_frac is the mirror.
  body_height                 — meters; the lower body tier's own height
                                (NOT dims.height, which only sizes the
                                physics collision box and may not match).
  roof_height_ratio            — RATIO of body_height (0 = no separate roof
                                tier, the body's own top is the roofline;
                                1.0 = roof as tall as the body itself). See
                                blueprint.roof_height() for the meters value.
  roof_length_frac, roof_width_frac — fraction of cabin_l / dims.width.
  roof_offset_m                 — meters, front(+)/rear(-) shift of the roof
                                rectangle's center relative to the cabin's.
  front/rear_windshield_enabled — bool; on/off switch for that windshield.
  front/rear_windshield_frame_h/_v — meters; the ONLY windshield sizing
                                knobs — glass fills the entire available
                                trapezoid (hood's rear-top edge, or the
                                body's own top-front edge if there's no
                                hood, up to the roof's front edge; mirrored
                                at the rear) minus these frames: `_h` cuts
                                from the left/right sides, `_v` from the
                                top/bottom, independently. Falls back to a
                                flat vertical cut into the cabin's own face
                                when there's no roof tier (no roof edge to
                                define a trapezoid).
  num_windows                  — side windows per side; 0 = none.
  window_frame_first/last/mid  — meters; side-window pillar widths: before
                                the first pane, after the last, and between
                                every adjacent pair.
  glass_frame                  — meters; shared top/bottom inset for side
                                windows only (windshields don't use this —
                                see front/rear_windshield_frame_h/_v above).
  window_color, light_color_front/rear, indicator_color — colors.
  hood_color, cabin_color, trunk_color, roof_color — optional per-block
                                color overrides; None (the default) inherits
                                the main body color `bp["color"]`, so a
                                preset that sets none looks exactly as before.
  front_light_width_frac/height_frac, rear_light_* — fractions of
                                dims.width / total height.
  indicator_width_frac/height_frac — fractions of dims.width / total
                                height, SHARED by front and rear indicators.
  ground_clearance              — meters; PURELY COSMETIC — shifts the
                                visual body shell up/down relative to the
                                (physics-fixed) wheels so more or less
                                wheel shows beneath the body, independent of
                                the physics settle height (see
                                sim/vehicles/factory.py::spawn_grounded's
                                docstring for why physics itself no longer
                                uses this field).
  tyre_bevel_frac, rim_size_frac, rim_color — wheel appearance, see make_wheel
                                (rim_size_frac: rim's outer radius as a
                                fraction of the tyre's own visible radius —
                                1.0 = no tyre sidewall showing, 0.0 = no rim).
  container_enabled             — bool; only renders when True AND trunk_frac
                                > 0 (a container needs a trunk to size itself
                                against).
  container_length/width/height_frac — fractions of the TRUNK's own
                                length / dims.width / body_height,
                                respectively — the container sits centered
                                over the trunk's own footprint, on the
                                chassis top.

Two-wheelers, pedestrians, and articulated sub-units use the same
build_car_body_visual now too (hood/trunk/roof set to whatever's realistic
for that body shape — zero where a part doesn't apply).
"""

from __future__ import annotations

from panda3d.core import NodePath, Vec3

from sim.visuals.primitives import (
    make_cuboid, make_cylinder, make_sphere, make_wedge, make_frustum, make_quad, make_wheel,
)
from sim.vehicles.blueprint import total_height, roof_height as _roof_height

# BulletWheel's suspension rest length (getSuspensionRestLength()) is not
# directly settable through the exposed API (no setter — only travel/
# stiffness/damping/friction/roll-influence are), and empirically does not
# scale with max_travel_cm in the range tested (8-40 cm gave the same
# resting droop) — Bullet appears to lock in a resting suspension "droop"
# (rest length minus load compression) of roughly this many meters
# regardless. Raising the wheel's chassis-connection point by that same
# amount cancels it out, so after damping the body's underside settles
# about one wheel radius above the ground instead of floating far higher.
# This is an empirical calibration, not an exact physical derivation.
WHEEL_MOUNT_RAISE = 0.35


def build_chassis_visual(bp: dict) -> NodePath:
    """Every wheeled preset now has a `body_template` — dispatches straight
    to build_car_body_visual. Kept as a separate entry point (rather than
    inlining) since callers (wheeled.py, two_wheel.py, articulated.py)
    import this name specifically."""
    return build_car_body_visual(bp)


def _bilerp(p00: Vec3, p10: Vec3, p11: Vec3, p01: Vec3, u: float, v: float) -> Vec3:
    """Point on the ruled surface between edge p00->p10 (v=0) and edge
    p01->p11 (v=1), at parameter (u,v) — u=0 at p00/p01, u=1 at p10/p11.
    Used to place window panes flush on a face that may not be perfectly
    planar (an offset frustum's side faces aren't, in general)."""
    bottom = p00 + (p10 - p00) * u
    top = p01 + (p11 - p01) * u
    return bottom + (top - bottom) * v


def _place_pane(group: NodePath, p00: Vec3, p10: Vec3, p11: Vec3, p01: Vec3, color, hint: Vec3) -> None:
    """Builds and parents one glass quad, nudged slightly outward along its
    own normal so it doesn't z-fight with the surface it sits flush on. MUST
    be oriented against `hint` (a rough known-outward direction) — an
    unchecked cross product can point either way, and pointing inward
    buries the pane inside the solid body where it's hidden."""
    n = (p10 - p00).cross(p01 - p00)
    if n.length() > 1e-9:
        n.normalize()
    if n.dot(hint) < 0:
        n = -n
    offset = n * 0.006
    pane = make_quad(p00 + offset, p10 + offset, p11 + offset, p01 + offset, color)
    pane.reparentTo(group)


def _face_panes(group: NodePath, b0: Vec3, b1: Vec3, t1: Vec3, t0: Vec3,
                num: int,
                frame_first_m: float, frame_last_m: float, frame_mid_m: float, frame_v_m: float,
                face_len: float, face_hgt: float, color, hint: Vec3) -> None:
    """Cuts `num` glass panes into the quad face b0->b1->t1->t0 (u runs
    b0->b1, v runs b0->t0), spanning the face's ENTIRE length — horizontal
    margins are exactly the 3 independent pillar widths (meters):
    `frame_first_m` before the first pane, `frame_last_m` after the last,
    `frame_mid_m` between every adjacent pair, so First=Last=0 really does
    run the glass flush to both edges with no hidden extra margin. (This
    replaces a previous fixed 90%-of-length span that left a bogus 5%-of-
    cabin-length gap on each end regardless of First/Last — negligible on a
    short sedan but a "massive frame that won't go away" on a long
    bus/truck, where 5% of the cabin can be tens of centimeters.) Vertical
    spacing uses one shared `frame_v_m` top/bottom inset."""
    if num <= 0:
        return
    frame_first_u = frame_first_m / face_len if face_len > 1e-6 else 0.0
    frame_last_u = frame_last_m / face_len if face_len > 1e-6 else 0.0
    frame_mid_u = frame_mid_m / face_len if face_len > 1e-6 else 0.0
    frame_v = frame_v_m / face_hgt if face_hgt > 1e-6 else 0.0
    v_lo, v_hi = frame_v, 1.0 - frame_v
    available_u = 1.0 - frame_first_u - frame_last_u - frame_mid_u * (num - 1)
    pane_u = available_u / num
    cursor = frame_first_u
    for _ in range(num):
        u0, u1 = cursor, cursor + pane_u
        cursor = u1 + frame_mid_u
        if u1 <= u0:
            continue
        p00 = _bilerp(b0, b1, t1, t0, u0, v_lo)
        p10 = _bilerp(b0, b1, t1, t0, u1, v_lo)
        p11 = _bilerp(b0, b1, t1, t0, u1, v_hi)
        p01 = _bilerp(b0, b1, t1, t0, u0, v_hi)
        _place_pane(group, p00, p10, p11, p01, color, hint)


def _framed_pane(group: NodePath, b0: Vec3, b1: Vec3, t1: Vec3, t0: Vec3,
                 enabled: bool, frame_h_m: float, frame_v_m: float, face_len: float, face_hgt: float,
                 color, hint: Vec3) -> None:
    """Cuts ONE glass pane spanning the quad face b0->b1->t1->t0's ENTIRE
    available area, inset by `frame_h_m` meters on the left/right sides and
    `frame_v_m` meters on the top/bottom — the windshield "frame" is simply
    whatever's left over, not an independently sized rectangle.
    `enabled=False` skips it outright (the only on/off switch, since a
    frame value alone can't express "no windshield")."""
    if not enabled or face_len <= 1e-6 or face_hgt <= 1e-6:
        return
    frame_u = frame_h_m / face_len
    frame_v = frame_v_m / face_hgt
    if frame_u * 2.0 >= 1.0 or frame_v * 2.0 >= 1.0:
        return
    u0, u1 = frame_u, 1.0 - frame_u
    v0, v1 = frame_v, 1.0 - frame_v
    p00 = _bilerp(b0, b1, t1, t0, u0, v0)
    p10 = _bilerp(b0, b1, t1, t0, u1, v0)
    p11 = _bilerp(b0, b1, t1, t0, u1, v1)
    p01 = _bilerp(b0, b1, t1, t0, u0, v1)
    _place_pane(group, p00, p10, p11, p01, color, hint)


def build_car_body_visual(bp: dict) -> NodePath:
    """Parametric body: optional tapered hood + cabin box + optional tapered
    trunk (Y-split fractions of dims.length; hood/trunk skipped entirely
    when their frac is 0), an optional 4-sided roof/greenhouse frustum on
    top of the cabin (skipped when roof_height is 0 — the cabin's own top
    is the roofline), front/rear/side glass panes (sized independently of
    the roof footprint), and front/rear lights. Driven entirely by
    `bp["body_template"]` (see this module's docstring for the schema).

    forward = local +Y (front of the vehicle), matching wheeled.py/
    blueprint.py. The body is positioned so its underside sits at
    `body_template["ground_clearance"]` above the ground regardless of
    dims.height/wheel_radius (see the docstring above on why this is
    cosmetic-only, decoupled from physics).
    """
    d = bp["dims"]
    bt = bp["body_template"]
    L, W = d["length"], d["width"]
    color = bp["color"]

    # Optional per-block color overrides (hood/cabin/trunk/roof); each falls
    # back to the main body color when unset or None, so presets that don't
    # specify one render exactly as before.
    def _block_color(key):
        c = bt.get(key)
        return c if c else color
    hood_color = _block_color("hood_color")
    cabin_color = _block_color("cabin_color")
    trunk_color = _block_color("trunk_color")
    roof_color = _block_color("roof_color")

    body_h = bt["body_height"]
    roof_h = _roof_height(bt)
    wheel_r = bp.get("wheel_radius", body_h / 2)
    clearance = bp.get("ground_clearance", wheel_r)
    # See WHEEL_MOUNT_RAISE / spawn_grounded — root's world Z is fixed by
    # total_height()/wheel_radius (physics); this offset re-anchors the
    # VISUAL body's bottom to `clearance` above actual ground without
    # touching physics at all.
    bottom_z = clearance - total_height(bp) / 2.0 - wheel_r

    # Cabin length is DERIVED (CL = L - H - T), not an independent field —
    # keeps hood/trunk/cabin always summing to exactly L, however hood_frac/
    # trunk_frac get edited, instead of risking a gap or overlap.
    hood_l, trunk_l = L * bt["hood_frac"], L * bt["trunk_frac"]
    cabin_l = L - hood_l - trunk_l

    group = NodePath("car_body")

    # ── Hood / cabin / trunk (Y-split; hood & trunk taper toward the
    # bumpers — skipped entirely when their fraction is 0). ──────────────
    if hood_l > 1e-6:
        hood = make_wedge(hood_l, W, body_h, body_h * bt["hood_height_frac"], hood_color)
        hood.reparentTo(group)
        hood.setPos(0, cabin_l / 2 + hood_l / 2, bottom_z)

    cabin = make_cuboid(W, cabin_l, body_h, cabin_color)
    cabin.reparentTo(group)
    cabin.setPos(0, 0, bottom_z + body_h / 2)

    if trunk_l > 1e-6:
        trunk = make_wedge(trunk_l, W, body_h, body_h * bt["trunk_height_frac"], trunk_color)
        trunk.reparentTo(group)
        trunk.setH(180)   # make_wedge tapers toward +Y; flip so the tall end faces the cabin
        trunk.setPos(0, -cabin_l / 2 - trunk_l / 2, bottom_z)

    # ── Roof / greenhouse: a 4-sided frustum on the FULL cabin footprint,
    # tapering to a smaller (optionally front/back-shifted) roof rectangle.
    # Skipped when roof_height is 0 — the cabin's own top IS the roofline
    # (a slab-sided van/bus/truck), and glass is cut into the cabin's own
    # flat vertical faces instead of a frustum's slanted ones. ───────────
    has_roof = roof_h > 1e-6
    win_color = bt["window_color"]
    frame_v_m = bt.get("glass_frame", 0.03)
    frame_first_m = bt.get("window_frame_first", 0.05)
    frame_last_m = bt.get("window_frame_last", 0.05)
    frame_mid_m = bt.get("window_frame_mid", 0.04)
    hcl, hw = cabin_l / 2.0, W / 2.0
    cabin_top_z = bottom_z + body_h

    front_enabled = bt.get("front_windshield_enabled", True)
    rear_enabled = bt.get("rear_windshield_enabled", True)
    # Fall back to the old singular front/rear_windshield_frame (applied to
    # both H and V) for blueprints saved before the H/V split — so an
    # already-saved custom frame value doesn't silently revert to the
    # 0.10 default just because it predates this field split.
    front_frame_legacy = bt.get("front_windshield_frame", 0.10)
    rear_frame_legacy = bt.get("rear_windshield_frame", 0.10)
    front_frame_h_m = bt.get("front_windshield_frame_h", front_frame_legacy)
    front_frame_v_m = bt.get("front_windshield_frame_v", front_frame_legacy)
    rear_frame_h_m = bt.get("rear_windshield_frame_h", rear_frame_legacy)
    rear_frame_v_m = bt.get("rear_windshield_frame_v", rear_frame_legacy)

    if has_roof:
        roof_l = cabin_l * bt["roof_length_frac"]
        roof_w = W * bt["roof_width_frac"]
        roof_offset = bt["roof_offset_m"]   # meters; + = roof shifted toward the front
        roof_base_z = cabin_top_z

        roof = make_frustum(cabin_l, W, roof_l, roof_w, roof_h, top_offset=roof_offset, color=roof_color)
        roof.reparentTo(group)
        roof.setPos(0, 0, roof_base_z)

        hrl, hrw = roof_l / 2.0, roof_w / 2.0
        b_rl, b_rr = Vec3(-hw, -hcl, roof_base_z), Vec3(hw, -hcl, roof_base_z)
        b_fr, b_fl = Vec3(hw, hcl, roof_base_z), Vec3(-hw, hcl, roof_base_z)
        t_rl = Vec3(-hrw, roof_offset - hrl, roof_base_z + roof_h)
        t_rr = Vec3(hrw, roof_offset - hrl, roof_base_z + roof_h)
        t_fr = Vec3(hrw, roof_offset + hrl, roof_base_z + roof_h)
        t_fl = Vec3(-hrw, roof_offset + hrl, roof_base_z + roof_h)

        # Front windshield: the trapezoid between the hood's rear-top edge
        # (b_fl/b_fr — always at the cabin's own front-top edge, whether or
        # not a hood exists) and the roof's front edge (t_fl/t_fr). Rear is
        # the mirror against the trunk's front-top edge / roof's rear edge.
        # b_fl->b_fr spans the WIDTH axis (W), not cabin_l — using cabin_l
        # here was a bug (made the horizontal frame's cm-to-inset rate
        # depend on the vehicle's overall length instead of its width,
        # wildly inconsistent between e.g. a bus and a sedan).
        face_h = roof_h
        _framed_pane(group, b_fl, b_fr, t_fr, t_fl, front_enabled, front_frame_h_m, front_frame_v_m, W, face_h, win_color, Vec3(0, 1, 0))
        _framed_pane(group, b_rr, b_rl, t_rl, t_rr, rear_enabled, rear_frame_h_m, rear_frame_v_m, W, face_h, win_color, Vec3(0, -1, 0))
        # Left face's corners run REAR->FRONT (b_rl=u0, b_fl=u1) while the
        # right face's run FRONT->REAR (b_fr=u0, b_rr=u1) — passing the same
        # (frame_first_m, frame_last_m) order to both put "First" at the
        # rear on the left but the front on the right, so the two sides
        # didn't mirror (the reported bug). Swapped on the left call so
        # "First" lands at the FRONT on both sides, matching "Last" at the
        # rear on both — verified by rendering both side profiles.
        _face_panes(group, b_rl, b_fl, t_fl, t_rl, bt["num_windows"], frame_last_m, frame_first_m, frame_mid_m, frame_v_m, cabin_l, face_h, win_color, Vec3(-1, 0, 0))
        _face_panes(group, b_fr, b_rr, t_rr, t_fr, bt["num_windows"], frame_first_m, frame_last_m, frame_mid_m, frame_v_m, cabin_l, face_h, win_color, Vec3(1, 0, 0))
    else:
        # No roof tier — there's no roof edge to define a windshield
        # trapezoid against, so fall back to a flat vertical cut into the
        # cabin's own front/rear faces (spans the full body height; upright
        # rectangles, not slanted like a real windshield).
        b_fl, b_fr = Vec3(-hw, hcl, bottom_z), Vec3(hw, hcl, bottom_z)
        t_fl, t_fr = Vec3(-hw, hcl, cabin_top_z), Vec3(hw, hcl, cabin_top_z)
        b_rr, b_rl = Vec3(hw, -hcl, bottom_z), Vec3(-hw, -hcl, bottom_z)
        t_rr, t_rl = Vec3(hw, -hcl, cabin_top_z), Vec3(-hw, -hcl, cabin_top_z)

        face_h = body_h
        _framed_pane(group, b_fl, b_fr, t_fr, t_fl, front_enabled, front_frame_h_m, front_frame_v_m, W, face_h, win_color, Vec3(0, 1, 0))
        _framed_pane(group, b_rr, b_rl, t_rl, t_rr, rear_enabled, rear_frame_h_m, rear_frame_v_m, W, face_h, win_color, Vec3(0, -1, 0))
        # Same left/right u-direction mismatch as the has_roof branch above —
        # swapped on the left call so "First"/"Last" mirror correctly.
        _face_panes(group, b_rl, b_fl, t_fl, t_rl, bt["num_windows"], frame_last_m, frame_first_m, frame_mid_m, frame_v_m, cabin_l, face_h, win_color, Vec3(-1, 0, 0))
        _face_panes(group, b_fr, b_rr, t_rr, t_fr, bt["num_windows"], frame_first_m, frame_last_m, frame_mid_m, frame_v_m, cabin_l, face_h, win_color, Vec3(1, 0, 0))

    # ── Cargo container: an optional plain box sitting on the chassis top,
    # centered over the trunk's own footprint, sized as a fraction of the
    # trunk's own length/width/height — a separate visual element (not tied
    # to hood/roof), only shown when there's actually a trunk to size
    # against. ─────────────────────────────────────────────────────────
    if bt.get("container_enabled", False) and trunk_l > 1e-6:
        container_l = trunk_l * bt.get("container_length_frac", 0.9)
        container_w = W * bt.get("container_width_frac", 0.9)
        container_h = body_h * bt.get("container_height_frac", 1.5)
        container_y = -cabin_l / 2.0 - trunk_l / 2.0   # centered over the trunk's own span
        container = make_cuboid(container_w, container_l, container_h, bt.get("container_color", color))
        container.reparentTo(group)
        container.setPos(0, container_y, cabin_top_z + container_h / 2)

    # ── Lights: 3 kinds, per side, at the front and rear bumper corners —
    # main headlight (white) / taillight (red), plus a smaller orange
    # indicator right at the outer corner, outboard of the main light.
    # Indicator size is shared front/rear (one pair of fractions, not two).
    H_total = clearance + body_h + roof_h
    front_light_w = W * bt["front_light_width_frac"]
    front_light_h = H_total * bt["front_light_height_frac"]
    rear_light_w = W * bt["rear_light_width_frac"]
    rear_light_h = H_total * bt["rear_light_height_frac"]
    front_ind_w = rear_ind_w = W * bt["indicator_width_frac"]
    front_ind_h = rear_ind_h = H_total * bt["indicator_height_frac"]
    light_thick = 0.02
    front_y = cabin_l / 2 + hood_l
    rear_y = -cabin_l / 2 - trunk_l
    front_z = bottom_z + body_h * bt["hood_height_frac"] * 0.5
    rear_z = bottom_z + body_h * bt["trunk_height_frac"] * 0.5
    ind_color = bt["indicator_color"]

    for side in (-1, 1):
        front_ind_x = side * (W / 2 - front_ind_w / 2)
        front_main_x = side * (W / 2 - front_ind_w - front_ind_w * 0.3 - front_light_w / 2)
        rear_ind_x = side * (W / 2 - rear_ind_w / 2)
        rear_main_x = side * (W / 2 - rear_ind_w - rear_ind_w * 0.3 - rear_light_w / 2)

        front_main = make_cuboid(front_light_w, light_thick, front_light_h, bt["light_color_front"])
        front_main.reparentTo(group)
        front_main.setPos(front_main_x, front_y + light_thick / 2, front_z)

        front_ind = make_cuboid(front_ind_w, light_thick, front_ind_h, ind_color)
        front_ind.reparentTo(group)
        front_ind.setPos(front_ind_x, front_y + light_thick / 2, front_z)

        rear_main = make_cuboid(rear_light_w, light_thick, rear_light_h, bt["light_color_rear"])
        rear_main.reparentTo(group)
        rear_main.setPos(rear_main_x, rear_y - light_thick / 2, rear_z)

        rear_ind = make_cuboid(rear_ind_w, light_thick, rear_ind_h, ind_color)
        rear_ind.reparentTo(group)
        rear_ind.setPos(rear_ind_x, rear_y - light_thick / 2, rear_z)

    return group


def build_wheel_visual(bp: dict) -> NodePath:
    """A beveled tire + 6-spoke rim (make_wheel), built along local Z then
    rolled 90° about Y so its axis lies along local X (the wheel's axle
    direction, wheel_axle_cs=(1,0,0) in wheeled.py) — Panda's roll (R)
    rotates about the node's local Y, which maps the Z axis onto X at
    R=90. Bevel/rim proportions come from body_template when present
    (per-vehicle appearance), else make_wheel's own defaults."""
    bt = bp.get("body_template", {})
    kwargs = {}
    # `.get(key) is not None` rather than `key in bt` — a saved blueprint can
    # have the key present but explicitly null (e.g. from a bulk data-entry
    # tool leaving a blank cell as a literal null instead of omitting the
    # key); that should still fall through to make_wheel's own default, not
    # pass None straight into it and crash the numeric comparisons inside.
    if bt.get("tyre_bevel_frac") is not None:
        kwargs["bevel_frac"] = bt["tyre_bevel_frac"]
    if bt.get("rim_size_frac") is not None:
        kwargs["rim_size_frac"] = bt["rim_size_frac"]
    if bt.get("rim_color") is not None:
        kwargs["rim_color"] = bt["rim_color"]
    vis = make_wheel(bp["wheel_radius"], bp["wheel_width"], **kwargs)
    vis.setR(90)
    return vis


def build_mannequin_visual(height: float = 1.75, color=(0.8, 0.7, 0.55, 1.0)) -> NodePath:
    """A basic human-proportioned mannequin (torso + head + arm/leg
    cylinders) from existing primitives — no pedestrian Actor/physics class
    exists yet (still deferred, see agent-files/AGENT-INSTRUCTIONS.md), this
    is just the placeholder visual, previewable now via the WORLD section's
    demo-object drop. Vertically centered at the origin, matching every
    other primitive in sim/visuals/primitives.py (half the height above,
    half below z=0) — not feet-at-zero — so callers can treat it exactly
    like the other demo-object shapes (position = center, not base)."""
    leg_h, torso_h, head_r = height * 0.48, height * 0.34, height * 0.09
    leg_r, torso_r, arm_r = height * 0.05, height * 0.11, height * 0.035

    group = NodePath("mannequin")

    for side in (-1, 1):
        leg = make_cylinder(leg_r, leg_h, 12, color)
        leg.reparentTo(group)
        leg.setPos(side * torso_r * 0.5, 0, leg_h / 2)

    torso = make_cylinder(torso_r, torso_h, 16, color)
    torso.reparentTo(group)
    torso.setPos(0, 0, leg_h + torso_h / 2)

    arm_h = torso_h * 0.95
    for side in (-1, 1):
        arm = make_cylinder(arm_r, arm_h, 10, color)
        arm.reparentTo(group)
        arm.setPos(side * (torso_r + arm_r + 0.01), 0, leg_h + torso_h - arm_h / 2)

    head = make_sphere(head_r, 16, 10, color)
    head.reparentTo(group)
    head.setPos(0, 0, leg_h + torso_h + head_r)

    group.setZ(-height / 2)   # re-center: built feet-at-zero above, shift down by half height
    return group
