"""Glues a vehicle Actor to a Viewport3D for the Vehicle tab: owns the live
blueprint + Actor for one vehicle, rebuilds it on blueprint edits, and (in
Drive mode) redirects WASD to steer/throttle/brake via the viewport's
key-consumer hook (PLAN.md Phase 1).

Scope note: no debounce on field edits (each change rebuilds the actor
immediately — fine for occasional edits, would hitch if done every frame),
and no follow-camera or click-to-teleport yet (both deferred; see
agent-files/AGENT-INSTRUCTIONS.md's status log).
"""

from __future__ import annotations

from PyQt6.QtCore import Qt

from sim.vehicles import blueprint, factory
from sim.vehicles.actor import ControlState
from tools import vehicle_data_sync


class VehicleBinding:
    def __init__(self, viewport, simulation, ground_top_fn, initial_name: str = "sedan"):
        self._vp = viewport
        self._sim = simulation
        self._ground_top_fn = ground_top_fn

        self.name = initial_name
        self.bp = blueprint.load(initial_name)
        self.actor = factory.spawn_grounded(self.bp, simulation, ground_top_fn())
        self.driving = False
        self._debug_visual_enabled = False

    # ── Debug visualization ─────────────────────────────────────────────

    def set_debug_visual(self, enabled: bool) -> None:
        """Show/hide the collision-box + center-of-mass overlay (see
        WheeledActor.set_debug_visual) on the CURRENT actor, and remember
        the setting so it's reapplied automatically after every rebuild —
        without this, editing any field (which respawns a fresh Actor
        instance) would silently drop the overlay. `hasattr` guard: only
        WheeledActor supports this so far; harmless no-op for other
        vclasses if this binding is ever pointed at one."""
        self._debug_visual_enabled = bool(enabled)
        if hasattr(self.actor, "set_debug_visual"):
            self.actor.set_debug_visual(self._debug_visual_enabled)

    def _reapply_debug_visual(self) -> None:
        if hasattr(self.actor, "set_debug_visual"):
            self.actor.set_debug_visual(self._debug_visual_enabled)

    # ── Drive mode ───────────────────────────────────────────────────────

    def set_driving(self, on: bool) -> None:
        self.driving = bool(on)
        self._vp.set_key_consumer(self._on_keys if self.driving else None)

    def _on_keys(self, keys: set) -> None:
        steer = (1.0 if Qt.Key.Key_A in keys else 0.0) - (1.0 if Qt.Key.Key_D in keys else 0.0)
        throttle = 1.0 if Qt.Key.Key_W in keys else 0.0
        brake = 1.0 if Qt.Key.Key_S in keys else 0.0   # no reverse gear yet — brake only
        self.actor.apply_control(ControlState(steer=steer, throttle=throttle, brake=brake))

    # ── Blueprint editing ────────────────────────────────────────────────

    def load_preset(self, name: str) -> None:
        self.name = name
        self.bp = blueprint.load(name)
        self.rebuild()

    def update_field(self, path: tuple, value) -> None:
        d = self.bp
        for k in path[:-1]:
            d = d[k]
        d[path[-1]] = value
        self.rebuild()

    def set_axle_config(self, config: str) -> None:
        """Regenerates `axles` from one of `blueprint.AXLE_CONFIGS`' quick-
        pick templates (e.g. "2+4" = a 2-wheel front axle + a 4-wheel/dual
        rear axle) via `blueprint.default_axles_for_config`. Unlike the old
        wheel-count switcher, this never touches `vclass` — every wheeled
        blueprint shares one generic "wheeled" vclass now, since
        WheeledActor doesn't care about the exact axle topology. Every
        other field (dims, mass, colors, body_template, ...) is left
        untouched, so this is a shape change, not a fresh preset load."""
        d = self.bp["dims"]
        self.bp["axles"] = blueprint.default_axles_for_config(config, d["width"])
        self.rebuild()

    def new_blueprint(self) -> None:
        """The BLUEPRINT panel's "New" button — starts editing a fresh,
        blank blueprint (not tied to any existing preset) and spawns it
        immediately so there's something live to tweak. Not yet saved
        anywhere; Save/Save As persists it under `self.name`."""
        self.name = "untitled"
        self.bp = blueprint.blank_blueprint()
        self.rebuild()

    def delete_current(self) -> bool:
        """The BLUEPRINT panel's "Delete" button — removes the currently
        loaded blueprint's SAVED file, if it has one. Never touches a
        built-in PRESETS entry (those aren't files; deleting a same-named
        saved override just reverts the dropdown back to the built-in
        version). Returns whether anything was actually deleted, so the UI
        knows whether to bother refreshing the preset list."""
        if not blueprint.is_saved(self.name):
            return False
        blueprint.delete(self.name)
        return True

    def rebuild(self) -> None:
        """Tear down and respawn the actor from the current blueprint,
        preserving XY position and heading (so an in-place field edit
        doesn't reset where it's parked) but re-settling Z — a field edit
        (e.g. wheel_radius) changes the correct ground clearance, so keeping
        the old Z outright could leave it floating or clipped."""
        st = self.actor.state()
        self.actor.remove()
        self.actor = factory.spawn_grounded(
            self.bp, self._sim, self._ground_top_fn(),
            x=st["pos"].x, y=st["pos"].y, heading=st["heading"])
        self._reapply_debug_visual()

    def save(self) -> None:
        blueprint.save(self.name, self.bp)
        vehicle_data_sync.upsert_vehicle(vehicle_data_sync.DEFAULT_PATH, self.name)

    def save_as(self, name: str) -> None:
        """Save the current (possibly edited) blueprint under a NEW name,
        and make it the active vehicle identity going forward — a later
        plain Save writes to this new name, not the one it was loaded
        from."""
        self.name = name
        blueprint.save(name, self.bp)
        vehicle_data_sync.upsert_vehicle(vehicle_data_sync.DEFAULT_PATH, name)

    def respawn(self) -> None:
        """Remove the current actor and drop a fresh one at the default
        pose — a quick reset when driving has left it tipped over, stuck,
        or far away, without restarting the app."""
        self.actor.remove()
        self.actor = factory.spawn_grounded(self.bp, self._sim, self._ground_top_fn())
        self._reapply_debug_visual()
