"""The Qt-free simulation container: one BulletWorld, a detached scene root,
the feedback bus, and fixed-step physics ticking.

Headless-importable — never touches PyQt6 or Panda3D's GraphicsEngine/
ShowBase. `root` is an ordinary detached NodePath: BulletRigidBodyNode is
itself a PandaNode, so physics bodies and their visual geometry can be built
and stepped with no GraphicsEngine at all (the physics-only training fast
path, PLAN.md Phase 0). GUI code reparents `.root` into a rendered scene;
training/headless code never has to.
"""

from __future__ import annotations

from panda3d.core import NodePath, Vec3
from panda3d.bullet import BulletWorld

from sim.core.clock import SIM_DT, SUBSTEP_DT, N_SUBSTEPS
from sim.feedback import FeedbackBus


class Simulation:
    def __init__(self, gravity: Vec3 = Vec3(0, 0, -9.81)):
        self.physics = BulletWorld()
        self.physics.setGravity(gravity)
        self.root = NodePath("sim_root")   # detached; GUI reparents this under its scene
        self.feedback = FeedbackBus()
        self.tick: int = 0
        self._post_step_callbacks: list = []   # fn(simulation) run once per tick, after physics
        self._actors: list = []   # registered Actor instances; pre_step() runs before physics each tick

    def on_post_step(self, fn) -> None:
        self._post_step_callbacks.append(fn)

    def register_actor(self, actor) -> None:
        self._actors.append(actor)

    def unregister_actor(self, actor) -> None:
        if actor in self._actors:
            self._actors.remove(actor)

    def step(self, dt: float = SIM_DT, substeps: int = N_SUBSTEPS,
              substep_dt: float = SUBSTEP_DT) -> None:
        """Advance exactly one tick. `dt` is normally SIM_DT; a caller doing
        fast-forward should scale `substeps` up with it (see clock.py) to keep
        the physics stable. Every registered actor's `pre_step(dt)` runs first
        (e.g. a two-wheeler's balance torque, a pedestrian's velocity
        slewing) so their forces/velocities are in effect for this step's
        `doPhysics` call. `substep_dt` defaults to the fixed SUBSTEP_DT — a
        caller wanting a different solver frequency (suspension_test's own
        control) passes both `substeps` and `substep_dt` together so the
        pair still covers a full `dt` (substeps * substep_dt >= dt)."""
        for actor in self._actors:
            actor.pre_step(dt)
        self.physics.doPhysics(dt, substeps, substep_dt)
        self.tick += 1
        for cb in self._post_step_callbacks:
            cb(self)

    def body_count(self) -> int:
        return self.physics.getNumRigidBodies()
