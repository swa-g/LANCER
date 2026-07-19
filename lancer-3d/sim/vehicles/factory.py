"""spawn_actor(blueprint, simulation, pos, heading) -> Actor: dispatches on
`blueprint["vclass"]`."""

from __future__ import annotations

from sim.vehicles.wheeled import WheeledActor
from sim.vehicles.two_wheel import TwoWheelActor
from sim.vehicles.pedestrian import PedestrianActor
from sim.vehicles.articulated import ArticulatedActor
from sim.vehicles.blueprint import total_height

_FACTORIES = {
    # "wheeled" covers every non-2-wheel/pedestrian/articulated blueprint —
    # WheeledActor is axle-count-agnostic (just iterates blueprint["axles"]),
    # so 3/4/6/8/10-wheel vehicles are all the same vclass now (the old
    # wheeled_3/4/6 split only ever existed to pick a UI wheel-count
    # default, never affected actor selection). "wheeled_2" is legacy —
    # kept working (two_wheel.py) but unreachable from the current fleet/UI.
    "wheeled": WheeledActor,
    "wheeled_2": TwoWheelActor,
    "pedestrian": PedestrianActor,
    "articulated": ArticulatedActor,
}

_SETTLE_TICKS = 60   # ~1s of hidden physics to let the suspension find its resting compression


def spawn_actor(blueprint: dict, simulation, pos=(0, 0, 0), heading: float = 0.0):
    vclass = blueprint["vclass"]
    cls = _FACTORIES.get(vclass)
    if cls is None:
        raise NotImplementedError(f"vehicle class {vclass!r} not implemented yet")
    return cls(blueprint, simulation, pos, heading)


def spawn_grounded(blueprint: dict, simulation, ground_top: float,
                    x: float = 0.0, y: float = 0.0, heading: float = 0.0):
    """Spawn + a short hidden physics burst + snap to the exact target
    ground clearance with velocity zeroed.

    Bullet's raycast-vehicle suspension has a resting compression that isn't
    directly controllable through the exposed API (see
    sim/vehicles/geometry.py's WHEEL_MOUNT_RAISE) and — found empirically
    while chasing this — the ACTUAL settle height varies enough between
    presets (mass/stiffness/wheel size) that a single calibrated constant
    landed the sedan and trike exactly on target but put the pickup's body
    underground and sent the flatbed truck flying. Rather than hand-tune a
    constant per preset, this settles for real (so any preset-specific
    compression plays out), then forces the known-correct final height and
    kills velocity — so there's no visible jump on spawn/respawn, and no
    per-class calibration to maintain. Only meaningful for classes with
    `dims`/`wheel_radius` (the wheeled_3/4/6/2 shape); other classes just
    spawn normally.

    Deliberately uses `wheel_r` here, NOT `blueprint["ground_clearance"]`
    (2026-07-17 realism pass): an earlier attempt to let ground_clearance
    independently control ride height (in lockstep with a matching offset
    in wheel_rig.py's mount point) turned out to be fundamentally broken —
    confirmed via direct diagnostic (sim/vehicles/wheel_rig.py's history)
    that even a 5 cm gap between ground_clearance and wheel_radius made the
    wheel lose ground contact after the settle-snap and let the suspension
    spring violently launch the chassis on the very next physics tick,
    every single time, not just at extreme values. Since real vehicles
    universally have ground_clearance well below wheel_radius (that's the
    whole point — most of the wheel is hidden behind the fender), this
    blocked literally every realistic blueprint, so it's reverted here to
    the known-stable wheel_r-only formula. `ground_clearance` remains a
    real, editable blueprint field (config UI, presets) — it's just
    inert for physics right now. Properly supporting it needs a different
    settle strategy than an instantaneous position snap + resetSuspension
    (which discards whatever compression state a real settle found); flagged
    as follow-up work in agent-files/AGENT-INSTRUCTIONS.md, not solved here.
    """
    d = blueprint.get("dims")
    wheel_r = blueprint.get("wheel_radius")
    if d is None or wheel_r is None:
        return spawn_actor(blueprint, simulation, pos=(x, y, ground_top + 1.0), heading=heading)

    height = total_height(blueprint)
    drop_z = ground_top + height / 2 + wheel_r + 0.3   # small headroom, not a hard drop
    actor = spawn_actor(blueprint, simulation, pos=(x, y, drop_z), heading=heading)

    for _ in range(_SETTLE_TICKS):
        # simulation.step() (not a raw physics.doPhysics() call) so every
        # registered actor's pre_step() runs during the settle too — missing
        # this meant the two-wheeler's balance torque never fired while it
        # dropped, so it could already be mid-fall by the time normal
        # stepping resumed (reported as "can't drive the bike").
        simulation.step()

    target_z = ground_top + height / 2 + wheel_r
    actor.root.setZ(target_z)
    actor.reset_dynamics()
    return actor
