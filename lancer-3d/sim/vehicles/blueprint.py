"""Vehicle blueprint schema + starter presets (PLAN.md Phase 1).

Every wheeled vehicle (3/4/6/8/10-wheel — anything except the legacy 2-wheel
balance bike) shares one flat schema, generalized over an `axles` list (see
wheel_rig.py) and a single `vclass = "wheeled"` — `WheeledActor` doesn't care
about the exact axle count/topology, it just iterates whatever's in `axles`.
Articulated vehicles and pedestrians use their own schemas (see
articulated.py, pedestrian.py) — still deliberately flat rather than
PLAN.md's full multi-unit `units[]` schema; that widening is follow-up work.

`dims` holds only `length`/`width` — there is no separate `dims.height`; the
vehicle's total height is `total_height()` below (ground_clearance +
body_height + roof_height), the single source of truth every physics/
geometry consumer reads.

2026-07-17 fleet cleanup (per a reference silhouette sheet): two-wheelers
(motorcycle/scooter/bicycle) dropped entirely — `wheeled_2`/`TwoWheelActor`
stay real, working code (sim/vehicles/two_wheel.py), just unused by any
shipped preset. Presets below match that sheet one-to-one.

2026-07-17 BLUEPRINT/EXTERNALS reorg (3rd pass, same day, per a hand-drawn
mockup): several schema changes at once —
  - Axles: each axle now stores `wheel_count` (1/2/4) + a single
    `lateral_offset` (meters) instead of an explicit per-wheel list — see
    `_axle`/`axle_wheel_specs` below. `vclass` collapses to one generic
    `"wheeled"` for every non-2-wheel/pedestrian/articulated blueprint (the
    old wheeled_3/4/6 split only ever existed to pick a UI wheel-count
    default, never affected physics/actor selection — see factory.py).
    `AXLE_CONFIGS` is a set of quick-pick axle-count templates
    ("2+4" = a 2-wheel front axle + a 4-wheel/dual rear axle).
  - Roof: `roof_height` (absolute meters) -> `roof_height_ratio` (a RATIO of
    body_height; 1.0 = roof as tall as the body itself). `roof_offset_frac`
    (fraction of the front/rear gap) -> `roof_offset_m` (direct meters).
  - Windshields: no longer independently sized. Front windshield is the
    trapezoid between the hood's rear-top edge (or the body's own top-front
    edge if there's no hood) and the roof's front edge; rear is the mirror.
    The editable knobs are `front/rear_windshield_frame_h` (meters, cut from
    the left/right sides) and `front/rear_windshield_frame_v` (meters, cut
    from the top/bottom) — independent horizontal/vertical frame widths,
    replacing both last pass's explicit width/height fields and the pass
    before that's single equal-on-all-sides frame. `front/rear_windshield_
    enabled` (bool) replaces "set width to 0" as the on/off switch, since
    the shape is no longer independently sized. When there's no roof tier
    at all (slab-sided vans/buses/cabriolets), this degrades to the flat
    cabin-face cut used previously — the hood/roof trapezoid definition
    doesn't apply without a roof edge to define its top.
  - Container: `container_length/width/y` (absolute meters) -> `enabled`
    (bool) + `length/width/height_frac` (fractions of the TRUNK's own
    length/body-width/body-height) — only renders when a trunk exists.
  - Lights: front/rear indicator fields merged into one shared
    `indicator_width_frac`/`indicator_height_frac` (same size both ends).
  - Wheels: new `rim_color` (previously fixed to make_wheel's own default).
  - hood/trunk `*_height_frac` unchanged in meaning (0 = tapers to a point
    at the tip, 1 = no taper/full body height) — the UI just labels it
    "Taper" now.
"""

from __future__ import annotations

import math

from sim.io import store

_KIND = "vehicles"

# Shared field defaults for body_template — every preset below overrides
# only what makes it different, via _body(), so no preset can accidentally
# omit a field build_car_body_visual requires.
_DEFAULT_BODY_TEMPLATE = {
    "hood_frac": 0.0, "trunk_frac": 0.0,
    # "Taper" in the UI: 1.0 = no taper (tip is full body height, flat),
    # 0.0 = fully tapered to a point at the tip.
    "hood_height_frac": 0.5, "trunk_height_frac": 0.5,
    # roof_h = body_height * roof_height_ratio; 0 = no separate roof tier
    # (the body's own top is the roofline — a slab-sided van/bus/truck).
    "roof_height_ratio": 0.0,
    "roof_length_frac": 0.7, "roof_width_frac": 0.85, "roof_offset_m": 0.0,
    # Windshields fill the ENTIRE available trapezoid (hood/body top edge up
    # to the roof's front/rear edge) minus this frame, cut equally from all
    # 4 sides — not an independently sized rectangle. *_enabled is the on/
    # off switch (a frame value alone can't express "no windshield here").
    "front_windshield_enabled": True, "front_windshield_frame_h": 0.10, "front_windshield_frame_v": 0.10,
    "rear_windshield_enabled": True, "rear_windshield_frame_h": 0.10, "rear_windshield_frame_v": 0.10,
    "num_windows": 2,
    # Side-window pillars: first/last are the outer edge->pane gaps, mid is
    # the mullion between adjacent panes (all meters). glass_frame is the
    # shared top/bottom inset for side windows only (see build_car_body_visual).
    "window_frame_first": 0.05, "window_frame_last": 0.05, "window_frame_mid": 0.04,
    "glass_frame": 0.03,
    "window_color": (0.55, 0.65, 0.75, 1.0),
    # Optional per-block color overrides — None inherits the main body color
    # (bp["color"]), so every preset that leaves them None is unchanged. Set
    # any to an (r,g,b,a) tuple to paint that block independently.
    "hood_color": None, "cabin_color": None, "trunk_color": None, "roof_color": None,
    "light_color_front": (0.95, 0.95, 0.9, 1.0),
    "light_color_rear": (0.85, 0.1, 0.1, 1.0),
    "front_light_width_frac": 0.05, "front_light_height_frac": 0.12,
    "rear_light_width_frac": 0.05, "rear_light_height_frac": 0.12,
    "indicator_color": (1.0, 0.55, 0.0, 1.0),
    # Shared front/rear indicator size (was two independent pairs).
    "indicator_width_frac": 0.025, "indicator_height_frac": 0.08,
    "tyre_bevel_frac": 0.15,
    # rim_size_frac: rim's own outer radius as a fraction of the tyre's
    # visible radius — 1.0 = rim reaches the tyre's inner face (no
    # sidewall showing beyond the bevel), 0.0 = no rim, bare dark tyre.
    "rim_size_frac": 1.0,
    "rim_color": (0.72, 0.72, 0.75, 1.0),
    # Cargo container — sized as a FRACTION of the trunk's own footprint
    # (trunk length / body width / body height), centered over the trunk on
    # the chassis top. Only rendered when enabled AND trunk_frac > 0 — a
    # container needs a trunk to be "a fraction of".
    "container_enabled": False,
    "container_length_frac": 0.9, "container_width_frac": 0.9, "container_height_frac": 1.5,
    "container_color": (0.55, 0.15, 0.55, 1.0),
}


def _body(body_height: float, **overrides) -> dict:
    bt = dict(_DEFAULT_BODY_TEMPLATE)
    bt["body_height"] = body_height
    bt.update(overrides)
    return bt


# Fixed spacing (meters) between the outer and inner tyre centers on a
# 4-wheel (dual) axle side — a single `lateral_offset` per axle only
# positions the OUTER wheel; the inner one sits this far further in, not
# independently edited (per the simplified one-value-per-axle UI).
_DUAL_WHEEL_GAP = 0.30


def _axle(y_frac: float, wheel_count: int, lateral_offset: float = 0.0,
          steer: bool = False, driven: bool = False) -> dict:
    """One axle: `y_frac` is its position as a fraction of body length from
    the FRONT (0 = front bumper, 1 = rear bumper). `wheel_count` is 1
    (single centered wheel), 2 (one each side), or 4 (dual each side).
    `lateral_offset` is meters from "outer tyre edge flush with the body
    side" for the OUTERMOST wheel on each side (0 = flush; positive pushes
    it further outward — the wheel pokes past the body, needed since this
    app's box bodies have no fender-flare cutout; negative tucks it
    inward). Unused when wheel_count == 1 (a single centered wheel)."""
    return {"y_frac": y_frac, "wheel_count": wheel_count, "lateral_offset": lateral_offset,
            "steer": steer, "driven": driven}


def axle_wheel_specs(wheel_count: int, lateral_offset: float) -> list[dict]:
    """Expands an axle's wheel_count + lateral_offset into concrete
    {"side": -1|0|1, "offset": meters} wheel specs — the shape
    wheel_rig.py/geometry.py actually mount/draw wheels from. `offset` here
    keeps the old "meters from flush" meaning per wheel (same as
    `lateral_offset` for the outer wheel; the inner wheel of a dual axle
    sits `_DUAL_WHEEL_GAP` closer to center)."""
    if wheel_count == 1:
        return [{"side": 0, "offset": 0.0}]
    if wheel_count == 2:
        return [{"side": -1, "offset": lateral_offset}, {"side": 1, "offset": lateral_offset}]
    if wheel_count == 4:
        inner = lateral_offset - _DUAL_WHEEL_GAP
        return [{"side": -1, "offset": lateral_offset}, {"side": -1, "offset": inner},
                {"side": 1, "offset": inner}, {"side": 1, "offset": lateral_offset}]
    raise ValueError(f"unsupported wheel_count {wheel_count!r} (expected 1, 2, or 4)")


def roof_height(bt: dict) -> float:
    """The roof tier's absolute height in meters — body_height *
    roof_height_ratio. A small helper so geometry.py/blueprint.py never
    duplicate this one-line multiplication."""
    return bt["body_height"] * bt["roof_height_ratio"]


def total_height(bp: dict) -> float:
    """The vehicle's real total height — ground_clearance + body_height +
    roof_height — the one place every physics/geometry consumer (chassis
    collision shape, wheel mount height, spawn target height, visual body
    position) reads from, so there's no separate `dims.height` that can
    silently drift out of sync with body_template edits."""
    bt = bp["body_template"]
    return bp.get("ground_clearance", 0.0) + bt["body_height"] + roof_height(bt)


def com_height_above_ground(bp: dict) -> float:
    """Height (meters, above the ground plane) of the intended center-of-mass
    bias point — NOT the collision box's own centroid anymore. The collision
    box is a FIXED shape spanning the real vehicle silhouette (ground/tire-
    bottom to roof top; see wheeled.py's `_BOX_LOCAL_Z`), unaffected by
    `com_drop`/`com_offset_x`/`com_offset_y`. Those three fields instead
    position a small hidden "ballast" shape inside the compound body
    (wheeled.py's `set_debug_visual`/`__init__`) that biases Bullet's own
    mass/inertia distribution without moving the box — so this label reports
    the ballast's intended world height: the box's own centroid
    (`total_height/2`, always) minus `com_drop`. Lower is more rollover-
    resistant; see the SUSPENSION panel's roll_influence field for the other
    half of that story."""
    return total_height(bp) / 2.0 - bp.get("com_drop", 0.0)


# All dims in meters. Forward = local +Y, right = local +X, up = local +Z
# (Panda3D's own default convention), matching sim/vehicles/*.py.
PRESETS: dict[str, dict] = {
    "sedan": {
        "vclass": "wheeled",
        # Real-world reference: Toyota Camry / Honda Accord / VW Passat
        # class mid-size sedan.
        "dims": {"length": 4.88, "width": 1.84},
        "mass": 1580.0,
        "com_drop": 0.345,
        "wheel_radius": 0.33,
        "wheel_width": 0.215,
        "ground_clearance": 0.15,
        "axles": [
            _axle(0.2111, 2, 0.1675, steer=True, driven=False),
            _axle(0.7889, 2, 0.1675, steer=False, driven=True),
        ],
        "suspension": {
            "stiffness": 42.0, "damping_compression": 4.6, "damping_relaxation": 2.4,
            "max_travel_cm": 38.0, "friction_slip": 105.0, "roll_influence": 0.10,
        },
        "powertrain": {
            "max_engine_force": 5500.0, "max_brake_force": 15000.0,
            "max_steer_deg": 32.0, "top_speed": 51.8,
        },
        # 3-box sedan: hood 22% / cabin 48% / trunk 30% (real proportions).
        "body_template": _body(0.95, roof_height_ratio=0.3684,
            hood_frac=0.22, trunk_frac=0.30, hood_height_frac=0.5, trunk_height_frac=0.65,
            roof_length_frac=0.68, roof_width_frac=0.85, roof_offset_m=-0.075,
            front_windshield_frame_h=0.08, front_windshield_frame_v=0.08, rear_windshield_frame_h=0.08, rear_windshield_frame_v=0.08, num_windows=2),
        "color": (0.72, 0.16, 0.16, 1.0),
    },
    "hatchback": {
        "vclass": "wheeled",
        # Real-world reference: VW Golf / Ford Focus / Honda Fit class
        # compact hatchback — minimal hood/trunk, a large glasshouse
        # spanning nearly the whole cabin.
        "dims": {"length": 4.3, "width": 1.8},
        "mass": 1350.0,
        "com_drop": 0.33,
        "wheel_radius": 0.316,
        "wheel_width": 0.205,
        "ground_clearance": 0.14,
        "axles": [
            _axle(0.1930, 2, 0.1625, steer=True, driven=False),
            _axle(0.8070, 2, 0.1625, steer=False, driven=True),
        ],
        "suspension": {
            "stiffness": 40.0, "damping_compression": 4.4, "damping_relaxation": 2.3,
            "max_travel_cm": 36.0, "friction_slip": 100.0, "roll_influence": 0.10,
        },
        "powertrain": {
            "max_engine_force": 4300.0, "max_brake_force": 13000.0,
            "max_steer_deg": 34.0, "top_speed": 58.0,
        },
        "body_template": _body(1.02, roof_height_ratio=0.3431,
            hood_frac=0.16, trunk_frac=0.08, hood_height_frac=0.55, trunk_height_frac=0.85,
            roof_length_frac=0.85, roof_width_frac=0.88, roof_offset_m=-0.0123,
            front_windshield_frame_h=0.08, front_windshield_frame_v=0.08, rear_windshield_frame_h=0.08, rear_windshield_frame_v=0.08, num_windows=2,
            front_light_width_frac=0.055, front_light_height_frac=0.13,
            rear_light_width_frac=0.055, rear_light_height_frac=0.16),
        "color": (0.68, 0.68, 0.72, 1.0),
    },
    "suv": {
        "vclass": "wheeled",
        # Real-world reference: Toyota RAV4 / Honda CR-V class mid-size
        # crossover SUV — taller roofline, higher ground clearance, a big
        # glasshouse extending nearly to the tailgate.
        "dims": {"length": 4.65, "width": 1.86},
        "mass": 1650.0,
        "com_drop": 0.395,
        "wheel_radius": 0.362,
        "wheel_width": 0.225,
        "ground_clearance": 0.20,
        "axles": [
            _axle(0.2108, 2, 0.1725, steer=True, driven=False),
            _axle(0.7892, 2, 0.1725, steer=False, driven=True),
        ],
        "suspension": {
            # roll_influence between the sedan's and pickup's — taller than
            # a sedan but with a wider track and lower mass than a pickup.
            "stiffness": 40.0, "damping_compression": 4.7, "damping_relaxation": 2.5,
            "max_travel_cm": 42.0, "friction_slip": 108.0, "roll_influence": 0.085,
        },
        "powertrain": {
            "max_engine_force": 5600.0, "max_brake_force": 15000.0,
            "max_steer_deg": 32.0, "top_speed": 52.0,
        },
        "body_template": _body(1.14, roof_height_ratio=0.3070,
            hood_frac=0.18, trunk_frac=0.10, hood_height_frac=0.55, trunk_height_frac=0.85,
            roof_length_frac=0.80, roof_width_frac=0.90, roof_offset_m=-0.0167,
            front_windshield_frame_h=0.08, front_windshield_frame_v=0.08, rear_windshield_frame_h=0.08, rear_windshield_frame_v=0.08, num_windows=3,
            front_light_width_frac=0.055, front_light_height_frac=0.11,
            rear_light_width_frac=0.05, rear_light_height_frac=0.16,
            indicator_height_frac=0.07),
        "color": (0.60, 0.62, 0.66, 1.0),
    },
    "sports": {
        "vclass": "wheeled",
        # Real-world reference: Porsche 911 / Mazda MX-5 / Corvette class
        # low, wide two-seater — very long hood, short front-biased cabin
        # roof, flat rear deck (no trunk lid), very low center of mass.
        "dims": {"length": 4.5, "width": 1.85},
        "mass": 1450.0,
        "com_drop": 0.30,
        "wheel_radius": 0.34,
        "wheel_width": 0.25,
        "ground_clearance": 0.11,
        "axles": [
            _axle(0.2278, 2, 0.185, steer=True, driven=False),
            _axle(0.7722, 2, 0.185, steer=False, driven=True),
        ],
        "suspension": {
            # Firmer than the sedan's but NOT as stiff/low-travel as a
            # first pass tried — that (stiffness 58, max_travel_cm 24)
            # caused a resonant wheel-hop under sustained full throttle
            # that eventually launched the chassis off the ground (root-
            # caused via bisection to max_engine_force, see powertrain
            # below). roll_influence tuned to 0.03 — the widened track
            # (see axles) needed it lower than an initial 0.045/0.08.
            "stiffness": 44.0, "damping_compression": 4.8, "damping_relaxation": 2.6,
            "max_travel_cm": 34.0, "friction_slip": 130.0, "roll_influence": 0.03,
        },
        "powertrain": {
            # Lower than a literal mass*accel derivation (8400N) — that
            # built a resonant suspension wheel-hop over ~5s of full
            # throttle that eventually launched the chassis (isolated via
            # bisection). 6200N still reaches ~34 m/s in 5s with a real
            # stability margin.
            "max_engine_force": 6200.0, "max_brake_force": 16000.0,
            "max_steer_deg": 30.0, "top_speed": 75.0,
        },
        # Long hood (38%), no trunk at all (flat rear deck), a short roof
        # biased hard toward the FRONT of the remaining cabin.
        "body_template": _body(0.95, roof_height_ratio=0.2105,
            hood_frac=0.38, trunk_frac=0.0, hood_height_frac=0.5,
            roof_length_frac=0.45, roof_width_frac=0.76, roof_offset_m=0.3836,
            front_windshield_frame_h=0.06, front_windshield_frame_v=0.06, rear_windshield_frame_h=0.10, rear_windshield_frame_v=0.10, num_windows=1,
            window_color=(0.4, 0.48, 0.58, 1.0),
            front_light_width_frac=0.07, front_light_height_frac=0.10,
            rear_light_width_frac=0.09, rear_light_height_frac=0.10,
            indicator_width_frac=0.03, indicator_height_frac=0.06),
        "color": (0.75, 0.08, 0.06, 1.0),
    },
    "pickup": {
        "vclass": "wheeled",
        # Real-world reference: Ford F-150 SuperCrew / Toyota Tundra
        # CrewMax / Silverado 1500 Crew Cab class full-size pickup.
        "dims": {"length": 5.89, "width": 2.03},
        "mass": 2300.0,
        # A literal CoM-height derivation gave 0.495 here, past a real
        # stability cliff for this mass/suspension combo (even sitting
        # still with zero throttle it pitched over within ~1s). 0.35 is
        # the highest value confirmed stable at rest and under full
        # throttle.
        "com_drop": 0.35,
        "wheel_radius": 0.40,
        "wheel_width": 0.265,
        "ground_clearance": 0.24,
        "axles": [
            _axle(0.1868, 2, 0.1925, steer=True, driven=False),
            _axle(0.8132, 2, 0.1925, steer=False, driven=True),
        ],
        "suspension": {
            # roll_influence lower than the sedan's (not higher) — a taller,
            # heavier vehicle needs LESS cornering-force-to-roll coupling in
            # Bullet's model to stay stable, not more.
            "stiffness": 36.0, "damping_compression": 4.9, "damping_relaxation": 2.6,
            "max_travel_cm": 46.0, "friction_slip": 112.0, "roll_influence": 0.08,
        },
        "powertrain": {
            "max_engine_force": 9000.0, "max_brake_force": 19500.0,
            "max_steer_deg": 28.0, "top_speed": 48.0,
        },
        # Tall flat hood, a short cab (the roof only covers a FRONT-biased
        # slice of cabin_l — roof_length_frac 0.55 + a positive roof_offset_m
        # — leaving the rest of cabin_l exposed as a flat open bed), and a
        # short low-walled tailgate (trunk wedge tapering down).
        "body_template": _body(1.26, roof_height_ratio=0.3571,
            hood_frac=0.25, trunk_frac=0.30, hood_height_frac=0.85, trunk_height_frac=0.2,
            roof_length_frac=0.55, roof_width_frac=0.92, roof_offset_m=0.4175,
            front_windshield_frame_h=0.08, front_windshield_frame_v=0.08, rear_windshield_frame_h=0.08, rear_windshield_frame_v=0.08, num_windows=2),
        "color": (0.25, 0.35, 0.55, 1.0),
    },
    "micro": {
        "vclass": "wheeled",
        # Real-world reference: Smart Fortwo / kei-car class — very short,
        # tall-for-its-length 2-box city car.
        "dims": {"length": 2.7, "width": 1.6},
        "mass": 750.0,
        "com_drop": 0.28,
        "wheel_radius": 0.28,
        "wheel_width": 0.165,
        "ground_clearance": 0.13,
        "axles": [
            _axle(0.20, 2, 0.16, steer=True, driven=False),
            _axle(0.80, 2, 0.16, steer=False, driven=True),
        ],
        "suspension": {
            "stiffness": 34.0, "damping_compression": 3.8, "damping_relaxation": 2.1,
            "max_travel_cm": 30.0, "friction_slip": 90.0, "roll_influence": 0.10,
        },
        "powertrain": {
            "max_engine_force": 1900.0, "max_brake_force": 6800.0,
            "max_steer_deg": 38.0, "top_speed": 27.0,
        },
        # Short hood, no separate trunk, a tall roof spanning most of the
        # (very short) cabin.
        "body_template": _body(0.85, roof_height_ratio=0.4706,
            hood_frac=0.20, trunk_frac=0.0, hood_height_frac=0.6,
            roof_length_frac=0.75, roof_width_frac=0.85, roof_offset_m=0.0,
            front_windshield_frame_h=0.08, front_windshield_frame_v=0.08, rear_windshield_frame_h=0.08, rear_windshield_frame_v=0.08, num_windows=1),
        "color": (0.85, 0.55, 0.15, 1.0),
    },
    "cabriolet": {
        "vclass": "wheeled",
        # Real-world reference: Ford Mustang Convertible / BMW 4-Series
        # Cabrio class mid-size convertible — no roof at all (top down).
        "dims": {"length": 4.6, "width": 1.85},
        "mass": 1600.0,
        "com_drop": 0.32,
        "wheel_radius": 0.33,
        "wheel_width": 0.225,
        "ground_clearance": 0.14,
        "axles": [
            _axle(0.22, 2, 0.175, steer=True, driven=False),
            _axle(0.78, 2, 0.175, steer=False, driven=True),
        ],
        "suspension": {
            "stiffness": 40.0, "damping_compression": 4.5, "damping_relaxation": 2.4,
            "max_travel_cm": 36.0, "friction_slip": 112.0, "roll_influence": 0.07,
        },
        "powertrain": {
            "max_engine_force": 6100.0, "max_brake_force": 15700.0,
            "max_steer_deg": 30.0, "top_speed": 60.0,
        },
        # roof_height_ratio=0 (default): no roof tier at all (the top is
        # down) — the low windshield glass is cut straight into the cabin
        # box's own flat vertical face. No trunk taper (smooth tail), no
        # rear glass (flat deck).
        "body_template": _body(1.0,
            hood_frac=0.25, trunk_frac=0.0, hood_height_frac=0.55,
            front_windshield_frame_h=0.06, front_windshield_frame_v=0.06, rear_windshield_enabled=False, num_windows=0),
        "color": (0.85, 0.15, 0.20, 1.0),
    },
    "jeep": {
        "vclass": "wheeled",
        # Real-world reference: Jeep Wrangler class boxy off-roader — a
        # long flat hood, a short cabin biased toward the REAR (a gap of
        # plain fender between the hood and the boxy cab), big tires,
        # high clearance.
        "dims": {"length": 4.3, "width": 1.9},
        "mass": 1750.0,
        "com_drop": 0.30,
        "wheel_radius": 0.38,
        "wheel_width": 0.245,
        "ground_clearance": 0.28,
        "axles": [
            _axle(0.19, 2, 0.185, steer=True, driven=False),
            _axle(0.81, 2, 0.185, steer=False, driven=True),
        ],
        "suspension": {
            "stiffness": 38.0, "damping_compression": 4.6, "damping_relaxation": 2.5,
            "max_travel_cm": 44.0, "friction_slip": 105.0, "roll_influence": 0.08,
        },
        "powertrain": {
            "max_engine_force": 4900.0, "max_brake_force": 14000.0,
            "max_steer_deg": 32.0, "top_speed": 45.0,
        },
        "body_template": _body(1.1, roof_height_ratio=0.4091,
            hood_frac=0.38, trunk_frac=0.0, hood_height_frac=0.85,
            roof_length_frac=0.55, roof_width_frac=0.92, roof_offset_m=-0.3599,
            front_windshield_frame_h=0.08, front_windshield_frame_v=0.08, rear_windshield_frame_h=0.08, rear_windshield_frame_v=0.08, num_windows=1),
        "color": (0.30, 0.42, 0.22, 1.0),
    },
    "minivan": {
        "vclass": "wheeled",
        # Real-world reference: Honda Odyssey / Toyota Sienna class
        # minivan — tiny hood, one huge single-box glasshouse spanning
        # almost the entire cabin.
        "dims": {"length": 5.1, "width": 1.98},
        "mass": 2000.0,
        "com_drop": 0.36,
        "wheel_radius": 0.34,
        "wheel_width": 0.21,
        "ground_clearance": 0.15,
        "axles": [
            _axle(0.19, 2, 0.17, steer=True, driven=False),
            _axle(0.81, 2, 0.17, steer=False, driven=True),
        ],
        "suspension": {
            "stiffness": 38.0, "damping_compression": 4.8, "damping_relaxation": 2.6,
            "max_travel_cm": 40.0, "friction_slip": 108.0, "roll_influence": 0.08,
        },
        "powertrain": {
            "max_engine_force": 5600.0, "max_brake_force": 18000.0,
            "max_steer_deg": 30.0, "top_speed": 50.0,
        },
        "body_template": _body(1.15, roof_height_ratio=0.4783,
            hood_frac=0.10, trunk_frac=0.0, hood_height_frac=0.5,
            roof_length_frac=0.92, roof_width_frac=0.92, roof_offset_m=-0.0092,
            front_windshield_frame_h=0.08, front_windshield_frame_v=0.08, rear_windshield_frame_h=0.08, rear_windshield_frame_v=0.08, num_windows=3),
        "color": (0.55, 0.58, 0.62, 1.0),
    },
    "tuktuk": {
        "vclass": "wheeled",
        # Real-world reference: Bajaj RE / Piaggio Ape class 3-wheeled
        # passenger auto rickshaw / tuk-tuk — single front wheel under a
        # rounded nose cowl, tall canopy over the passenger cabin, open
        # sides (no glass). (Replaces the old separate trike/auto_rickshaw
        # presets — one 3-wheeler template per the fleet cleanup.)
        "dims": {"length": 2.64, "width": 1.3},
        "mass": 425.0,
        # A literal CoM-height derivation wouldn't even drive straight (5m
        # vs 29m in 5s of full throttle) — 0.10 confirmed stable through
        # drive/corner/brake.
        "com_drop": 0.10,
        "wheel_radius": 0.20,
        "wheel_width": 0.10,
        "ground_clearance": 0.17,
        "axles": [
            _axle(0.1212, 1, steer=True, driven=False),
            _axle(0.8788, 2, 0.11, steer=False, driven=True),
        ],
        "suspension": {
            # Low roll_influence — a single front wheel gives that axle
            # zero lateral resistance of its own, making the whole class
            # more rollover-prone than 4/6-wheelers.
            "stiffness": 26.0, "damping_compression": 3.6, "damping_relaxation": 2.0,
            "max_travel_cm": 26.0, "friction_slip": 85.0, "roll_influence": 0.05,
        },
        "powertrain": {
            "max_engine_force": 650.0, "max_brake_force": 2100.0,
            "max_steer_deg": 40.0, "top_speed": 18.0,
        },
        # Canopy biased rearward over the passengers (negative roof_offset_m);
        # rounded cowl = a steeply-tapered hood; small tapered rear engine
        # cover. No side glass — open-sided.
        "body_template": _body(0.98, roof_height_ratio=0.5612,
            hood_frac=0.25, trunk_frac=0.10, hood_height_frac=0.4, trunk_height_frac=0.6,
            roof_length_frac=0.75, roof_width_frac=0.95, roof_offset_m=-0.0644,
            front_windshield_frame_h=0.05, front_windshield_frame_v=0.05, rear_windshield_enabled=False,
            num_windows=0, glass_frame=0.02),
        "color": (0.95, 0.80, 0.05, 1.0),
    },
    "bus_large": {
        "vclass": "wheeled",
        # Real-world reference: New Flyer Xcelsior / Mercedes Citaro rigid
        # class single-deck 12 m city transit bus — 2-axle (not
        # articulated), dual rear wheels, long wheelbase, continuous
        # passenger-window strip. (Renamed from city_bus.)
        "dims": {"length": 12.2, "width": 2.55},
        "mass": 12000.0,
        "com_drop": 0.30,
        "wheel_radius": 0.51,
        "wheel_width": 0.30,
        "ground_clearance": 0.25,
        "axles": [
            _axle(0.25, 2, 0.21, steer=True, driven=False),
            _axle(0.75, 4, 0.21, steer=False, driven=True),
        ],
        "suspension": {
            # The wide track and long wheelbase help offset the height, so
            # roll_influence sits a bit higher than the narrower vehicles
            # despite similar overall height.
            "stiffness": 50.0, "damping_compression": 6.0, "damping_relaxation": 3.2,
            "max_travel_cm": 38.0, "friction_slip": 135.0, "roll_influence": 0.08,
        },
        "powertrain": {
            # applyEngineForce is called per DRIVEN WHEEL, not divided —
            # with 4 driven wheels a literal mass*accel derivation (12000N)
            # came out ~40% of the target accel in practice; doubled
            # empirically against the actual achieved speed/distance.
            "max_engine_force": 24000.0, "max_brake_force": 40000.0,
            "max_steer_deg": 35.0, "top_speed": 22.0,
        },
        "body_template": _body(2.95,
            front_windshield_frame_h=0.10, front_windshield_frame_v=0.10, rear_windshield_frame_h=0.10, rear_windshield_frame_v=0.10, num_windows=6,
            glass_frame=0.05, window_frame_first=0.06, window_frame_last=0.06, window_frame_mid=0.05),
        "color": (0.85, 0.75, 0.15, 1.0),
    },
    "bus_small": {
        "vclass": "wheeled",
        # Real-world reference: a ~7.5 m shuttle/minibus (e.g. Ford
        # Transit-chassis shuttle bus) — same cab-over slab silhouette as
        # bus_large but shorter, and a normal single-tire rear axle (no
        # dual wheels).
        "dims": {"length": 7.5, "width": 2.4},
        "mass": 6500.0,
        "com_drop": 0.27,
        "wheel_radius": 0.45,
        "wheel_width": 0.27,
        "ground_clearance": 0.22,
        "axles": [
            _axle(0.22, 2, 0.18, steer=True, driven=False),
            _axle(0.82, 2, 0.18, steer=False, driven=True),
        ],
        "suspension": {
            "stiffness": 44.0, "damping_compression": 5.2, "damping_relaxation": 2.8,
            "max_travel_cm": 34.0, "friction_slip": 120.0, "roll_influence": 0.08,
        },
        "powertrain": {
            # Doubled from a literal mass*accel derivation (7800N) — that
            # settled to a near-dead-stop within a second despite full
            # throttle and confirmed wheel contact/grip (isolated via
            # direct velocity/engine-force instrumentation, not just the
            # smoke assertion); 16000N reaches a clean 13m+ in the smoke
            # test's 5s window with real margin.
            "max_engine_force": 16000.0, "max_brake_force": 32500.0,
            "max_steer_deg": 32.0, "top_speed": 20.0,
        },
        "body_template": _body(2.6,
            front_windshield_frame_h=0.08, front_windshield_frame_v=0.08, rear_windshield_frame_h=0.08, rear_windshield_frame_v=0.08, num_windows=4,
            glass_frame=0.04, window_frame_first=0.05, window_frame_last=0.05, window_frame_mid=0.04),
        "color": (0.20, 0.55, 0.70, 1.0),
    },
    "van": {
        "vclass": "wheeled",
        # Real-world reference: Ford Transit-250 / Mercedes Sprinter class
        # full-size cargo van — tall single-volume box, tiny hood, no rear
        # glass (solid cargo doors), no side windows (cargo area is blind).
        "dims": {"length": 5.9, "width": 2.05},
        "mass": 2400.0,
        # Same com_drop instability cliff noted on other tall presets — a
        # literal derivation (0.595) launched the chassis vertically even
        # at rest; 0.38 is confirmed stable at rest, full throttle, and
        # cornering.
        "com_drop": 0.38,
        "wheel_radius": 0.356,
        "wheel_width": 0.235,
        "ground_clearance": 0.17,
        "axles": [
            _axle(0.1822, 2, 0.1775, steer=True, driven=False),
            _axle(0.8178, 2, 0.1775, steer=False, driven=True),
        ],
        "suspension": {
            # Low roll_influence — a very tall (2.55 m) box on a
            # relatively narrow track is genuinely rollover-prone.
            "stiffness": 38.0, "damping_compression": 5.0, "damping_relaxation": 2.7,
            "max_travel_cm": 40.0, "friction_slip": 110.0, "roll_influence": 0.06,
        },
        "powertrain": {
            "max_engine_force": 6000.0, "max_brake_force": 16800.0,
            "max_steer_deg": 30.0, "top_speed": 36.0,
        },
        # roof_height_ratio=0 (default): single slab-sided box, no separate
        # greenhouse tier — trunk_frac=0 (flat cargo-door rear, no taper).
        "body_template": _body(2.38,
            hood_frac=0.08, trunk_frac=0.0, hood_height_frac=0.5,
            front_windshield_frame_h=0.10, front_windshield_frame_v=0.10, rear_windshield_enabled=False, num_windows=0),
        "color": (0.92, 0.92, 0.90, 1.0),
    },
    "school_bus": {
        "vclass": "wheeled",
        # Real-world reference: a US Type-C conventional school bus — a
        # short but real hood/nose (unlike bus_large/bus_small's flat
        # cab-over front), dual rear wheels, a long slab body behind it.
        "dims": {"length": 10.0, "width": 2.5},
        "mass": 9000.0,
        "com_drop": 0.28,
        "wheel_radius": 0.48,
        "wheel_width": 0.28,
        "ground_clearance": 0.24,
        "axles": [
            _axle(0.14, 2, 0.20, steer=True, driven=False),
            _axle(0.80, 4, 0.20, steer=False, driven=True),
        ],
        "suspension": {
            "stiffness": 48.0, "damping_compression": 5.8, "damping_relaxation": 3.1,
            "max_travel_cm": 36.0, "friction_slip": 128.0, "roll_influence": 0.08,
        },
        "powertrain": {
            # Doubled from a literal mass*accel derivation (9000N) — same
            # per-driven-wheel undercount as bus_large's 4-wheel rear axle.
            "max_engine_force": 18000.0, "max_brake_force": 40500.0,
            "max_steer_deg": 30.0, "top_speed": 22.0,
        },
        "body_template": _body(2.85,
            hood_frac=0.13, trunk_frac=0.0, hood_height_frac=0.8,
            front_windshield_frame_h=0.10, front_windshield_frame_v=0.10, rear_windshield_frame_h=0.10, rear_windshield_frame_v=0.10, num_windows=6,
            glass_frame=0.05, window_frame_first=0.06, window_frame_last=0.06, window_frame_mid=0.05),
        "color": (0.95, 0.80, 0.10, 1.0),
    },
    "truck_large": {
        "vclass": "wheeled",
        # Real-world reference: a rigid 6-wheel box truck (e.g. a ~15 t
        # GVW straight truck) shown LOADED — a short cab + a tall cargo
        # container sat on the flatbed chassis. (Chassis/physics carried
        # over from the old flatbed_6 preset.)
        "dims": {"length": 7.2, "width": 2.3},
        "mass": 5800.0,
        "com_drop": 0.45,
        "wheel_radius": 0.48,
        "wheel_width": 0.30,
        "ground_clearance": 0.48,
        # Front steer axle + two tandem driven rear axles. Track widened so
        # wheels poke past the body's flat side.
        "axles": [
            _axle(0.1528, 2, 0.21, steer=True, driven=False),
            _axle(0.5694, 2, 0.21, steer=False, driven=True),
            _axle(0.7778, 2, 0.21, steer=False, driven=True),
        ],
        "suspension": {
            "stiffness": 45.0, "damping_compression": 5.5, "damping_relaxation": 3.0,
            "max_travel_cm": 35.0, "friction_slip": 130.0, "roll_influence": 0.10,
        },
        "powertrain": {
            "max_engine_force": 9000.0, "max_brake_force": 11000.0,
            "max_steer_deg": 24.0, "top_speed": 30.0,
        },
        # Short cab (roof only covers cabin_l) + a low chassis rail (trunk
        # wedge tapering down) the rest of the length, with a cargo
        # container sized as a fraction of that trunk, sat on top of it.
        "body_template": _body(1.32, roof_height_ratio=0.3030,
            hood_frac=0.15, trunk_frac=0.45, hood_height_frac=0.8, trunk_height_frac=0.15,
            roof_length_frac=0.8, roof_width_frac=0.9, roof_offset_m=0.0288,
            front_windshield_frame_h=0.08, front_windshield_frame_v=0.08, rear_windshield_frame_h=0.08, rear_windshield_frame_v=0.08, num_windows=1,
            container_enabled=True, container_length_frac=0.932, container_width_frac=0.939,
            container_height_frac=1.742),
        "color": (0.35, 0.4, 0.42, 1.0),
    },
    "truck_large_unloaded": {
        "vclass": "wheeled",
        # Same chassis/physics as truck_large, container removed — just
        # the bare cab + flatbed chassis shows (the old flatbed_6 look).
        "dims": {"length": 7.2, "width": 2.3},
        "mass": 5800.0,
        "com_drop": 0.45,
        "wheel_radius": 0.48,
        "wheel_width": 0.30,
        "ground_clearance": 0.48,
        "axles": [
            _axle(0.1528, 2, 0.21, steer=True, driven=False),
            _axle(0.5694, 2, 0.21, steer=False, driven=True),
            _axle(0.7778, 2, 0.21, steer=False, driven=True),
        ],
        "suspension": {
            "stiffness": 45.0, "damping_compression": 5.5, "damping_relaxation": 3.0,
            "max_travel_cm": 35.0, "friction_slip": 130.0, "roll_influence": 0.10,
        },
        "powertrain": {
            "max_engine_force": 9000.0, "max_brake_force": 11000.0,
            "max_steer_deg": 24.0, "top_speed": 30.0,
        },
        "body_template": _body(1.32, roof_height_ratio=0.3030,
            hood_frac=0.15, trunk_frac=0.45, hood_height_frac=0.8, trunk_height_frac=0.15,
            roof_length_frac=0.8, roof_width_frac=0.9, roof_offset_m=0.0288,
            front_windshield_frame_h=0.08, front_windshield_frame_v=0.08, rear_windshield_frame_h=0.08, rear_windshield_frame_v=0.08, num_windows=1),
        "color": (0.35, 0.4, 0.42, 1.0),
    },
    "truck_small": {
        "vclass": "wheeled",
        # Real-world reference: a ~7.5 t cab-over rigid box truck (e.g.
        # Isuzu NPR class), shown LOADED — a genuine 2-axle truck: the rear
        # axle carries dual wheels each side. (Chassis/physics carried over
        # from the old box_truck preset; the body_template is new — a short
        # cab + flatbed + container, replacing the old single-tall-box shape.)
        "dims": {"length": 7.5, "width": 2.4},
        "mass": 3900.0,
        "com_drop": 0.40,
        "wheel_radius": 0.384,
        "wheel_width": 0.215,
        "ground_clearance": 0.22,
        "axles": [
            _axle(0.2333, 2, 0.1675, steer=True, driven=False),
            _axle(0.7667, 4, 0.1675, steer=False, driven=True),
        ],
        "suspension": {
            "stiffness": 48.0, "damping_compression": 5.6, "damping_relaxation": 3.0,
            "max_travel_cm": 36.0, "friction_slip": 130.0, "roll_influence": 0.06,
        },
        "powertrain": {
            "max_engine_force": 4700.0, "max_brake_force": 21000.0,
            "max_steer_deg": 26.0, "top_speed": 28.0,
        },
        "body_template": _body(1.15, roof_height_ratio=0.3043,
            hood_frac=0.16, trunk_frac=0.35, hood_height_frac=0.8, trunk_height_frac=0.15,
            roof_length_frac=0.8, roof_width_frac=0.92, roof_offset_m=0.0367,
            front_windshield_frame_h=0.08, front_windshield_frame_v=0.08, rear_windshield_frame_h=0.08, rear_windshield_frame_v=0.08, num_windows=1,
            container_enabled=True, container_length_frac=0.914, container_width_frac=0.942,
            container_height_frac=1.739),
        "color": (0.90, 0.90, 0.88, 1.0),
    },
    "truck_small_unloaded": {
        "vclass": "wheeled",
        # Same chassis/physics as truck_small, container removed.
        "dims": {"length": 7.5, "width": 2.4},
        "mass": 3900.0,
        "com_drop": 0.40,
        "wheel_radius": 0.384,
        "wheel_width": 0.215,
        "ground_clearance": 0.22,
        "axles": [
            _axle(0.2333, 2, 0.1675, steer=True, driven=False),
            _axle(0.7667, 4, 0.1675, steer=False, driven=True),
        ],
        "suspension": {
            "stiffness": 48.0, "damping_compression": 5.6, "damping_relaxation": 3.0,
            "max_travel_cm": 36.0, "friction_slip": 130.0, "roll_influence": 0.06,
        },
        "powertrain": {
            "max_engine_force": 4700.0, "max_brake_force": 21000.0,
            "max_steer_deg": 26.0, "top_speed": 28.0,
        },
        "body_template": _body(1.15, roof_height_ratio=0.3043,
            hood_frac=0.16, trunk_frac=0.35, hood_height_frac=0.8, trunk_height_frac=0.15,
            roof_length_frac=0.8, roof_width_frac=0.92, roof_offset_m=0.0367,
            front_windshield_frame_h=0.08, front_windshield_frame_v=0.08, rear_windshield_frame_h=0.08, rear_windshield_frame_v=0.08, num_windows=1),
        "color": (0.90, 0.90, 0.88, 1.0),
    },
    "pedestrian": {
        "vclass": "pedestrian",
        "radius": 0.22,
        "height": 1.75,
        "mass": 72.0,
        "max_speed": 1.4,
        "max_turn_rate": 120.0,
        # A real casual-walking accel is closer to ~1.0 m/s^2, but at that
        # low a value the velocity-slew step each tick is small enough
        # that ground-contact friction fights it to a dead stop (the same
        # underlying friction-vs-slewed-velocity interaction documented on
        # `_body.setFriction(0.15)` in pedestrian.py — confirmed via
        # bisection: 1.0 -> stuck at 0.13m/200 ticks, 2.0 -> a clean
        # 2.63m). 2.0 is a practical floor given this engine-level
        # constraint, not a further realism claim.
        "accel": 2.0,
        "color": (0.8, 0.7, 0.55, 1.0),
    },
    "artic_bus": {
        "vclass": "articulated",
        # Real-world reference: New Flyer Xcelsior XN60 / Mercedes Citaro G
        # class 18 m articulated ("bendy") city bus — two rigid sections
        # joined near the tractor's tail; the accordion joint bellows
        # itself isn't modeled (no visual there), just the hinge physics.
        "tractor": {
            "dims": {"length": 11.0, "width": 2.55},
            "mass": 13000.0,
            # Articulated units hit the com_drop instability cliff hardest
            # of anything in this pass — even 0.30 (safe for wheeled
            # presets) jackknifed the hitch to its hard limit; only <=0.05
            # leaves real margin. 0.70 was the literal derivation.
            "com_drop": 0.05,
            "wheel_radius": 0.51,
            "wheel_width": 0.30,
            "axles": [
                _axle(0.2273, 2, -0.075, steer=True, driven=False),
                _axle(0.6364, 2, -0.195, steer=False, driven=True),
                _axle(0.7455, 2, -0.195, steer=False, driven=True),
            ],
            "suspension": {
                "stiffness": 46.0, "damping_compression": 5.6, "damping_relaxation": 3.0,
                "max_travel_cm": 38.0, "friction_slip": 130.0, "roll_influence": 0.10,
            },
            "powertrain": {
                "max_engine_force": 10400.0, "max_brake_force": 52000.0,
                "max_steer_deg": 28.0, "top_speed": 22.0,
            },
            "body_template": _body(2.95,
                front_windshield_frame_h=0.10, front_windshield_frame_v=0.10, rear_windshield_frame_h=0.10, rear_windshield_frame_v=0.10, num_windows=6,
                glass_frame=0.05, window_frame_first=0.06, window_frame_last=0.06, window_frame_mid=0.05),
            "color": (0.15, 0.45, 0.35, 1.0),
        },
        "trailer": {
            "dims": {"length": 8.2, "width": 2.55},
            "mass": 6500.0,
            "com_drop": 0.05,   # same instability cap as the tractor above
            "wheel_radius": 0.51,
            "wheel_width": 0.30,
            "axles": [
                _axle(0.8171, 2, -0.195, steer=False, driven=False),
            ],
            "suspension": {
                "stiffness": 44.0, "damping_compression": 5.4, "damping_relaxation": 2.9,
                "max_travel_cm": 38.0, "friction_slip": 120.0, "roll_influence": 0.10,
            },
            # No front windshield (a trailer nose, not a cab) — a small rear
            # window/skylight opening kept from the original design.
            "body_template": _body(2.95,
                front_windshield_enabled=False,
                rear_windshield_frame_h=0.10, rear_windshield_frame_v=0.10, num_windows=6,
                glass_frame=0.05, window_frame_first=0.06, window_frame_last=0.06, window_frame_mid=0.05),
            "color": (0.15, 0.45, 0.35, 1.0),
        },
        # Local y-positions on each unit where the hitch pivot sits (tractor:
        # near its rear edge; trailer: near its front edge) — see
        # articulated.py for how these line up at spawn.
        "hitch": {"tractor_y": -5.3, "trailer_y": 3.9, "limit_deg": 48.0},
    },
    "semi_truck": {
        "vclass": "articulated",
        # Real-world reference: a Class-8 day-cab tractor (e.g. Freightliner
        # Cascadia / Kenworth T680) pulling a 53 ft dry-van trailer, joined
        # at a fifth-wheel coupling — modeled the same way as the
        # articulated bus (BulletHingeConstraint), with tandem drive/
        # trailer axles instead of the bus's single rear axle.
        "tractor": {
            "dims": {"length": 6.1, "width": 2.5},
            "mass": 8500.0,
            # Same articulated-unit com_drop instability as artic_bus.
            "com_drop": 0.05,
            "wheel_radius": 0.52,
            "wheel_width": 0.30,
            "axles": [
                _axle(0.1803, 2, -0.085, steer=True, driven=False),
                _axle(0.6066, 2, -0.17, steer=False, driven=True),
                _axle(0.8033, 2, -0.17, steer=False, driven=True),
            ],
            "suspension": {
                "stiffness": 44.0, "damping_compression": 5.8, "damping_relaxation": 3.1,
                "max_travel_cm": 40.0, "friction_slip": 125.0, "roll_influence": 0.08,
            },
            "powertrain": {
                "max_engine_force": 11900.0, "max_brake_force": 51000.0,
                "max_steer_deg": 35.0, "top_speed": 30.0,
            },
            # Conventional (not cab-over) US tractor: a real hood + a
            # tall sleeper-cab roof. body_height lowered from an initial
            # 2.5 (total 3.4) — since total_height() now directly sets the
            # collision box/wheel-mount height (dims.height no longer
            # exists as a separate value), that total was past a real
            # instability cliff for this axle/suspension combo (violent
            # suspension launch on spawn, ~13-20 m/s in one tick even at
            # com_drop as low as 0.005). 2.0 (total 2.9) confirmed stable.
            # No rear window (day-cab, sleeper blocks it).
            "body_template": _body(2.0, roof_height_ratio=0.4500,
                hood_frac=0.35, trunk_frac=0.0, hood_height_frac=0.75,
                roof_length_frac=0.9, roof_width_frac=0.95, roof_offset_m=0.0,
                front_windshield_frame_h=0.10, front_windshield_frame_v=0.10, rear_windshield_enabled=False, num_windows=1),
            "color": (0.85, 0.10, 0.10, 1.0),
        },
        "trailer": {
            "dims": {"length": 16.2, "width": 2.6},
            "mass": 6500.0,
            "com_drop": 0.05,   # same instability cap as the tractor above
            "wheel_radius": 0.52,
            "wheel_width": 0.30,
            "axles": [
                _axle(0.9012, 2, -0.22, steer=False, driven=False),
                _axle(0.9753, 2, -0.22, steer=False, driven=False),
            ],
            "suspension": {
                "stiffness": 40.0, "damping_compression": 5.2, "damping_relaxation": 2.8,
                "max_travel_cm": 38.0, "friction_slip": 110.0, "roll_influence": 0.09,
            },
            # Blank dry-van box: no hood/trunk/roof/glass at all.
            "body_template": _body(2.60,
                front_windshield_enabled=False, rear_windshield_enabled=False, num_windows=0),
            "color": (0.88, 0.88, 0.86, 1.0),
        },
        # tractor_y is the fifth-wheel/kingpin position (behind the cab,
        # ahead of the drive axles); trailer_y is the kingpin's matching
        # position on the trailer (a couple meters behind its nose).
        "hitch": {"tractor_y": -2.9, "trailer_y": 6.5, "limit_deg": 50.0},
    },
}


# Quick-pick axle-count templates for the BLUEPRINT panel's "Axle
# Configuration" dropdown — "2+4" reads as "a 2-wheel front axle + a
# 4-wheel/dual rear axle". Not exhaustive (a preset's hand-tuned axles list
# can be anything); this is just a convenience generator.
AXLE_CONFIGS = ["1+1", "1+2", "2+2", "2+4", "2+2+2", "2+2+4", "2+4+4"]

_CONFIG_Y_FRACS = {2: (0.2, 0.8), 3: (0.15, 0.6, 0.85)}


def parse_axle_config(config: str) -> list[int]:
    return [int(part) for part in config.split("+")]


def axle_config_for(axles: list[dict]) -> str | None:
    """Reverse lookup: which AXLE_CONFIGS entry (if any) matches this
    axles list's wheel counts — None for a hand-tuned/custom layout (not an
    error, just not one of the quick-pick templates, e.g. a trailer's own
    axle set)."""
    counts = "+".join(str(a["wheel_count"]) for a in axles)
    return counts if counts in AXLE_CONFIGS else None


def default_axles_for_config(config: str, width: float) -> list[dict]:
    """A sensible default `axles` layout for one of the AXLE_CONFIGS quick-
    pick templates — the first axle steers, every other axle is driven (a
    generic front-steer/rear-driven layout); `width` only sizes the default
    lateral offset (a visible poke past the body), not axle spacing (fixed
    y_fracs below, independent of body length so a length edit doesn't
    silently move the axles)."""
    counts = parse_axle_config(config)
    y_fracs = _CONFIG_Y_FRACS.get(len(counts))
    if y_fracs is None:
        raise ValueError(f"unsupported axle configuration {config!r}")
    offset = width * 0.09
    axles = []
    for idx, (count, y_frac) in enumerate(zip(counts, y_fracs)):
        lateral = offset if count != 1 else 0.0
        axles.append(_axle(y_frac, count, lateral, steer=(idx == 0), driven=(idx != 0)))
    return axles


# Fallback balance block for switching a blueprint TO wheeled_2 (2-wheeler)
# — see two_wheel.py for what these tune. No shipped preset uses wheeled_2
# anymore (two-wheelers dropped from the fleet, and the Axle Configuration
# UI only ever produces the generic "wheeled" vclass), but the field stays
# available for that legacy path.
DEFAULT_BALANCE = {
    "kp_scale": 4.0, "kd_scale": 3.5, "max_torque_scale": 10.0,
    "outrigger_span": 1.1, "outrigger_radius": 0.08, "outrigger_drop": 0.20,
}

DEFAULT_BODY_TEMPLATE = _body(1.0)


def blank_blueprint() -> dict:
    """A minimal, reasonable-default blueprint for the BLUEPRINT panel's
    "New" button — deliberately NOT a copy of any existing preset, so
    editing it and Save-As-ing doesn't silently inherit a specific real-
    world reference vehicle's tuned numbers."""
    length, width = 4.5, 1.8
    return {
        "vclass": "wheeled",
        "dims": {"length": length, "width": width},
        "mass": 1500.0,
        "com_drop": 0.30,
        "wheel_radius": 0.33,
        "wheel_width": 0.20,
        "ground_clearance": 0.15,
        "axles": default_axles_for_config("2+2", width),
        "suspension": {
            "stiffness": 40.0, "damping_compression": 4.5, "damping_relaxation": 2.4,
            "max_travel_cm": 36.0, "friction_slip": 105.0, "roll_influence": 0.10,
        },
        "powertrain": {
            "max_engine_force": 5000.0, "max_brake_force": 14000.0,
            "max_steer_deg": 32.0, "top_speed": 45.0,
            # EV-style motor torque envelope (sim/vehicles/motor.py) — a new
            # blueprint gets these explicitly rather than relying on the
            # legacy max_engine_force-derivation fallback that only exists
            # for presets predating this feature.
            "max_torque_nm": 1650.0, "max_power_kw": 90.0, "max_rpm": 9000.0,
            "speed_gain": 0.8,
            # Brake grip/bias + steering rate/autocenter/deadzone — same
            # rationale, explicit defaults for a new blueprint rather than
            # relying on wheeled.py's per-field fallback constants.
            "tire_grip_mu": 1.0, "brake_front_bias": 0.65,
            "steer_rate_deg_s": 120.0, "steer_autocenter_rate_deg_s": 90.0,
            "steer_deadzone": 0.1,
            # Throttle-sensitivity curve (pedal -> mapped fraction) — linear
            # passthrough by default; edit via the MOTOR section's curve
            # widget (gui/tabs/vehicle/throttle_curve.py).
            "throttle_curve": [[0.0, 0.0], [0.1, 0.1], [0.2, 0.2], [0.4, 0.4], [0.8, 0.8], [1.0, 1.0]],
            # Drivetrain (single-speed reduction) + differential — a new
            # blueprint gets a realistic explicit gear ratio (unlike
            # existing presets, which default to a no-op 1.0 fallback in
            # wheeled.py to keep their exact prior tuning intact).
            "gear_ratio": 8.0, "drivetrain_eta": 0.97, "differential": "locked",
        },
        "body_template": _body(1.0, roof_height_ratio=0.35, hood_frac=0.2, trunk_frac=0.2,
            roof_length_frac=0.7, roof_width_frac=0.85),
        "color": (0.6, 0.6, 0.6, 1.0),
    }


def windshield_angles_deg(bp: dict) -> tuple[float, float]:
    """Read-only informational front/rear windshield rake angle (degrees
    from horizontal — 90 = a vertical pane, smaller = more laid-back), for
    the BLUEPRINT panel's auto-calculated display labels. Purely cosmetic
    info computed from the same edges build_car_body_visual cuts glass
    into; doesn't feed back into rendering itself."""
    d = bp["dims"]
    bt = bp["body_template"]
    L = d["length"]
    body_h = bt["body_height"]
    r_h = roof_height(bt)
    if r_h <= 1e-6:
        return 90.0, 90.0   # flat vertical face, no roof edge to rake toward
    hood_l, trunk_l = L * bt["hood_frac"], L * bt["trunk_frac"]
    cabin_l = L - hood_l - trunk_l
    hcl = cabin_l / 2.0
    roof_l = cabin_l * bt["roof_length_frac"]
    hrl = roof_l / 2.0
    offset = bt["roof_offset_m"]
    front_run = (offset + hrl) - hcl
    rear_run = -hcl - (offset - hrl)
    front_deg = math.degrees(math.atan2(r_h, front_run))
    rear_deg = math.degrees(math.atan2(r_h, rear_run))
    return front_deg, rear_deg


def list_names() -> list[str]:
    """Built-in preset names, then any saved under data/vehicles/ (PLAN.md
    data layout) — saved names shadow a built-in of the same name."""
    saved = store.list_names(_KIND)
    return sorted(set(PRESETS) | set(saved))


def load(name: str) -> dict:
    try:
        return store.load(_KIND, name)["body"]
    except store.MissingReferenceError:
        if name in PRESETS:
            return dict(PRESETS[name])
        raise


def save(name: str, body: dict) -> None:
    envelope = store.make_envelope("vehicle_blueprint", name, body)
    store.save(_KIND, name, envelope)


def is_saved(name: str) -> bool:
    """Whether `name` has an on-disk saved file — as opposed to only
    existing as a built-in PRESETS entry. Delete should only ever remove a
    saved file, never a built-in preset."""
    return name in store.list_names(_KIND)


def delete(name: str) -> None:
    store.delete(_KIND, name)
