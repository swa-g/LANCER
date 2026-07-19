"""Wheeled vehicle actor via Bullet's raycast BulletVehicle — covers the
wheeled_3 / wheeled_4 / wheeled_6 classes uniformly through a generic
`axles` list in the blueprint (one entry per axle: y-position, per-axle
wheel x-offsets, whether it steers, whether it's driven). Forward = local
+Y, right = local +X, up = local +Z.

Chassis center-of-mass is lowered via a shape offset (`com_drop`) rather than
a real multi-body CoM computation — a deliberate simplification; may need
retuning once there's a human driving it (Test Drive, Phase 4) to judge
stability by feel.
"""

from __future__ import annotations

import math

from panda3d.core import Vec3, TransformState, TransparencyAttrib
from panda3d.bullet import BulletRigidBodyNode, BulletBoxShape, BulletVehicle, ZUp

from sim.vehicles.actor import Actor, ControlState
from sim.vehicles.geometry import build_chassis_visual
from sim.vehicles.wheel_rig import mount_wheels
from sim.vehicles.blueprint import total_height
from sim.vehicles import motor as motor_model
from sim.visuals.primitives import make_wireframe_box, make_sphere, make_skid_mark
from sim.core.clock import SIM_DT


class WheeledActor(Actor):
    # A vehicle that's been essentially motionless for this long puts itself
    # to sleep (see pre_step/apply_control below) — deliberately implemented
    # by hand rather than Bullet's own auto-deactivation (which is disabled
    # below, `setDeactivationEnabled(False)`): auto-deactivation wakes a body
    # back up from external forces/contacts, not from a driver's own input,
    # so a parked vehicle wouldn't reliably respond to the next throttle
    # press. Waking is instead tied explicitly to a real "movement signal"
    # in apply_control (see _is_movement_signal), so the sleep/wake contract
    # is exactly the one asked for: still for N seconds -> sleep; new input
    # -> wake, nothing else changes it.
    #
    # A single class-level flag (rather than, say, a constructor arg) so
    # suspension_test/main.py can flip it off for JUST that detached testbed
    # (`WheeledActor._SLEEP_ENABLED = False` right after importing it) without
    # touching this file — the main app keeps the real sleep/wake behavior.
    _SLEEP_ENABLED = True
    _SLEEP_AFTER_SECONDS = 3.0
    _SLEEP_LINEAR_THRESHOLD = 0.05   # m/s
    _SLEEP_ANGULAR_THRESHOLD = 0.05  # rad/s

    # Bullet's raycast suspension only has viscous (velocity-proportional)
    # damping, so a released spring decays asymptotically toward zero but
    # never truly stops on its own — real suspension also has dry/Coulomb
    # friction (bushings, damper seal friction) that a viscous model alone
    # doesn't capture, which is what actually zeroes out residual bounce at
    # rest. Modeled here as an extra force opposing whatever suspension
    # force Bullet just computed, capped at a fraction of the wheel's STATIC
    # load — small enough that it's negligible next to real suspension
    # forces (bump absorption, cornering weight transfer, which run several
    # times static load) but large enough to cancel the tiny residual force
    # left once viscous damping has already done most of the work. See
    # _apply_suspension_friction.
    _SUSPENSION_FRICTION_CAP_FRAC = 0.05

    # Speed-scaled max suspension travel — tuned/validated in
    # suspension_test before being folded into the real vehicle here.
    # effective_cm = _SPEED_TRAVEL_EPS_CM + base_max_travel_cm * (1 -
    # e^(-v_kmh / k)), k = top_speed_kmh / _SPEED_TRAVEL_K_DIV. `_EPS_CM`
    # floors the ABSOLUTE travel at rest (not a fraction of the vehicle's
    # own base travel) so every vehicle keeps a little give even
    # stationary; `_K_DIV` scales the transition off each vehicle's OWN
    # top_speed rather than one constant, since presets span a huge speed
    # range (a tuktuk topping ~65 km/h vs. a sports car ~270 km/h) and a
    # fixed constant would saturate one instantly while barely moving the
    # other. Applied every tick in pre_step via BulletWheel.
    # setMaxSuspensionTravelCm — never edits the blueprint itself.
    _SPEED_TRAVEL_EPS_CM = 1.0
    _SPEED_TRAVEL_K_DIV = 3.0

    # Tyre-road friction coefficient for BOTH the drive and brake grip
    # ceilings below — mirrors LANCER-2D's BrakeModel.mu. Per-blueprint now
    # (powertrain.tire_grip_mu, INTERNALS > BRAKES) — this is the DEFAULT
    # used when a blueprint predates the field. Not yet wired to the
    # ground-surface material (that's the deferred Phase C work).
    _DEFAULT_TIRE_GRIP_MU = 1.0
    _DEFAULT_BRAKE_FRONT_BIAS = 0.65   # fraction of brake force to the front axle, mirrors LANCER-2D's BrakeModel.front_bias

    # Wheel mass (kg) for the rotational-inertia estimate _excess_omega
    # integrates against — scaled off wheel_radius relative to a sedan-scale
    # reference (15kg at 0.33m) since presets span a huge size range (tuktuk
    # to bus) and a single fixed constant (LANCER-2D uses one flat 12kg,
    # fine for its one generic 2D reference vehicle) wouldn't make sense
    # across this fleet.
    _WHEEL_MASS_REF_KG = 15.0
    _WHEEL_RADIUS_REF_M = 0.33

    # Skid marks: one flat dark quad per tick per wheel, laid between last
    # tick's and this tick's ground-contact point, only while slip_state !=
    # "none" (see state() above) — a visible trail for sliding (lockup) and
    # skidding (wheelspin) alike. Capped per-actor (oldest segments removed
    # first) so a long skid doesn't grow the scene graph forever.
    _SKID_MARK_WIDTH_M = 0.15
    _SKID_MARK_MAX_SEGMENTS = 400

    # Steering is a RATE/torque input, not a direct position — control.steer
    # (-1..1) commands how fast the wheel angle turns, not what it IS. The
    # actual angle (self._steer_angle_deg) is persistent state, integrated
    # every apply_control call (at ~SIM_DT per call — every driving input
    # path calls this once per rendered frame, matching SIM_DT's own rate)
    # and clamped to +-max_steer_deg. Three input regions, split at
    # +-_STEER_DEADZONE:
    #   |input| > deadzone   — active push: angle turns at
    #                          input * _STEER_RATE_DEG_S (speed-tapered).
    #   |input| == deadzone  — HOLD: angle stays fixed at whatever it
    #                          currently is (deliberate "detent" feel).
    #   |input| <  deadzone  — auto-centers back toward straight, but at a
    #                          rate that shrinks linearly to 0 as |input|
    #                          approaches the deadzone edge (full
    #                          _STEER_AUTOCENTER_RATE_DEG_S only exactly at
    #                          input=0) — mirrors a real steering wheel's
    #                          self-aligning torque, weaker the more you're
    #                          still nudging it off-center.
    # The REAL CONTROLS steering slider snaps to 0 on release (see
    # pedal_controls.py) rather than gliding, since gliding a RATE command
    # back to zero doesn't by itself return the WHEEL to center — centering
    # is physics' job now, not the UI's.
    # Per-blueprint now (powertrain.{steer_rate_deg_s, steer_autocenter_rate_deg_s,
    # steer_deadzone}, INTERNALS > STEERING) — these are the DEFAULTS used
    # when a blueprint predates the fields.
    _DEFAULT_STEER_RATE_DEG_S = 120.0
    _DEFAULT_STEER_AUTOCENTER_RATE_DEG_S = 90.0
    _DEFAULT_STEER_DEADZONE = 0.1

    # Drivetrain/differential defaults — see __init__ for rationale (both
    # are no-ops so a blueprint predating these fields is unaffected).
    _DEFAULT_GEAR_RATIO = 1.0
    _DEFAULT_DRIVETRAIN_ETA = 1.0
    _DEFAULT_DIFFERENTIAL = "locked"

    def __init__(self, blueprint: dict, simulation, pos=(0, 0, 0), heading: float = 0.0):
        self.bp = blueprint
        self.sim = simulation
        self._still_time = 0.0
        self._asleep = False
        self._steer_angle_deg = 0.0   # persistent physics state — see _STEER_RATE_DEG_S above

        d = blueprint["dims"]
        bt = blueprint["body_template"]
        pwr = blueprint["powertrain"]
        height = total_height(blueprint)
        wheel_r = blueprint.get("wheel_radius", 0.0)

        # The collision box is FIXED to the real vehicle silhouette — nose
        # (front bumper) to tail (rear bumper), ground/tire-bottom (world
        # z=0) to roof top (world z=total_height) — never moved by
        # com_drop/com_offset_x/y. The chassis root sits
        # `total_height/2 + wheel_radius` above the ground at rest
        # (spawn_grounded), so the box's local (relative to root) center-Z is
        # `-wheel_radius` — see blueprint.com_height_above_ground's docstring.
        # Center-Y needs its own correction: geometry.py builds the visual
        # body with the CABIN centered at y=0 (hood/trunk hang off either
        # side by hood_l/trunk_l — see build_car_body_visual), so unless
        # hood_frac == trunk_frac the true nose-to-tail center sits off y=0
        # by (hood_l - trunk_l)/2. Without this the box silently drifted
        # forward/back of the actual body on any preset with asymmetric
        # hood/trunk (visually confirmed: nose poking out one end, box
        # overshooting the other).
        L = d["length"]
        hood_l, trunk_l = L * bt.get("hood_frac", 0.0), L * bt.get("trunk_frac", 0.0)
        box_local_y = (hood_l - trunk_l) / 2.0
        box_local_z = -wheel_r
        self._collision_box_dims = Vec3(d["width"], d["length"], height)
        self._box_local_y = box_local_y
        self._box_local_z = box_local_z
        self._debug_visual = None

        self._chassis_body = BulletRigidBodyNode("vehicle_chassis")
        shape = BulletBoxShape(Vec3(d["width"] / 2, d["length"] / 2, height / 2))
        self._chassis_body.addShape(shape, TransformState.makePos(Vec3(0, box_local_y, box_local_z)))

        # Hidden "ballast" shape: a small extra collision box that biases
        # Bullet's own compound-shape mass/inertia distribution toward
        # com_offset_x/y/com_drop, WITHOUT moving (or being sized anywhere
        # near as large as) the real collision box above. Clamped to stay
        # strictly inside the real box — this is meant to model an internal
        # weight (battery/engine block), never poke through the body or
        # ground. See blueprint.com_height_above_ground for the label this
        # position feeds.
        half_w, half_l, half_h = d["width"] / 2, d["length"] / 2, height / 2
        ballast_half = max(0.05, min(0.25, min(d["width"], d["length"], height) * 0.06))
        margin = ballast_half + 0.01
        com_x = max(-(half_w - margin), min(half_w - margin, blueprint.get("com_offset_x", 0.0)))
        com_y_rel = max(-(half_l - margin), min(half_l - margin, blueprint.get("com_offset_y", 0.0)))
        com_y = box_local_y + com_y_rel
        com_z_rel = max(-(half_h - margin), min(half_h - margin, -blueprint.get("com_drop", 0.0)))
        self._com_local = Vec3(com_x, com_y, box_local_z + com_z_rel)
        ballast = BulletBoxShape(Vec3(ballast_half, ballast_half, ballast_half))
        self._chassis_body.addShape(ballast, TransformState.makePos(self._com_local))

        self._chassis_body.setMass(blueprint["mass"])
        self._chassis_body.setDeactivationEnabled(False)   # see the sleep/wake comment above — we manage this ourselves
        self._chassis_body.setFriction(0.6)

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

        # Wheelbase reference for the Ackermann steering formula below —
        # only ONE axle is ever steerable (multi-axle steering removed per
        # explicit request), so this is just: front_ref_y = that axle's own
        # y; self._rear_reference_y = the midpoint of the (one or more)
        # non-steering axles, or the rear BUMPER if somehow every axle
        # were flagged steer (an unsupported configuration, but this still
        # avoids a zero-lock rather than crashing on it: using any real
        # axle's own position as its own reference would give wheel_L=0,
        # permanently stuck at 0 degrees — the bumper can't coincide with
        # a real axle, so it's always safe).
        n_wheels = self._vehicle.getNumWheels()
        steer_set = set(self._front_indices)
        steer_ys = [self._vehicle.getWheel(i).getChassisConnectionPointCs().y for i in steer_set]
        non_steer_ys = [self._vehicle.getWheel(i).getChassisConnectionPointCs().y
                        for i in range(n_wheels) if i not in steer_set]
        front_ref_y = steer_ys[0] if steer_ys else blueprint["dims"]["length"] / 2.0
        self._rear_reference_y = (sum(non_steer_ys) / len(non_steer_ys) if non_steer_ys
                                  else -blueprint["dims"]["length"] / 2.0)
        self._wheelbase_m = max(0.5, front_ref_y - self._rear_reference_y)

        # Motor torque envelope (constant-torque-below-base-RPM / constant-
        # power-above) replaces the old flat max_engine_force — see
        # sim/vehicles/motor.py. resolve_motor_params derives sane defaults
        # from max_engine_force/top_speed for any blueprint that predates
        # these fields, so existing presets keep driving close to their old
        # feel without needing an immediate retune.
        motor_params = motor_model.resolve_motor_params(pwr, blueprint.get("wheel_radius", 0.33))
        self._max_torque_nm = motor_params["max_torque_nm"]
        self._max_power_kw = motor_params["max_power_kw"]
        self._max_rpm = motor_params["max_rpm"]
        self._speed_gain = motor_params["speed_gain"]
        # Throttle-sensitivity curve (pedal -> mapped fraction) — see
        # sim/vehicles/motor.py::map_throttle / gui/tabs/vehicle/
        # throttle_curve.py's editor widget. Empty/missing = linear
        # passthrough (map_throttle's own fallback), so a blueprint that
        # predates this field behaves exactly as before.
        self._throttle_curve = pwr.get("throttle_curve", [])

        # Drivetrain (single-speed reduction, ported from LANCER-2D's
        # DrivetrainModel) — motor_rpm = wheel_rpm * gear_ratio, available
        # wheel torque = available motor torque * gear_ratio * eta.
        # Defaults (1.0/1.0) are a no-op (motor rpm == wheel rpm, no torque
        # multiplication) so a blueprint predating this feature drives
        # exactly as before; DEFAULT_BLUEPRINT gets more realistic explicit
        # values (see blueprint.py).
        self._gear_ratio = pwr.get("gear_ratio", self._DEFAULT_GEAR_RATIO)
        self._drivetrain_eta = pwr.get("drivetrain_eta", self._DEFAULT_DRIVETRAIN_ETA)

        # Differential — "locked" (default, matches this app's original
        # always-equal-force-split behavior exactly) splits engine force
        # evenly across every driven wheel regardless of load; "open"
        # instead weights each driven wheel's share by its own real-time
        # suspension load (a lifted/unloaded wheel gets near-zero torque
        # instead of an equal share it has no grip to use).
        self._differential = pwr.get("differential", self._DEFAULT_DIFFERENTIAL)

        self._max_brake_force = pwr["max_brake_force"]
        self._max_steer_deg = pwr["max_steer_deg"]
        self._tire_grip_mu = pwr.get("tire_grip_mu", self._DEFAULT_TIRE_GRIP_MU)
        self._brake_front_bias = pwr.get("brake_front_bias", self._DEFAULT_BRAKE_FRONT_BIAS)
        self._steer_rate_deg_s = pwr.get("steer_rate_deg_s", self._DEFAULT_STEER_RATE_DEG_S)
        self._steer_autocenter_rate_deg_s = pwr.get(
            "steer_autocenter_rate_deg_s", self._DEFAULT_STEER_AUTOCENTER_RATE_DEG_S)
        self._steer_deadzone = pwr.get("steer_deadzone", self._DEFAULT_STEER_DEADZONE)

        # Static per-wheel load (N) at rest, even weight split — the
        # reference scale for _SUSPENSION_FRICTION_CAP_FRAC below (see
        # _apply_suspension_friction).
        num_wheels = self._vehicle.getNumWheels()
        self._static_wheel_load = (blueprint["mass"] * 9.81) / num_wheels if num_wheels else 0.0

        # Base config for _apply_speed_scaled_travel below.
        self._base_max_travel_cm = blueprint["suspension"]["max_travel_cm"]
        self._top_speed_kmh = pwr["top_speed"] * 3.6
        self.last_max_travel_cm = self._base_max_travel_cm   # updated every tick; read by suspension_test's telemetry

        # Sliding ("sliding" = vehicle speed exceeds wheel-rpm-implied speed
        # — braking lockup; "skidding" = wheel-rpm-implied speed exceeds
        # vehicle speed — wheelspin) — see _apply_control's engine/brake
        # sections and the `slip`/`wheel_speed` entries in state() below.
        # _excess_omega (rad/s) is the wheel's own rotational-velocity
        # deviation from the kinematic (no-slip) rate, ported from
        # LANCER-2D's identically-named mechanic: +excess = wheelspin,
        # -excess = lockup.
        self._excess_omega = 0.0
        wheel_mass = self._WHEEL_MASS_REF_KG * (wheel_r / self._WHEEL_RADIUS_REF_M) ** 2
        self._wheel_inertia = 0.5 * wheel_mass * wheel_r * wheel_r   # solid-disk approximation

        self._skid_marks: list = []       # NodePaths, oldest first
        self._skid_last_pt: dict = {}     # wheel index -> last contact Vec3 (or None)

        simulation.register_actor(self)

    # ── Actor contract ───────────────────────────────────────────────────

    @staticmethod
    def _is_movement_signal(control: ControlState) -> bool:
        return (abs(control.steer) > 1e-6 or abs(control.throttle) > 1e-6
                or abs(control.brake) > 1e-6 or control.handbrake)

    def apply_control(self, control: ControlState) -> None:
        if self._SLEEP_ENABLED and self._asleep and self._is_movement_signal(control):
            self._chassis_body.setActive(True, True)   # force=True: overrides setDeactivationEnabled(False)'s own hands-off state
            self._asleep = False
            self._still_time = 0.0

        speed_fwd = self.state()["speed_fwd"]   # signed, current forward speed

        # Steering authority (rate, not position) tapers off with speed (a
        # vehicle that still snaps to full lock at 40 m/s is undrivable) —
        # a placeholder curve, not tuned against a human driver yet (that's
        # Phase 4's job).
        steer_scale = 1.0 / (1.0 + abs(speed_fwd) / 20.0)
        abs_steer = abs(control.steer)
        deadzone = self._steer_deadzone
        if abs_steer > deadzone + 1e-9:
            rate = control.steer * self._steer_rate_deg_s * steer_scale
            self._steer_angle_deg += rate * SIM_DT
        elif abs_steer < deadzone - 1e-9 and self._steer_angle_deg != 0.0:
            # Auto-center, weaker the closer |input| sits to the deadzone
            # edge — 0 at input=0 (full rate) to 1 at |input|=deadzone (no
            # movement, matching the HOLD case just below).
            autocenter_scale = 1.0 - (abs_steer / deadzone) if deadzone > 0 else 1.0
            step = self._steer_autocenter_rate_deg_s * autocenter_scale * SIM_DT
            if abs(self._steer_angle_deg) <= step:
                self._steer_angle_deg = 0.0
            else:
                self._steer_angle_deg -= math.copysign(step, self._steer_angle_deg)
        # else: |input| == deadzone exactly (HOLD) — angle stays put.
        self._steer_angle_deg = max(-self._max_steer_deg, min(self._max_steer_deg, self._steer_angle_deg))

        # Ackermann steering: self._steer_angle_deg is the REFERENCE
        # bicycle-model angle (as if there were one wheel per axle); each
        # actual steerable wheel gets its OWN angle solved from its real
        # local (x, y) mount point so every wheel traces a circle around
        # the SAME instantaneous center — the inner wheel of a turn ends up
        # with a larger angle than the outer one, and a second steering
        # axle (front+rear) falls out of the same formula automatically,
        # no separate "front/rear/both" mode needed (unlike LANCER-2D's
        # simpler single-angle-per-axle bicycle model).
        theta_ref = math.radians(self._steer_angle_deg)
        if abs(theta_ref) < 1e-6:
            for i in self._front_indices:
                self._vehicle.setSteeringValue(0.0, i)
        else:
            R = self._wheelbase_m / math.tan(theta_ref)
            for i in self._front_indices:
                conn = self._vehicle.getWheel(i).getChassisConnectionPointCs()
                wheel_L = conn.y - self._rear_reference_y
                denom = R - conn.x
                if abs(denom) < 1e-6:
                    wheel_deg = math.copysign(90.0, theta_ref)
                else:
                    wheel_deg = math.degrees(math.atan(wheel_L / denom))
                self._vehicle.setSteeringValue(wheel_deg, i)

        # Throttle -> TARGET SPEED (not raw force) — ported from LANCER-2D's
        # speed-target pedal model: pedal maps to a target fraction of
        # top_speed, a proportional controller closes the gap, and the
        # commanded accel is clamped to whatever the motor's torque
        # envelope can actually deliver at the current wheel speed, so the
        # result stays force/traction-honest instead of just teleporting
        # toward the target.
        #
        # control.gear is the D/N/R selector: +1 Drive, 0 Neutral (engine
        # fully decoupled — no engine force at all, coasts under whatever
        # road-load/friction the rest of the sim already applies; brakes and
        # steering still work), -1 Reverse (target speed mirrors negative).
        grip_limit = self._tire_grip_mu * self._static_wheel_load   # PER WHEEL
        any_excess = False

        n_driven = len(self._driven_indices)
        gear = control.gear
        if gear == 0 or n_driven == 0:
            for i in self._driven_indices:
                self._vehicle.applyEngineForce(0.0, i)
        else:
            top_speed = self.bp["powertrain"]["top_speed"]
            r = max(0.01, self.bp.get("wheel_radius", 0.33))
            sign = 1.0 if gear > 0 else -1.0
            target = sign * top_speed * motor_model.map_throttle(self._throttle_curve, control.throttle)
            a_cmd = self._speed_gain * (target - speed_fwd)

            # Drivetrain (single-speed reduction, ported from LANCER-2D's
            # DrivetrainModel): the motor spins at gear_ratio times the
            # wheel speed, and whatever torque it can make there gets
            # multiplied back up by gear_ratio*eta once geared down to the
            # wheel — NOT the same as just scaling max_torque_nm directly,
            # since the motor's power-limited ceiling is evaluated at the
            # (higher) MOTOR rpm, not the wheel's own rpm.
            wheel_rpm = abs(speed_fwd) / r * 60.0 / (2.0 * math.pi)
            motor_rpm = wheel_rpm * self._gear_ratio
            avail_motor_torque = motor_model.available_torque(
                self._max_torque_nm, self._max_power_kw, self._max_rpm, motor_rpm)
            avail_wheel_torque = avail_motor_torque * self._gear_ratio * self._drivetrain_eta
            F_max = n_driven * avail_wheel_torque / r
            a_max = F_max / max(1.0, self.bp["mass"])
            a_cmd = max(-a_max, min(a_max, a_cmd))

            F_req = self.bp["mass"] * a_cmd

            # Differential: "locked" (default) splits F_req evenly across
            # every driven wheel, same as this app's original behavior.
            # "open" instead weights each driven wheel's share by its own
            # REAL-TIME suspension load (last tick's — reading it fresh
            # this tick isn't available before doPhysics runs), so a
            # lifted/unloaded wheel gets near-zero torque instead of an
            # equal share it has no grip to use.
            if self._differential == "open" and n_driven > 1:
                loads = []
                for i in self._driven_indices:
                    wheel = self._vehicle.getWheel(i)
                    ray = wheel.getRaycastInfo()
                    loads.append(max(0.0, wheel.getWheelsSuspensionForce()) if ray.isInContact() else 0.0)
                total_load = sum(loads)
                shares = [l / total_load for l in loads] if total_load > 1e-6 else [1.0 / n_driven] * n_driven
            else:
                shares = [1.0 / n_driven] * n_driven

            # Tire-grip clamp: the motor's own torque envelope only bounds
            # what the MOTOR can make, not what the TYRE can hold onto the
            # road — a powerful-enough motor can still ask for more than
            # the tyre's grip_limit. The chassis only ever receives the
            # grip-clamped force; whatever's left over ("excess") spins the
            # wheel faster than the kinematic rate instead — real
            # wheelspin/"skidding" (per this feature's naming — see the
            # class docstring above), not a magic instant grip violation.
            for share, i in zip(shares, self._driven_indices):
                engine_per_wheel = F_req * share
                engine_act = max(-grip_limit, min(grip_limit, engine_per_wheel))
                excess_force = engine_per_wheel - engine_act
                if abs(excess_force) > 1e-6:
                    excess_torque = excess_force * r
                    self._excess_omega += (excess_torque / self._wheel_inertia) * SIM_DT
                    any_excess = True
                self._vehicle.applyEngineForce(engine_act, i)

        # Friction braking — grip-limited (ported from LANCER-2D's
        # BrakeModel.decel_force) AND front/rear biased (ported from
        # LANCER-2D's BrakeModel.front_bias): the pedal's own max_brake_force
        # split front_bias/1-front_bias across axles is still the requested
        # ceiling, but neither axle's PER-WHEEL share can exceed what the
        # tyre's own static load × grip coefficient can actually hold, so a
        # deliberately huge max_brake_force can't produce an unphysical
        # instant stop (this was the missing piece in the originally
        # diagnosed near-zero-speed braking oscillation — see
        # AGENT-INSTRUCTIONS.md's status log). Whatever braking demand
        # exceeds grip_limit is "sliding" (wheel lockup, per this feature's
        # naming) — the wheel under-rotates relative to the kinematic rate.
        n_total = self._vehicle.getNumWheels()
        front_set = set(self._front_indices)
        n_front = len(front_set)
        n_rear = n_total - n_front

        brake_requested = control.brake * self._max_brake_force
        front_share = brake_requested * self._brake_front_bias
        rear_share = brake_requested * (1.0 - self._brake_front_bias)
        front_per_wheel = min(front_share / n_front, grip_limit) if n_front else 0.0
        rear_per_wheel = min(rear_share / n_rear, grip_limit) if n_rear else 0.0
        front_excess = max(0.0, front_share / n_front - grip_limit) if n_front else 0.0
        rear_excess = max(0.0, rear_share / n_rear - grip_limit) if n_rear else 0.0

        driven = set(self._driven_indices)
        handbrake_force = min(self._max_brake_force, grip_limit)
        for i in range(n_total):
            if control.handbrake and i in driven:
                b = handbrake_force
            else:
                b = front_per_wheel if i in front_set else rear_per_wheel
            self._vehicle.setBrake(b, i)

        brake_excess_avg = (front_excess * n_front + rear_excess * n_rear) / n_total if n_total else 0.0
        if brake_requested > 1e-6 and brake_excess_avg > 1e-6:
            excess_torque = brake_excess_avg * max(0.01, self.bp.get("wheel_radius", 0.33))
            self._excess_omega -= (excess_torque / self._wheel_inertia) * SIM_DT
            any_excess = True

        if not any_excess:
            self._excess_omega = 0.0   # tyre regains full traction the instant demand drops within grip

    def _apply_suspension_friction(self) -> None:
        """Counters each wheel's LAST-tick suspension force with an opposing
        force of the same magnitude, capped at `_SUSPENSION_FRICTION_CAP_FRAC
        * _static_wheel_load` — approximates dry/Coulomb friction (which
        actually stops a real spring dead) on top of Bullet's viscous-only
        damping (which alone only decays asymptotically, never quite
        reaching zero — see the class docstring above). One tick of lag
        (reading getWheelsSuspensionForce() from the step that already ran,
        then applying the counter-force for the NEXT step) is negligible at
        this sim's tick rate and avoids needing to hook into Bullet's own
        internal vehicle update. Small versus real suspension forces (bump
        absorption / cornering load transfer run several times static load),
        so this only meaningfully cancels near-zero residual bounce, not
        real suspension response."""
        cap = self._static_wheel_load * self._SUSPENSION_FRICTION_CAP_FRAC
        if cap <= 0.0:
            return
        body_pos = self.root.getPos(self.sim.root)
        for i in range(self._vehicle.getNumWheels()):
            wheel = self._vehicle.getWheel(i)
            ray = wheel.getRaycastInfo()
            if not ray.isInContact():
                continue
            force = wheel.getWheelsSuspensionForce()
            mag = min(abs(force), cap)
            if mag <= 1e-9:
                continue
            normal = ray.getContactNormalWs()
            counter = normal * (-mag if force >= 0.0 else mag)
            rel_pos = ray.getContactPointWs() - body_pos
            self._chassis_body.applyForce(counter, rel_pos)

    def _apply_speed_scaled_travel(self) -> None:
        """Scales each wheel's max suspension travel with current speed —
        see the class docstring above for the formula/reasoning. Pushed to
        BulletWheel.setMaxSuspensionTravelCm every tick (never edits the
        blueprint), so it fully reverts on any rebuild/respawn back to the
        blueprint's own base value."""
        speed_kmh = abs(self.state()["speed_fwd"]) * 3.6
        k = max(self._top_speed_kmh / self._SPEED_TRAVEL_K_DIV, 1e-6)
        multiplier = 1.0 - math.exp(-speed_kmh / k)
        effective_cm = self._SPEED_TRAVEL_EPS_CM + self._base_max_travel_cm * multiplier
        self.last_max_travel_cm = effective_cm
        for i in range(self._vehicle.getNumWheels()):
            self._vehicle.getWheel(i).setMaxSuspensionTravelCm(effective_cm)

    def _update_skid_marks(self) -> None:
        """Lays one flat dark quad per wheel per tick between last tick's
        and this tick's ground-contact point, only while state()'s
        slip_state != "none" — a visible trail for both sliding (lockup)
        and skidding (wheelspin). Marks are parented to the SIMULATION root
        (not self.root), so they stay put on the ground rather than moving
        with the vehicle, and persist past this actor's own removal. Capped
        at _SKID_MARK_MAX_SEGMENTS (oldest removed first).

        Scoped per-wheel by slip TYPE, not blanket-applied to every wheel:
        "skidding" (wheelspin) can only ever be a DRIVEN wheel — a
        non-driven wheel just rolls along at the vehicle's real kinematic
        speed and can't spin independently, so marking it too (as an
        earlier version of this did, gated only on the vehicle-wide
        slip_state) drew marks under wheels that were never actually
        slipping. "sliding" (brake lockup) is left applying to every wheel
        for now, since braking force reaches all 4 — the aggregate
        _excess_omega model doesn't yet track per-axle brake demand
        separately."""
        slip_state = self.state()["slip_state"]
        driven_set = set(self._driven_indices)
        for i in range(self._vehicle.getNumWheels()):
            active = slip_state == "sliding" or (slip_state == "skidding" and i in driven_set)
            ray = self._vehicle.getWheel(i).getRaycastInfo()
            in_contact = ray.isInContact()
            if active and in_contact:
                p = ray.getContactPointWs()
                last = self._skid_last_pt.get(i)
                if last is not None:
                    seg = make_skid_mark(last, p, width=self._SKID_MARK_WIDTH_M)
                    seg.setTransparency(TransparencyAttrib.MAlpha)
                    seg.reparentTo(self.sim.root)
                    self._skid_marks.append(seg)
                    if len(self._skid_marks) > self._SKID_MARK_MAX_SEGMENTS:
                        self._skid_marks.pop(0).removeNode()
                self._skid_last_pt[i] = p
            else:
                self._skid_last_pt[i] = None

    def pre_step(self, dt: float) -> None:
        """BulletVehicle integrates suspension/tire forces inside doPhysics
        itself — this hook adds the dry-friction counter-force (see
        _apply_suspension_friction), the speed-scaled max travel (see
        _apply_speed_scaled_travel), lays skid marks (see
        _update_skid_marks), and runs the sleep timer: once essentially
        motionless for `_SLEEP_AFTER_SECONDS`, force the chassis body
        inactive (a real Bullet sleep — the vehicle costs nothing in the
        physics step until woken). Waking only happens from a genuine
        control input (see apply_control), not from this hook — a
        deliberate one-way gate: wake on input, not on any incidental
        motion."""
        if self._asleep:
            return
        self._apply_suspension_friction()
        self._apply_speed_scaled_travel()
        self._update_skid_marks()
        if not self._SLEEP_ENABLED:
            return
        vel = self._chassis_body.getLinearVelocity()
        ang = self._chassis_body.getAngularVelocity()
        if vel.length() < self._SLEEP_LINEAR_THRESHOLD and ang.length() < self._SLEEP_ANGULAR_THRESHOLD:
            self._still_time += dt
            if self._still_time >= self._SLEEP_AFTER_SECONDS:
                self._chassis_body.setActive(False, True)   # force=True: overrides setDeactivationEnabled(False)
                self._asleep = True
        else:
            self._still_time = 0.0

    def state(self) -> dict:
        vel = self._chassis_body.getLinearVelocity()
        up = self.root.getRelativeVector(self.sim.root, Vec3(0, 0, 1))
        speed_fwd = self.root.getRelativeVector(self.sim.root, vel).y
        r = max(0.01, self.bp.get("wheel_radius", 0.33))
        wheel_speed = speed_fwd + self._excess_omega * r
        slip = speed_fwd - wheel_speed   # >0 = sliding (lockup), <0 = skidding (wheelspin), ~0 = none
        if slip > 0.05:
            slip_state = "sliding"
        elif slip < -0.05:
            slip_state = "skidding"
        else:
            slip_state = "none"
        return {
            "pos": self.root.getPos(),
            "heading": self.root.getH(),
            "speed": vel.length(),
            "speed_fwd": speed_fwd,
            "up_z": up.z,   # 1.0 = perfectly upright; used by stability tests to detect rollover
            "wheel_speed": wheel_speed,   # kinematic + excess_omega*r — see class docstring
            "slip": slip,
            "slip_state": slip_state,
        }

    def mount_node(self, name: str):
        return self.root   # single mount point until Phase 3 needs named sensor frames

    def set_pose(self, pos, heading: float) -> None:
        self.root.setPos(*pos)
        self.root.setH(heading)

    def reset_dynamics(self) -> None:
        self._chassis_body.setLinearVelocity(Vec3(0, 0, 0))
        self._chassis_body.setAngularVelocity(Vec3(0, 0, 0))
        self._vehicle.resetSuspension()

    def set_debug_visual(self, enabled: bool) -> None:
        """Show/hide a wireframe box tracing the ACTUAL (fixed) collision
        shape's extents plus a small marker sphere at the hidden ballast's
        position — the exact numbers physics reads (self._collision_box_dims/
        self._box_local_z / self._com_local), not re-derived estimates. The
        box and marker are no longer necessarily at the same point: the box
        is fixed to the real vehicle silhouette, while the marker tracks
        wherever com_drop/com_offset_x/y currently biases the ballast.
        Toggled from the Vehicle tab / suspension_test's BLUEPRINT panel
        checkbox (VehicleBinding calls this on every rebuild too, so the
        visual survives a field-edit respawn instead of silently
        vanishing)."""
        if enabled and self._debug_visual is None:
            group = self.root.attachNewNode("debug_com_box")
            box = make_wireframe_box(*self._collision_box_dims, color=(0.1, 1.0, 0.1, 1.0))
            box.reparentTo(group)
            box.setPos(0, self._box_local_y, self._box_local_z)
            marker = make_sphere(0.06, 12, 8, color=(1.0, 0.15, 0.15, 1.0))
            marker.reparentTo(group)
            marker.setPos(self._com_local)
            # Debug overlay: always draw on top, ignore depth (so it stays
            # visible even fully inside the solid chassis body), matching
            # the usual convention for engine collision/gizmo overlays.
            group.setBin("fixed", 40)
            group.setDepthTest(False)
            group.setDepthWrite(False)
            self._debug_visual = group
        elif not enabled and self._debug_visual is not None:
            self._debug_visual.removeNode()
            self._debug_visual = None

    def remove(self) -> None:
        self.sim.unregister_actor(self)
        # removeVehicle() appears to already detach the chassis rigid body
        # (a harmless "rigid body not attached" Bullet warning was observed
        # when also calling removeRigidBody afterward) — skipping that here.
        self.sim.physics.removeVehicle(self._vehicle)
        self.root.removeNode()
