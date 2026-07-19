"""Compatibility facade: composes a Qt-free Simulation + SimWorld (physics,
ground, demo objects, sun-direction math — sim/world/sim_world.py) with a
WorldView (shaders/shadow-map/lighting — gui/viewport3d/world_view.py) and a
SimBinding (frame stepping, click dispatch — gui/viewport3d/sim_binding.py).

Kept as the one object both tabs attach to a Viewport3D, exposing the exact
public surface (including the underscore-prefixed attributes
gui/tabs/vehicle/world_config.py reads directly: `_ground`, `_ground_enabled`,
`_sky_enabled`, `_sky_color`, `_sun_enabled`, `_sun_state`, `_show_sun`,
`_shadows_enabled`) the original monolithic World did — so neither tab nor
the WORLD config panel needed to change for the Phase 0 sim/gui split
(PLAN.md).
"""

from __future__ import annotations

from sim.core.simulation import Simulation
from sim.world.sim_world import SimWorld
from gui.viewport3d.world_view import WorldView
from gui.viewport3d.sim_binding import SimBinding


class World:
    def __init__(self, viewport):
        self.simulation = Simulation()
        self._sim_world = SimWorld(self.simulation)
        self._view = WorldView(viewport, self._sim_world)
        self.binding = SimBinding(viewport, self.simulation, self._sim_world)
        self.viewport = viewport

    # ── Ground ───────────────────────────────────────────────────────────

    @property
    def _ground(self) -> dict:
        return self._sim_world.ground

    @property
    def _ground_enabled(self) -> bool:
        return self._sim_world.ground_enabled

    def set_ground_size(self, radius: float, height: float) -> None:
        self._sim_world.set_ground_size(radius, height)
        self._view.sync()

    def set_ground_center(self, cx: float, cy: float) -> None:
        self._sim_world.set_ground_center(cx, cy)
        self._view.sync()

    def set_ground_color(self, rgb) -> None:
        self._sim_world.set_ground_color(rgb)
        self._view.sync()

    def set_ground_surface(self, name: str) -> None:
        self._sim_world.set_ground_surface(name)
        self._view.sync()

    def set_ground_enabled(self, on: bool) -> None:
        self._sim_world.set_ground_enabled(on)

    def ground_top(self) -> float:
        return self._sim_world.ground_top()

    # ── Ocean (view-only) ────────────────────────────────────────────────

    @property
    def ocean_enabled(self) -> bool:
        return self._view.ocean_enabled

    @property
    def ocean_color(self) -> tuple:
        return self._view.ocean_color

    def set_ocean_enabled(self, on: bool) -> None:
        self._view.set_ocean_enabled(on)

    def set_ocean_color(self, rgb) -> None:
        self._view.set_ocean_color(rgb)

    # ── Sky (view-only) ──────────────────────────────────────────────────

    @property
    def _sky_enabled(self) -> bool:
        return self._view.sky_enabled

    @property
    def _sky_color(self):
        return self._view.sky_color

    def set_sky_enabled(self, on: bool) -> None:
        self._view.set_sky_enabled(on)

    def set_sky_color(self, rgb) -> None:
        self._view.set_sky_color(rgb)

    # ── Sun ──────────────────────────────────────────────────────────────

    @property
    def _sun_enabled(self) -> bool:
        return self._sim_world.sun_enabled

    @property
    def _sun_state(self) -> dict:
        return self._sim_world.sun_state

    @property
    def _show_sun(self) -> bool:
        return self._view.show_sun

    @property
    def _shadows_enabled(self) -> bool:
        return self._view.shadows_enabled

    def set_sun(self, max_alt=None, azimuth=None, hour=None) -> None:
        self._sim_world.set_sun(max_alt=max_alt, azimuth=azimuth, hour=hour)
        self._view.sync()

    def set_sun_enabled(self, on: bool) -> None:
        self._sim_world.set_sun_enabled(on)
        self._view.sync()

    def set_show_sun(self, on: bool) -> None:
        self._view.set_show_sun(on)

    def set_shadows_enabled(self, on: bool) -> None:
        self._view.set_shadows_enabled(on)

    # ── Demo objects ─────────────────────────────────────────────────────

    def drop_demo_objects(self) -> None:
        self._sim_world.drop_demo_objects()

    def clear_demo_objects(self) -> None:
        self._sim_world.clear_demo_objects()
