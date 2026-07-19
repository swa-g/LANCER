"""Glues a Simulation to a Viewport3D: fixed-step physics ticking driven by
the viewport's frame callback, click -> ray -> SimWorld dispatch, and
Run/Pause/Step/real-time-factor bookkeeping for the control-panel + telemetry
UI (PLAN.md Phase 0).

Keeps the pre-split app's behavior of one fixed-SIM_DT step per rendered
frame (no wall-clock catch-up accumulation) — sim/core/clock.py's
FixedStepClock exists for the training loop and Demonstration playback, which
do need real catch-up stepping, but wiring that into the live GUI viewport is
a bigger behavioral change than Phase 0 needs.
"""

from __future__ import annotations

import math
import time

from sim.core.clock import SIM_DT, SUBSTEP_DT


class SimBinding:
    def __init__(self, viewport, simulation, sim_world):
        self._vp = viewport
        self.simulation = simulation
        self.sim_world = sim_world

        self.running = True
        self._last_wall: float | None = None
        self.last_physics_ms = 0.0
        self.real_time_factor = 1.0
        # Overridable substep FREQUENCY (Hz) — Bullet's fixed internal
        # constraint-solver timestep, normally locked at 1/SUBSTEP_DT
        # (240Hz). main app always uses the default; suspension_test's own
        # slider calls set_substep_hz() to retune it live while watching
        # suspension behavior. substeps is recomputed each tick so the pair
        # always covers a full SIM_DT (see Simulation.step's docstring).
        self.substep_hz = 1.0 / SUBSTEP_DT

        viewport.add_frame_callback(self._tick)
        viewport.viewport_clicked.connect(self._on_click)

    def _tick(self, _dt: float) -> None:
        now = time.monotonic()
        wall_dt = 0.0 if self._last_wall is None else max(now - self._last_wall, 1e-6)
        self._last_wall = now
        if self.running:
            self._advance(wall_dt)

    def step_once(self) -> None:
        """Advance exactly one tick regardless of Run/Pause state (the
        control panel's Step button)."""
        now = time.monotonic()
        wall_dt = 0.0 if self._last_wall is None else max(now - self._last_wall, 1e-6)
        self._last_wall = now
        self._advance(wall_dt)

    def set_running(self, on: bool) -> None:
        self.running = bool(on)

    def set_substep_hz(self, hz: float) -> None:
        self.substep_hz = max(1.0, float(hz))

    def _advance(self, wall_dt: float) -> None:
        t0 = time.perf_counter()
        substep_dt = 1.0 / self.substep_hz
        substeps = max(1, math.ceil(SIM_DT / substep_dt))
        self.simulation.step(SIM_DT, substeps, substep_dt)
        self.last_physics_ms = (time.perf_counter() - t0) * 1000.0
        if wall_dt > 0:
            self.real_time_factor = SIM_DT / wall_dt

    def _on_click(self, fx: float, fy: float) -> None:
        ray = self._vp.world_ray(fx, fy)
        if ray is None:
            return
        p_from, p_to = ray
        self.sim_world.on_click_ray(p_from, p_to)
