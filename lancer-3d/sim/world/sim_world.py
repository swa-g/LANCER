"""Ground, demo-object physics, and sun-direction math for a Simulation — the
Qt-free half of the old monolithic `World` (PLAN.md Phase 0). Emits collision
feedback events for demo-object impacts. All GL/shader/shadow-map machinery
lives in gui/viewport3d/world_view.py, which reads this module's state
(`ground`, `sun_dir`, ...) to drive rendering; that split is what makes this
module safe to build and step with no GraphicsEngine at all.
"""

from __future__ import annotations

import math
import random

from panda3d.core import Vec3, Point3
from panda3d.bullet import (
    BulletRigidBodyNode, BulletBoxShape, BulletSphereShape,
    BulletConvexHullShape, BulletCylinderShape, BulletCapsuleShape, ZUp,
)

from sim.visuals.primitives import (
    make_cuboid, make_box, make_sphere, make_cylinder, make_cone, make_pyramid,
)
from sim.vehicles.geometry import build_mannequin_visual
from sim.feedback import FeedbackEvent
from sim.world import surfaces

_GROUND_COLOR = (96 / 255, 192 / 255, 96 / 255)

_DEFAULT_MAX_ALT = 60.0
_DEFAULT_AZIMUTH = -180.0   # general sun direction; -180 deg = south (-Y)
_DEFAULT_HOUR = 12.0

_CLICK_IMPULSE = 6.0   # horizontal poke strength
_CLICK_LIFT = 4.0      # upward component of the poke

# Demo-object drop: a few static walls to catch shadows + a batch of dynamic
# solids that fall onto the ground from random spots.
_DEMO_EDGE_MARGIN = 8.0     # keep spawns this far inside the ground footprint
_DEMO_DROP_MIN = 6.0        # dynamic solids spawn this..that high above the ground
_DEMO_DROP_MAX = 16.0
_DEMO_WALLS = 2             # static upright walls per batch
_DEMO_HULL_SEGS = 16        # coarse ring used to build cylinder/cone collision hulls


class SimWorld:
    """Ground + demo-object physics + sun-direction math, attached to a
    Simulation's root/physics world. Pure Panda3D-core + Bullet — safe to
    build and step with no GraphicsEngine, no ShowBase, no PyQt6."""

    def __init__(self, simulation):
        self.sim = simulation
        self.root = simulation.root
        # Two-sided rendering matters for ortho views (see world_view.py for
        # the full explanation) but setTwoSided is plain NodePath state, not a
        # GL call, so it's set here alongside the rest of world_root's setup.
        self.root.setTwoSided(True)

        self.ground_enabled = True
        self.ground = dict(radius=100.0, height=1.0, cx=0.0, cy=0.0, color=_GROUND_COLOR,
                            surface=surfaces.DEFAULT_SURFACE)
        self.sun_state = dict(max_alt=_DEFAULT_MAX_ALT, azimuth=_DEFAULT_AZIMUTH, hour=_DEFAULT_HOUR)
        self.sun_enabled = True
        self.sun_dir = Vec3(0, 0, 1)   # unit vector origin -> sun; kept current by _update_sun()

        self._ground_np = None
        self._ground_body = None
        self.demo_objects: list = []   # [(NodePath, BulletRigidBodyNode), ...]
        self._demo_serial = 0

        self._build_ground()
        self._update_sun()
        simulation.on_post_step(self._emit_collision_events)

    # ── Ground ───────────────────────────────────────────────────────────

    def _build_ground(self) -> None:
        """(Re)create the ground cylinder + its static rigid body. The
        cylinder grows upward from z=0, so its center sits at z = height/2."""
        if self._ground_np is not None:
            if self.ground_enabled:
                self.sim.physics.removeRigidBody(self._ground_body)
            self._ground_np.removeNode()

        g = self.ground
        shape = BulletCylinderShape(g["radius"], g["height"], 2)
        body = BulletRigidBodyNode("ground")   # mass 0 -> static
        body.addShape(shape)
        surface = surfaces.load(g.get("surface", surfaces.DEFAULT_SURFACE))
        body.setFriction(surfaces.friction_for(surface))
        np = self.root.attachNewNode(body)
        np.setPos(g["cx"], g["cy"], g["height"] / 2)

        vis = make_cylinder(g["radius"], g["height"], 64, (*g["color"], 1.0))
        vis.reparentTo(np)

        self._ground_np = np
        self._ground_body = body

        if self.ground_enabled:
            self.sim.physics.attachRigidBody(body)
        else:
            np.hide()

    def set_ground_size(self, radius: float, height: float) -> None:
        self.ground.update(radius=max(radius, 0.01), height=max(height, 0.01))
        self._build_ground()

    def set_ground_center(self, cx: float, cy: float) -> None:
        self.ground.update(cx=cx, cy=cy)
        self._build_ground()

    def set_ground_color(self, rgb) -> None:
        self.ground["color"] = tuple(rgb)
        self._build_ground()

    def set_ground_surface(self, name: str) -> None:
        self.ground["surface"] = name
        self._build_ground()

    def set_ground_enabled(self, on: bool) -> None:
        """Show/hide the ground and toggle its collision (dynamic objects
        fall through when disabled)."""
        self.ground_enabled = bool(on)
        if self._ground_np is None:
            return
        if self.ground_enabled:
            self._ground_np.show()
            self.sim.physics.attachRigidBody(self._ground_body)
        else:
            self._ground_np.hide()
            self.sim.physics.removeRigidBody(self._ground_body)
            # Wake all dynamic bodies so Bullet recalculates contacts after the
            # ground is removed (sleeping objects would otherwise stay "in
            # contact" with the now-absent ground's cached collision state).
            for np, body in self.demo_objects:
                body.setActive(True)

    def ground_top(self) -> float:
        return self.ground["height"]

    # ── Sun ──────────────────────────────────────────────────────────────

    def set_sun(self, max_alt: float | None = None, azimuth: float | None = None,
                hour: float | None = None) -> None:
        if max_alt is not None:
            self.sun_state["max_alt"] = max_alt
        if azimuth is not None:
            self.sun_state["azimuth"] = azimuth
        if hour is not None:
            self.sun_state["hour"] = hour
        self._update_sun()

    def set_sun_enabled(self, on: bool) -> None:
        self.sun_enabled = bool(on)
        self._update_sun()

    def _update_sun(self) -> None:
        """Sun DIRECTION from max-altitude, azimuth, and time-of-day (constant
        intensity — only the direction moves):
          - altitude(h) = max_alt * sin(pi*(h-6)/12): 0 at 06:00, max at noon,
            0 at 18:00, negative (below horizon) at night.
          - azimuth = base azimuth + daily east->west sweep (-90 deg at 06:00,
            0 at noon, +90 deg at 18:00). Base azimuth is the sun's general
            compass direction; -180 deg = south (-Y). Horizontal dir =
            (sin az, cos az), so +X = east, -Y = south.
        """
        max_alt = self.sun_state["max_alt"]
        base_az = self.sun_state["azimuth"]
        h = self.sun_state["hour"]

        beta = math.pi * (h - 6.0) / 12.0
        altitude = max_alt * math.sin(beta)
        azimuth = base_az - 90.0 + 180.0 * (h - 6.0) / 12.0

        alt_r = math.radians(altitude)
        az_r = math.radians(azimuth)
        self.sun_dir = Vec3(
            math.cos(alt_r) * math.sin(az_r),   # +x east
            math.cos(alt_r) * math.cos(az_r),   # +y north (-y south)
            math.sin(alt_r),                    # +z up
        )

    # ── Demo objects (placeholder physics content until Phase 1 vehicles) ──

    def drop_demo_objects(self) -> None:
        """Add a batch of assorted 3D solids at random locations: a couple of
        static upright walls (good shadow receivers), plus a box, sphere,
        cylinder, cone, and pyramid that drop onto the ground under physics.
        Repeated calls accumulate; `clear_demo_objects()` removes them all."""
        for _ in range(_DEMO_WALLS):
            length = random.uniform(6.0, 11.0)
            height = random.uniform(4.0, 7.0)
            thick = random.uniform(0.5, 0.9)
            x, y = self._random_xy()
            vis = make_cuboid(thick, length, height, self._random_color())
            shape = BulletBoxShape(Vec3(thick / 2, length / 2, height / 2))
            self._spawn(vis, shape, Vec3(x, y, self.ground_top() + height / 2),
                        hpr=(random.uniform(0, 360), 0, 0), mass=0.0)

        for spec in self._demo_solid_specs():
            vis, shape, half_h = spec
            x, y = self._random_xy()
            z = self.ground_top() + half_h + random.uniform(_DEMO_DROP_MIN, _DEMO_DROP_MAX)
            hpr = (random.uniform(0, 360), random.uniform(-20, 20), random.uniform(-20, 20))
            self._spawn(vis, shape, Vec3(x, y, z), hpr=hpr, mass=1.0)

    def clear_demo_objects(self) -> None:
        for np, body in self.demo_objects:
            self.sim.physics.removeRigidBody(body)
            np.removeNode()
        self.demo_objects.clear()

    def _demo_solid_specs(self):
        """(visual NodePath, Bullet shape, half-height) for each dynamic solid.
        Includes one basic mannequin (see sim/vehicles/geometry.py) as a
        preview of the placeholder pedestrian visual — there's no pedestrian
        Actor/physics class yet, so it's just dropped as a coarse capsule
        like any other demo shape, not walking or upright-balanced."""
        box_s = random.uniform(2.0, 3.0)
        sph_r = random.uniform(1.1, 1.7)
        cyl_r, cyl_h = random.uniform(0.9, 1.4), random.uniform(2.0, 3.2)
        con_r, con_h = random.uniform(1.1, 1.6), random.uniform(2.2, 3.4)
        pyr_b, pyr_h = random.uniform(2.0, 3.0), random.uniform(2.2, 3.4)
        man_h = random.uniform(1.6, 1.9)
        man_r = man_h * 0.11   # coarse capsule radius approximating torso width
        return [
            (build_mannequin_visual(man_h, self._random_color()),
             BulletCapsuleShape(man_r, max(man_h - 2 * man_r, 0.01), ZUp), man_h / 2),
            (make_box(box_s, self._random_color()),
             BulletBoxShape(Vec3(box_s / 2, box_s / 2, box_s / 2)), box_s / 2),
            (make_sphere(sph_r, 24, 12, self._random_color()),
             BulletSphereShape(sph_r), sph_r),
            (make_cylinder(cyl_r, cyl_h, 24, self._random_color()),
             self._ring_hull(cyl_r, cyl_r, cyl_h), cyl_h / 2),
            (make_cone(con_r, con_h, 24, self._random_color()),
             self._ring_hull(con_r, 0.0, con_h), con_h / 2),
            (make_pyramid(pyr_b, pyr_h, self._random_color()),
             self._pyramid_hull(pyr_b, pyr_h), pyr_h / 2),
        ]

    def _spawn(self, visual, shape, pos: Vec3, hpr=(0, 0, 0), mass: float = 1.0) -> None:
        self._demo_serial += 1
        body = BulletRigidBodyNode(f"demo_{self._demo_serial}")
        body.addShape(shape)
        if mass > 0.0:
            body.setMass(mass)
            body.setFriction(0.6)
            body.setRestitution(0.1)
        else:
            body.setFriction(0.9)   # static
        np = self.root.attachNewNode(body)
        np.setPos(pos)
        np.setHpr(*hpr)
        self.sim.physics.attachRigidBody(body)
        visual.reparentTo(np)
        self.demo_objects.append((np, body))

    def _random_xy(self):
        # NOTE: the ground is a cylinder (radius-based), not a box — an
        # earlier version of this code read g["lx"]/g["ly"], keys that were
        # never actually set on the ground dict, so calling this would raise
        # KeyError. Fixed here to use the real "radius" key.
        g = self.ground
        m = max(g["radius"] - _DEMO_EDGE_MARGIN, 0.0)
        return (g["cx"] + random.uniform(-m, m), g["cy"] + random.uniform(-m, m))

    @staticmethod
    def _random_color():
        return (random.uniform(0.35, 0.9), random.uniform(0.35, 0.9),
                random.uniform(0.35, 0.9), 1.0)

    @staticmethod
    def _ring_hull(r_bottom: float, r_top: float, height: float) -> BulletConvexHullShape:
        """Convex hull for a cylinder (r_top==r_bottom) or cone (r_top==0),
        matching the visual mesh's z-range (-h/2 .. +h/2)."""
        hz = height / 2.0
        shape = BulletConvexHullShape()
        for i in range(_DEMO_HULL_SEGS):
            a = 2.0 * math.pi * i / _DEMO_HULL_SEGS
            c, s = math.cos(a), math.sin(a)
            shape.addPoint(Point3(r_bottom * c, r_bottom * s, -hz))
            if r_top > 0.0:
                shape.addPoint(Point3(r_top * c, r_top * s, hz))
        if r_top <= 0.0:
            shape.addPoint(Point3(0, 0, hz))   # cone apex
        return shape

    @staticmethod
    def _pyramid_hull(base: float, height: float) -> BulletConvexHullShape:
        hb, hz = base / 2.0, height / 2.0
        shape = BulletConvexHullShape()
        for cx, cy in ((-hb, -hb), (hb, -hb), (hb, hb), (-hb, hb)):
            shape.addPoint(Point3(cx, cy, -hz))
        shape.addPoint(Point3(0, 0, hz))
        return shape

    # ── Interaction ──────────────────────────────────────────────────────

    def on_click_ray(self, p_from: Point3, p_to: Point3) -> None:
        """Ray-tests the demo objects; a hit on a dynamic one pokes it with an
        impulse along the click direction so it tumbles away. Called by
        gui/viewport3d/sim_binding.py after converting a viewport click to a
        world-space ray."""
        if not self.demo_objects:
            return
        result = self.sim.physics.rayTestClosest(p_from, p_to)
        if not result.hasHit():
            return
        node = result.getNode()
        if not isinstance(node, BulletRigidBodyNode) or node.getMass() <= 0.0:
            return   # ground or a static wall — nothing to poke
        d = Vec3(p_to - p_from)
        d.z = 0.0
        if d.lengthSquared() > 1e-6:
            d.normalize()
        else:
            d = Vec3(1, 0, 0)
        node.setActive(True)   # wake if it had come to rest
        node.applyCentralImpulse(d * _CLICK_IMPULSE + Vec3(0, 0, _CLICK_LIFT))

    # ── Feedback bus producer ────────────────────────────────────────────

    def _emit_collision_events(self, simulation) -> None:
        """Per-tick FeedbackBus producer: emits a collision.dynamic event for
        each demo body in contact this tick, carrying the manifold's largest
        applied impulse. The first real feedback-channel producer (PLAN.md
        Phase 0) — the full FeedbackFrame schema lands in Phase 2, and actors
        get real ids once Phase 1's registry exists (demo objects use their
        node name as a placeholder actor_id)."""
        dynamic_names = {np.node().getName() for np, body in self.demo_objects if body.getMass() > 0.0}
        if not dynamic_names:
            return
        for manifold in self.sim.physics.getManifolds():
            if manifold.getNumManifoldPoints() == 0:
                continue
            n0 = manifold.getNode0().getName()
            n1 = manifold.getNode1().getName()
            actor_name = n0 if n0 in dynamic_names else (n1 if n1 in dynamic_names else None)
            if actor_name is None:
                continue
            impulse = max((p.getAppliedImpulse() for p in manifold.getManifoldPoints()), default=0.0)
            if impulse <= 0.0:
                continue
            simulation.feedback.emit(FeedbackEvent(
                tick=simulation.tick, actor_id=actor_name,
                channel="collision.dynamic", value=impulse,
            ))
