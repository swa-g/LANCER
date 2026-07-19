"""Two-wheel vehicle actor (motorcycle/bicycle-style): a 2-wheel BulletVehicle
(front steer, rear driven) plus an active PD balance torque that leans the
bike into turns, and two invisible, frictionless outrigger spheres (separate
low-mass bodies welded to the chassis via a fully-locked
`BulletGenericConstraint`) that catch a fall past the PD controller's
authority. Always armed — PLAN.md rejected an angular-factor roll lock
("world-axis semantics forbid lean and break at arbitrary headings"), so
staying upright is entirely the PD controller's + outriggers' job, not a
physics constraint on the chassis itself.
"""

from __future__ import annotations

import math

from panda3d.core import Vec3, TransformState
from panda3d.bullet import (
    BulletRigidBodyNode, BulletBoxShape, BulletSphereShape, BulletVehicle,
    BulletGenericConstraint, ZUp,
)

from sim.vehicles.actor import Actor, ControlState
from sim.vehicles.geometry import build_chassis_visual
from sim.vehicles.wheel_rig import mount_wheels
from sim.vehicles.blueprint import total_height

_GRAVITY = 9.81
_MAX_LEAN_RAD = math.radians(45.0)   # real bikes don't lean much past this before losing traction


class TwoWheelActor(Actor):
    def __init__(self, blueprint: dict, simulation, pos=(0, 0, 0), heading: float = 0.0):
        self.bp = blueprint
        self.sim = simulation

        d = blueprint["dims"]
        pwr = blueprint["powertrain"]
        bal = blueprint["balance"]
        height = total_height(blueprint)

        self._chassis_body = BulletRigidBodyNode("bike_chassis")
        shape = BulletBoxShape(Vec3(d["width"] / 2, d["length"] / 2, height / 2))
        self._chassis_body.addShape(shape, TransformState.makePos(Vec3(0, 0, -blueprint["com_drop"])))
        self._chassis_body.setMass(blueprint["mass"])
        self._chassis_body.setDeactivationEnabled(False)
        self._chassis_body.setFriction(0.6)
        self._chassis_body.setAngularDamping(0.15)   # extra roll damping helps settle small PD oscillations

        self.root = simulation.root.attachNewNode(self._chassis_body)
        self.root.setPos(*pos)
        self.root.setH(heading)
        simulation.physics.attachRigidBody(self._chassis_body)

        self._chassis_visual = build_chassis_visual(blueprint)
        self._chassis_visual.reparentTo(self.root)

        self._vehicle = BulletVehicle(simulation.physics, self._chassis_body)
        self._vehicle.setCoordinateSystem(ZUp)
        simulation.physics.attachVehicle(self._vehicle)

        self._front_indices, self._driven_indices = mount_wheels(
            self._vehicle, self.root, blueprint, height)

        self._max_engine_force = pwr["max_engine_force"]
        self._max_brake_force = pwr["max_brake_force"]
        self._max_steer_deg = pwr["max_steer_deg"]

        # PD balance gains auto-seeded from m*g*h_com (PLAN.md); h_com is
        # approximated from com_drop (how far below the geometric center the
        # collision shape sits, our center-of-mass stand-in — see wheeled.py).
        h_com = max(blueprint["com_drop"], 0.05)
        base = blueprint["mass"] * _GRAVITY * h_com
        self._kp = base * bal["kp_scale"]
        self._kd = base * bal["kd_scale"]
        self._max_torque = base * bal["max_torque_scale"]

        self._outriggers = []
        self._build_outriggers(bal)

        self._control = ControlState()
        simulation.register_actor(self)

    def _build_outriggers(self, bal: dict) -> None:
        """Two small, low-mass, zero-friction spheres welded to the chassis
        via a fully-locked BulletGenericConstraint (`linked_collision=True`
        keeps them from colliding with the chassis they're bolted to) —
        invisible (no visual NodePath), armed at all times, and only ever
        felt when the bike leans far enough for one to touch the ground."""
        span, radius, drop = bal["outrigger_span"], bal["outrigger_radius"], bal["outrigger_drop"]
        for side in (-1, 1):
            body = BulletRigidBodyNode(f"outrigger_{side}")
            body.addShape(BulletSphereShape(radius))
            body.setMass(0.5)
            body.setFriction(0.0)
            body.setRestitution(0.0)
            local_pos = Vec3(side * span / 2, 0, -drop)
            np = self.sim.root.attachNewNode(body)
            np.setPos(self.root, local_pos)
            self.sim.physics.attachRigidBody(body)

            frame_a = TransformState.makePos(local_pos)
            frame_b = TransformState.makePos(Vec3(0, 0, 0))
            gc = BulletGenericConstraint(self._chassis_body, body, frame_a, frame_b, True)
            for axis in range(3):
                gc.setLinearLimit(axis, 0, 0)
                gc.setAngularLimit(axis, 0, 0)
            self.sim.physics.attachConstraint(gc, True)
            self._outriggers.append((np, body, gc))

    # ── Actor contract ───────────────────────────────────────────────────

    def apply_control(self, control: ControlState) -> None:
        self._control = control   # actually applied in pre_step, alongside the balance torque

    def pre_step(self, dt: float) -> None:
        control = self._control
        st = self.state()
        speed_fwd = st["speed_fwd"]

        steer_scale = 1.0 / (1.0 + abs(speed_fwd) / 15.0)
        steer_deg = control.steer * self._max_steer_deg * steer_scale
        for i in self._front_indices:
            self._vehicle.setSteeringValue(steer_deg, i)

        top_speed = self.bp["powertrain"]["top_speed"]
        throttle_scale = max(0.0, 1.0 - abs(speed_fwd) / top_speed) if top_speed > 0 else 1.0
        gear = 1 if control.gear >= 0 else -1
        engine = control.throttle * self._max_engine_force * gear * throttle_scale
        for i in self._driven_indices:
            self._vehicle.applyEngineForce(engine, i)

        brake = control.brake * self._max_brake_force
        for i in range(self._vehicle.getNumWheels()):
            self._vehicle.setBrake(brake, i)

        self._apply_balance(st)

    def _apply_balance(self, st: dict) -> None:
        """Active PD balance: target lean angle phi* = atan(v * yaw_rate / g)
        (leans into turns), torque clamped to +-max_torque (PLAN.md)."""
        fwd = self.root.getRelativeVector(self.sim.root, Vec3(0, 1, 0))
        up = self.root.getRelativeVector(self.sim.root, Vec3(0, 0, 1))
        fwd.normalize()

        ang_vel = self._chassis_body.getAngularVelocity()
        yaw_rate = ang_vel.dot(Vec3(0, 0, 1))
        roll_rate = ang_vel.dot(fwd)

        v = st["speed_fwd"]
        target_lean = math.atan2(v * yaw_rate, _GRAVITY)
        target_lean = max(-_MAX_LEAN_RAD, min(_MAX_LEAN_RAD, target_lean))
        # Roll angle for a mostly-upright body: how far the local right axis
        # (world-space x-component of local up) has tilted from vertical.
        current_lean = math.asin(max(-1.0, min(1.0, up.x)))

        error = target_lean - current_lean
        torque_mag = self._kp * error - self._kd * roll_rate
        torque_mag = max(-self._max_torque, min(self._max_torque, torque_mag))

        self._chassis_body.applyTorque(fwd * torque_mag)

    def state(self) -> dict:
        vel = self._chassis_body.getLinearVelocity()
        up = self.root.getRelativeVector(self.sim.root, Vec3(0, 0, 1))
        return {
            "pos": self.root.getPos(),
            "heading": self.root.getH(),
            "speed": vel.length(),
            "speed_fwd": self.root.getRelativeVector(self.sim.root, vel).y,
            "up_z": up.z,
            "lean_deg": math.degrees(math.asin(max(-1.0, min(1.0, up.x)))),
        }

    def mount_node(self, name: str):
        return self.root

    def set_pose(self, pos, heading: float) -> None:
        self.root.setPos(*pos)
        self.root.setH(heading)

    def reset_dynamics(self) -> None:
        self._chassis_body.setLinearVelocity(Vec3(0, 0, 0))
        self._chassis_body.setAngularVelocity(Vec3(0, 0, 0))
        self._vehicle.resetSuspension()

    def remove(self) -> None:
        self.sim.unregister_actor(self)
        for np, body, gc in self._outriggers:
            self.sim.physics.removeConstraint(gc)
            self.sim.physics.removeRigidBody(body)
            np.removeNode()
        self.sim.physics.removeVehicle(self._vehicle)
        self.root.removeNode()
