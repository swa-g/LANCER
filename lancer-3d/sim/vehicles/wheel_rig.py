"""Shared BulletVehicle wheel-mounting helper for wheeled vehicles
(wheeled.py) and each unit of an articulated vehicle (articulated.py) —
both attach wheels from the same `axles` blueprint shape (see blueprint.py)
onto an already-constructed BulletVehicle.

Axle schema (2026-07-17 reorg): each axle is `{"y_frac": 0..1, "wheel_count":
1|2|4, "lateral_offset": meters, "steer": bool, "driven": bool}` —
`blueprint.axle_wheel_specs()` expands wheel_count+lateral_offset into
concrete per-wheel {"side", "offset"} specs.
  y_frac          — axle position as a fraction of body LENGTH measured
                    from the FRONT (0 = front bumper, 1 = rear bumper) — not
                    a raw meters-from-center value, so axle spacing follows
                    body_length edits.
  wheel_count     — 1 (single centered wheel), 2 (one each side), or 4
                    (dual each side).
  lateral_offset  — meters from "outer edge of tyre exactly flush with the
                    body's side" (0), for the OUTERMOST wheel on each side.
                    Positive pushes it further OUTWARD (poking past the
                    body — needed since this app's box bodies have no
                    fender-flare cutout, so a flush wheel is fully hidden);
                    negative tucks it inward under the body. Unused when
                    wheel_count == 1.
"""

from __future__ import annotations

from panda3d.core import Vec3

from sim.vehicles.geometry import build_wheel_visual, WHEEL_MOUNT_RAISE
from sim.vehicles.blueprint import axle_wheel_specs


def mount_wheels(vehicle, root, blueprint: dict, height: float):
    """Creates one wheel per axle's expanded wheel spec, in
    `blueprint["axles"]` order. Returns (front_indices, driven_indices) —
    wheel indices matching `vehicle.getWheel(i)` order.

    `conn_z` (the wheel's mount point in the chassis's own local frame) is
    `-height/2 + wheel_mount_raise`, using `wheel_radius` only — deliberately
    NOT offset by `ground_clearance` (see sim/vehicles/factory.py::
    spawn_grounded's docstring): a previous attempt to shift conn_z with
    ground_clearance reliably blew up the suspension. `ground_clearance`
    stays a real editable field elsewhere (now driving the VISUAL body
    position instead — see geometry.py) but doesn't affect wheel mount
    geometry.

    `wheel_mount_raise` (blueprint field, defaults to WHEEL_MOUNT_RAISE when
    absent — every preset predates this field) exists because
    WHEEL_MOUNT_RAISE was always an empirical single-constant compensation
    for Bullet's raycast-vehicle suspension settling to a resting droop that
    isn't directly settable through the exposed API — it was tuned once,
    not per-preset, so any vehicle whose actual settled compression differs
    (different mass/stiffness/wheel_radius) can end up with its tire mesh
    sitting slightly embedded in or floating above the ground. Exposing it
    as a per-vehicle EXTERNALS > WHEELS field (BLUEPRINT_config.py) lets
    that be corrected by eye per preset instead of only via the one global
    constant."""
    susp = blueprint["suspension"]
    conn_z = -height / 2 + blueprint.get("wheel_mount_raise", WHEEL_MOUNT_RAISE)
    length = blueprint["dims"]["length"]
    half_w = blueprint["dims"]["width"] / 2.0
    wheel_w = blueprint["wheel_width"]
    flush_x = half_w - wheel_w / 2.0   # center position where the tyre's outer edge is exactly flush

    front_indices, driven_indices = [], []
    i = 0
    for axle in blueprint["axles"]:
        y = length / 2.0 - axle["y_frac"] * length
        for wheel_spec in axle_wheel_specs(axle["wheel_count"], axle["lateral_offset"]):
            side = wheel_spec["side"]
            x = side * (flush_x + wheel_spec["offset"]) if side != 0 else 0.0

            wheel_np = root.attachNewNode(f"wheel_{i}")
            build_wheel_visual(blueprint).reparentTo(wheel_np)

            w = vehicle.createWheel()
            w.setNode(wheel_np.node())   # BulletVehicle drives this node's transform each step
            w.setChassisConnectionPointCs(Vec3(x, y, conn_z))
            w.setFrontWheel(bool(axle["steer"]))
            w.setWheelDirectionCs(Vec3(0, 0, -1))
            w.setWheelAxleCs(Vec3(1, 0, 0))
            w.setWheelRadius(blueprint["wheel_radius"])
            w.setMaxSuspensionTravelCm(susp["max_travel_cm"])
            w.setSuspensionStiffness(susp["stiffness"])
            w.setWheelsDampingCompression(susp["damping_compression"])
            w.setWheelsDampingRelaxation(susp["damping_relaxation"])
            w.setFrictionSlip(susp["friction_slip"])
            w.setRollInfluence(susp["roll_influence"])

            if axle["steer"]:
                front_indices.append(i)
            if axle["driven"]:
                driven_indices.append(i)
            i += 1
    return front_indices, driven_indices
