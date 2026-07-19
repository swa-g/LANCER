"""Blender-style orbit / dolly / zoom camera rig for the offscreen Panda3D viewport.

Pure camera math + state — driven externally by Qt mouse/wheel events in
panda_widget.py (the viewport renders to an offscreen buffer and is painted
into a normal QWidget, so Qt owns input; there is no native Panda3D window).
"""

from __future__ import annotations

import math

from panda3d.core import Vec3, Point3, Quat

_MIN_DISTANCE = 0.1     # max zoom-in — lands the grid on 1cm minor / 10cm major
_MAX_DISTANCE = 500.0
_ORBIT_SPEED  = 0.3     # degrees per pixel of drag
_PAN_SPEED    = 0.0015  # world units per pixel, scaled by distance
_ZOOM_STEP    = 0.9     # per wheel notch

_DEFAULT_YAW      = 40.0
_DEFAULT_PITCH    = 25.0
_DEFAULT_DISTANCE = 15.0

# name -> (yaw, pitch) camera looks toward the pivot from this direction
_PRESETS = {
    "top":   (0.0,   90.0),
    "front": (0.0,    0.0),
    "back":  (180.0,  0.0),
    "left":  (-90.0,  0.0),
    "right": (90.0,   0.0),
}

_LABELS = {
    "persp": "Perspective",
    "top": "Top", "front": "Front", "back": "Back",
    "left": "Left", "right": "Right",
}


class OrbitCamera:

    def __init__(self, cam, scene, persp_lens, ortho_lens):
        # `cam` is this viewport's camera NodePath, `scene` its render root —
        # each viewport has its own pair, so the rig is fully per-viewport.
        self._cam        = cam
        self._scene      = scene
        self._persp_lens = persp_lens
        self._ortho_lens = ortho_lens
        self._aspect     = 1.0

        self._pivot        = Point3(0, 0, 0)
        self._yaw          = _DEFAULT_YAW
        self._pitch        = _DEFAULT_PITCH
        self._roll         = 0.0
        self._distance     = _DEFAULT_DISTANCE
        self._mode         = "persp"   # "persp" | preset name | "user_persp" | "user_ortho"
        self._ortho_active = False     # tracked explicitly — Panda3D's getLens() doesn't
                                        # return an object identical (`is`) to what was set

        self._apply()

    # ── Public API — called from Qt mouse/wheel handlers ────────────────

    def orbit(self, dx: float, dy: float) -> None:
        """Free rotation around the pivot (yaw+pitch). In an orthographic
        view, only rotation around the axis perpendicular to the screen
        (the one you can't see) is allowed — free yaw/pitch would break the
        axis-aligned view, so drag becomes roll instead."""
        dx, dy = float(dx), float(dy)
        if self._is_ortho_view():
            self._roll = (self._roll - dx * _ORBIT_SPEED) % 360.0
        else:
            self._yaw   = (self._yaw - dx * _ORBIT_SPEED) % 360.0
            self._pitch = max(-89.0, min(89.0, self._pitch - dy * _ORBIT_SPEED))
        self._mark_user_mode()
        self._apply()

    def look_around(self, dx: float, dy: float) -> None:
        """First-person look: rotate the camera's aim while keeping the camera
        POSITION fixed (the pivot/target slides to stay `distance` ahead of the
        new aim). This is the 'pan/tilt the camera' feel — the scene swings past
        as you drag, the camera doesn't move. Contrast with orbit(), where the
        camera revolves and the target stays put. Same ortho restriction: only
        roll is allowed in an axis-aligned view."""
        dx, dy = float(dx), float(dy)
        if self._is_ortho_view():
            self._roll = (self._roll - dx * _ORBIT_SPEED) % 360.0
            self._mark_user_mode()
            self._apply()
            return

        # Freeze the current camera position, re-aim, then re-place the pivot so
        # the camera ends up exactly where it started (pivot = pos - new offset).
        pos = self._pivot + self._offset(self._yaw, self._pitch, self._distance)
        self._yaw   = (self._yaw + dx * _ORBIT_SPEED) % 360.0
        self._pitch = max(-89.0, min(89.0, self._pitch + dy * _ORBIT_SPEED))
        self._pivot = Point3(pos - self._offset(self._yaw, self._pitch, self._distance))
        self._mark_user_mode()
        self._apply()

    def dolly(self, dx: float, dy: float) -> None:
        """Move the camera (via its pivot) parallel to the ground: horizontal
        drag trucks left/right, vertical drag dollies forward/back. Uses the
        screen right/up axes flattened onto the XY ground plane, so it glides
        over the floor instead of burrowing into it. In an ortho elevation
        (where 'up' is world Z and has no ground projection) vertical drag
        naturally falls back to moving along Z."""
        dx, dy = float(dx), float(dy)
        right, up = self._screen_axes()
        right_g = self._ground_dir(right)
        fwd_g = self._ground_dir(up)
        scale = self._distance * _PAN_SPEED
        self._pivot += right_g * (dx * scale) + fwd_g * (-dy * scale)
        self._apply()

    def zoom(self, notches: float) -> None:
        notches = float(notches)
        factor = _ZOOM_STEP ** notches
        self._distance = max(_MIN_DISTANCE, min(_MAX_DISTANCE, self._distance * factor))
        self._apply()

    def reset_view(self) -> None:
        """Double-click: recenter the pivot on the origin and reset zoom and
        rotation to their defaults, without changing persp/ortho mode."""
        self._pivot    = Point3(0, 0, 0)
        self._distance = _DEFAULT_DISTANCE
        self._roll     = 0.0
        if not self._ortho_active:
            self._yaw   = _DEFAULT_YAW
            self._pitch = _DEFAULT_PITCH
        self._apply()

    def set_view(self, name: str) -> None:
        self._roll = 0.0
        if name == "persp":
            self._mode = "persp"
            self._ortho_active = False
            self._cam.node().setLens(self._persp_lens)
        else:
            self._yaw, self._pitch = _PRESETS[name]
            self._mode = name
            self._ortho_active = True
            self._cam.node().setLens(self._ortho_lens)
        self._apply()

    @property
    def distance(self) -> float:
        return self._distance

    @property
    def is_ortho(self) -> bool:
        return self._ortho_active

    def current_view_label(self) -> str:
        if self._mode in _LABELS:
            return _LABELS[self._mode]
        return "User Ortho" if self._mode == "user_ortho" else "User Perspective"

    def refresh_aspect(self, aspect: float) -> None:
        self._aspect = aspect if aspect > 0 else 1.0
        self._persp_lens.setAspectRatio(self._aspect)
        self._apply_ortho_film_size()

    # ── Camera math ────────────────────────────────────────────────────

    def _mark_user_mode(self) -> None:
        self._mode = "user_ortho" if self._ortho_active else "user_persp"

    def _is_ortho_view(self) -> bool:
        return self._ortho_active

    def _rolled_up(self, base_up: Vec3, forward: Vec3) -> Vec3:
        if self._roll == 0.0:
            return base_up
        q = Quat()
        q.setFromAxisAngle(self._roll, forward)
        return q.xform(base_up)

    def _screen_axes(self):
        cam = self._cam
        right = self._scene.getRelativeVector(cam, Vec3(1, 0, 0))
        # Camera's local +Y is *forward* (Panda3D convention), local +Z is up
        # after lookAt() — using (0,1,0) here would give the forward axis,
        # which made vertical pans read as dolly/zoom. Must be (0,0,1).
        up = self._scene.getRelativeVector(cam, Vec3(0, 0, 1))
        right.normalize()
        up.normalize()
        return right, up

    def _ground_dir(self, v: Vec3) -> Vec3:
        """Project a world direction onto the XY ground plane and renormalize.
        If it has no horizontal component (points straight up/down, e.g. an
        ortho elevation's up axis), return it unchanged."""
        g = Vec3(v.x, v.y, 0.0)
        if g.lengthSquared() > 1e-8:
            g.normalize()
            return g
        return v

    def _offset(self, yaw: float, pitch: float, distance: float) -> Vec3:
        """Vector from the pivot to the camera for a given yaw/pitch/distance.
        Single source of truth shared by _apply() and look_around()."""
        yaw_r   = math.radians(yaw)
        pitch_r = math.radians(pitch)
        return Vec3(
            distance * math.cos(pitch_r) * math.sin(yaw_r),
            -distance * math.cos(pitch_r) * math.cos(yaw_r),
            distance * math.sin(pitch_r),
        )

    def _apply(self) -> None:
        offset = self._offset(self._yaw, self._pitch, self._distance)
        pos = self._pivot + offset
        # Keyed off the actual pitch value, not the "top" mode label: once
        # roll changes the mode to "user_ortho" while still looking straight
        # down, this branch must still fire or lookAt() hits a gimbal
        # singularity (forward parallel to the (0,0,1) up hint used below).
        if self._pitch >= 89.99:
            up_hint = self._rolled_up(Vec3(0, 1, 0), Vec3(0, 0, -1))
        else:
            forward = -offset
            forward.normalize()
            up_hint = self._rolled_up(Vec3(0, 0, 1), forward)
        self._cam.setPos(pos)
        self._cam.lookAt(self._pivot, up_hint)

        self._apply_ortho_film_size()

    def _apply_ortho_film_size(self) -> None:
        aspect = self._aspect
        half = self._distance
        self._ortho_lens.setFilmSize(2 * half * aspect, 2 * half)
