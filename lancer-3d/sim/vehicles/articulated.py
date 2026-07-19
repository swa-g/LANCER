"""Articulated (tractor + trailer) actor: two independent chassis bodies,
each its own BulletVehicle (the tractor driven/steered; the trailer
engine-less so it just rolls on raycast suspension — PLAN.md: "trailer
wheels = engine-less BulletVehicle"), joined at the hitch by a
`BulletHingeConstraint` about the vertical axis, softened to +-limit_deg
(PLAN.md: "articulated bus = BulletHingeConstraint (vertical axis, ±48°
softened)"). `linked_collision=True` so the two units don't self-collide at
the hitch.
"""

from __future__ import annotations

from panda3d.core import Vec3, TransformState
from panda3d.bullet import BulletRigidBodyNode, BulletBoxShape, BulletVehicle, BulletHingeConstraint, ZUp

from sim.vehicles.actor import Actor, ControlState
from sim.vehicles.geometry import build_chassis_visual
from sim.vehicles.wheel_rig import mount_wheels
from sim.vehicles.blueprint import total_height


class ArticulatedActor(Actor):
    def __init__(self, blueprint: dict, simulation, pos=(0, 0, 0), heading: float = 0.0):
        self.bp = blueprint
        self.sim = simulation
        hitch = blueprint["hitch"]

        self.root, self._tractor_body, self._tractor_vehicle, front_i, driven_i = self._build_unit(
            blueprint["tractor"], simulation, pos, heading, "tractor_chassis")
        self._front_indices, self._driven_indices = front_i, driven_i

        # Spawn the trailer behind the tractor so the two hitch points
        # coincide: tractor_hitch is at local (0, hitch.tractor_y, 0), the
        # trailer's own hitch is at local (0, hitch.trailer_y, 0) — offset
        # the trailer's spawn position by the difference so both line up
        # before the constraint has to pull them together.
        offset = hitch["tractor_y"] - hitch["trailer_y"]
        trailer_root, self._trailer_body, self._trailer_vehicle, _, _ = self._build_unit(
            blueprint["trailer"], simulation, (pos[0], pos[1] + offset, pos[2]), heading, "trailer_chassis")
        self.trailer_root = trailer_root

        pivot_a = Vec3(0, hitch["tractor_y"], 0)
        pivot_b = Vec3(0, hitch["trailer_y"], 0)
        self._hitch = BulletHingeConstraint(
            self._tractor_body, self._trailer_body, pivot_a, pivot_b, Vec3(0, 0, 1), Vec3(0, 0, 1), True)
        self._hitch.setLimit(-hitch["limit_deg"], hitch["limit_deg"])
        simulation.physics.attachConstraint(self._hitch, True)

        pwr = blueprint["tractor"]["powertrain"]
        self._max_engine_force = pwr["max_engine_force"]
        self._max_brake_force = pwr["max_brake_force"]
        self._max_steer_deg = pwr["max_steer_deg"]

        simulation.register_actor(self)

    @staticmethod
    def _build_unit(unit_bp: dict, simulation, pos, heading: float, name: str):
        """Build one unit (tractor or trailer): chassis body + visual +
        BulletVehicle + wheels. Engine/brake/steer are applied separately in
        apply_control — the trailer unit simply never receives engine force,
        which is what makes it "engine-less" (PLAN.md), not a different
        construction path."""
        d = unit_bp["dims"]
        height = total_height(unit_bp)
        body = BulletRigidBodyNode(name)
        shape = BulletBoxShape(Vec3(d["width"] / 2, d["length"] / 2, height / 2))
        body.addShape(shape, TransformState.makePos(Vec3(0, 0, -unit_bp["com_drop"])))
        body.setMass(unit_bp["mass"])
        body.setDeactivationEnabled(False)
        body.setFriction(0.6)

        root = simulation.root.attachNewNode(body)
        root.setPos(*pos)
        root.setH(heading)
        simulation.physics.attachRigidBody(body)

        build_chassis_visual(unit_bp).reparentTo(root)

        vehicle = BulletVehicle(simulation.physics, body)
        vehicle.setCoordinateSystem(ZUp)
        simulation.physics.attachVehicle(vehicle)

        front_indices, driven_indices = mount_wheels(vehicle, root, unit_bp, height)
        return root, body, vehicle, front_indices, driven_indices

    # ── Actor contract ───────────────────────────────────────────────────

    def apply_control(self, control: ControlState) -> None:
        speed_fwd = self.state()["speed_fwd"]

        steer_scale = 1.0 / (1.0 + abs(speed_fwd) / 20.0)
        steer_deg = control.steer * self._max_steer_deg * steer_scale
        for i in self._front_indices:
            self._tractor_vehicle.setSteeringValue(steer_deg, i)

        top_speed = self.bp["tractor"]["powertrain"]["top_speed"]
        throttle_scale = max(0.0, 1.0 - abs(speed_fwd) / top_speed) if top_speed > 0 else 1.0
        gear = 1 if control.gear >= 0 else -1
        engine = control.throttle * self._max_engine_force * gear * throttle_scale
        for i in self._driven_indices:
            self._tractor_vehicle.applyEngineForce(engine, i)

        brake = control.brake * self._max_brake_force
        for i in range(self._tractor_vehicle.getNumWheels()):
            self._tractor_vehicle.setBrake(brake, i)
        # The trailer never receives engine force — it just rolls, braked
        # lightly by its own tire rolling resistance / suspension friction.
        for i in range(self._trailer_vehicle.getNumWheels()):
            self._trailer_vehicle.setBrake(brake * 0.5, i)

    def pre_step(self, dt: float) -> None:
        pass   # both units' BulletVehicles integrate suspension/tire forces inside doPhysics itself

    def state(self) -> dict:
        vel = self._tractor_body.getLinearVelocity()
        up = self.root.getRelativeVector(self.sim.root, Vec3(0, 0, 1))
        return {
            "pos": self.root.getPos(),
            "heading": self.root.getH(),
            "speed": vel.length(),
            "speed_fwd": self.root.getRelativeVector(self.sim.root, vel).y,
            "up_z": up.z,
            "hitch_angle_deg": self._hitch.getHingeAngle(),
        }

    def mount_node(self, name: str):
        return self.root   # tractor mount point; trailer mounts are follow-up work

    def set_pose(self, pos, heading: float) -> None:
        self.root.setPos(*pos)
        self.root.setH(heading)

    def reset_dynamics(self) -> None:
        for body in (self._tractor_body, self._trailer_body):
            body.setLinearVelocity(Vec3(0, 0, 0))
            body.setAngularVelocity(Vec3(0, 0, 0))
        self._tractor_vehicle.resetSuspension()
        self._trailer_vehicle.resetSuspension()

    def remove(self) -> None:
        self.sim.unregister_actor(self)
        self.sim.physics.removeConstraint(self._hitch)
        self.sim.physics.removeVehicle(self._tractor_vehicle)
        self.sim.physics.removeVehicle(self._trailer_vehicle)
        self.root.removeNode()
        self.trailer_root.removeNode()
