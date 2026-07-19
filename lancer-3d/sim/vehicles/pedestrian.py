"""Pedestrian actor: a genuine dynamic `BulletCapsuleShape` body (not a
kinematic `BulletCharacterControllerNode` — PLAN.md rejected that path
explicitly: "kinematic -> no momentum exchange with vehicles"), so a
pedestrian can actually be knocked around by a vehicle collision. Stays
upright by construction via `setAngularFactor((0,0,1))` (only yaw rotation
is physically possible — no PD balance needed, unlike the two-wheeler).
Movement is velocity-slewed: `pre_step` nudges the current forward speed
toward the commanded target (capped by `accel`) rather than snapping to it,
and turns the heading directly at a capped rate.
"""

from __future__ import annotations

from panda3d.core import Vec3
from panda3d.bullet import BulletRigidBodyNode, BulletCapsuleShape, ZUp

from sim.vehicles.actor import Actor, ControlState
from sim.vehicles.geometry import build_mannequin_visual


class PedestrianActor(Actor):
    def __init__(self, blueprint: dict, simulation, pos=(0, 0, 0), heading: float = 0.0):
        self.bp = blueprint
        self.sim = simulation

        radius, height = blueprint["radius"], blueprint["height"]
        cyl_h = max(height - 2 * radius, 0.01)   # BulletCapsuleShape's `height` is just the cylindrical part

        self._body = BulletRigidBodyNode("pedestrian")
        self._body.addShape(BulletCapsuleShape(radius, cyl_h, ZUp))
        self._body.setMass(blueprint["mass"])
        self._body.setAngularFactor(Vec3(0, 0, 1))   # only yaw -- always upright by construction
        # Low friction: locomotion here is velocity-driven (pre_step sets
        # linear velocity directly each tick), not friction/traction-driven,
        # and the capsule can't roll (angular factor above), so high ground
        # friction would fight the set velocity as pure sliding resistance
        # every step — verified this was killing nearly all forward motion
        # (0.14 m walked in 200 ticks) before lowering it.
        self._body.setFriction(0.15)
        self._body.setDeactivationEnabled(False)

        self.root = simulation.root.attachNewNode(self._body)
        self.root.setPos(*pos)
        self.root.setH(heading)
        simulation.physics.attachRigidBody(self._body)

        self._visual = build_mannequin_visual(height, blueprint.get("color", (0.8, 0.7, 0.55, 1.0)))
        self._visual.reparentTo(self.root)

        self._control = ControlState()
        simulation.register_actor(self)

    # ── Actor contract ───────────────────────────────────────────────────

    def apply_control(self, control: ControlState) -> None:
        self._control = control   # actually applied in pre_step

    def pre_step(self, dt: float) -> None:
        control = self._control
        max_turn_rate = self.bp["max_turn_rate"]   # deg/s
        self.root.setH(self.root.getH() + control.steer * max_turn_rate * dt)

        max_speed = self.bp["max_speed"]
        accel = self.bp["accel"]
        gear = 1 if control.gear >= 0 else -1
        target_speed = control.throttle * max_speed * gear

        vel = self._body.getLinearVelocity()
        fwd = self.root.getRelativeVector(self.sim.root, Vec3(0, 1, 0))
        fwd.normalize()
        cur_fwd_speed = vel.dot(fwd)

        step = max(-accel * dt, min(accel * dt, target_speed - cur_fwd_speed))
        new_fwd_speed = cur_fwd_speed + step
        new_vel = fwd * new_fwd_speed
        new_vel.z = vel.z   # leave the vertical (gravity/ground-contact) component alone
        self._body.setLinearVelocity(new_vel)

    def state(self) -> dict:
        vel = self._body.getLinearVelocity()
        return {
            "pos": self.root.getPos(),
            "heading": self.root.getH(),
            "speed": vel.length(),
            "speed_fwd": self.root.getRelativeVector(self.sim.root, vel).y,
            "up_z": 1.0,   # always upright by construction (angular factor locks roll/pitch)
        }

    def mount_node(self, name: str):
        return self.root

    def set_pose(self, pos, heading: float) -> None:
        self.root.setPos(*pos)
        self.root.setH(heading)

    def reset_dynamics(self) -> None:
        self._body.setLinearVelocity(Vec3(0, 0, 0))
        self._body.setAngularVelocity(Vec3(0, 0, 0))

    def remove(self) -> None:
        self.sim.unregister_actor(self)
        self.sim.physics.removeRigidBody(self._body)
        self.root.removeNode()
