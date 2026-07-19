"""BLUEPRINT/EXTERNALS/INTERNALS configuration controls for the Vehicle tab
(gui/tabs/vehicle/tab.py's `_ConfigPanel`, siblings of WORLD/PAYLOAD).

2026-07-17 reorg (per a hand-drawn mockup) — the layout this file now
builds:

  BLUEPRINT — structural / topology choices:
    Preset selector + Spawn (selecting a preset no longer auto-loads it —
    Spawn commits the choice, so browsing the dropdown doesn't rebuild the
    live vehicle on every click).
    New / Save / Save As / Delete (New starts a blank, unsaved blueprint;
    Delete removes the CURRENTLY LOADED blueprint's saved file, never a
    built-in preset — disabled when there isn't one).
    Axle Configuration — one of `blueprint.AXLE_CONFIGS` ("2+4" = a 2-wheel
    front axle + a 4-wheel/dual rear axle), regenerating `axles` on pick.
    A per-axle table: Longitudinal Offset (`y_frac`, 0=front bumper..
    1=rear) + Lateral Offset (cm, single value per axle — the outer wheel's
    "meters from flush", 0=flush/+outward/-inward; disabled for a 1-wheel/
    centered axle).

  EXTERNALS — 5 MUTUALLY COLLAPSIBLE sub-sections (only one open at a
  time, via `make_accordion`), all body_template-gated:
    WHEELS   — Radius/Width (cm) + Rim/Bevel (fractions) + rim color.
    BODY     — body color, L/W/H dimensions (H = body_height, meters), a
               Hood/Trunk Length+Taper table, a read-only "Cabin (Auto)"
               fraction, and a Container checkbox that reveals 3
               length/width/height FRACTIONS OF THE TRUNK when checked.
    ROOF     — L (fraction of cabin_l) / W (fraction of body width) / H
               (RATIO of body_height, 1.0 = as tall as the body) + Offset
               (meters) + read-only auto-computed front/rear windshield
               rake angles (see blueprint.windshield_angles_deg).
    GLASSES  — front/rear windshield enabled + independent Horizontal/
               Vertical frame widths (cm) — the ONLY windshield sizing
               knobs now, glass fills the rest of the hood/roof (or
               body-face) trapezoid; side-window count + first/last/mid
               pillar widths (cm) + the shared vertical inset (unchanged).
    LIGHTS   — front/rear/indicator H then W (cm-equivalent fractions,
               kept as bare fractions here since they're relative to body
               size, not an absolute length); indicator size is shared
               front/rear (one row controls both).

  INTERNALS — 3 mutually collapsible sub-sections, same accordion pattern
  as EXTERNALS:
    MASS & BALANCE — mass, CoM drop, a read-only auto-computed "collision
                     box centroid height" (see blueprint.
                     com_height_above_ground), and a checkbox toggling a
                     debug overlay (wireframe collision box + a marker
                     sphere at the CoM) drawn directly on the live vehicle
                     (see WheeledActor.set_debug_visual /
                     VehicleBinding.set_debug_visual).
    SUSPENSION     — stiffness, damping compression/relaxation, max travel,
                     friction slip, roll influence — previously only
                     editable by hand-editing the blueprint JSON/preset
                     source; this is its first real UI exposure.
    MOTOR          — torque/power envelope, speed-target responsiveness
                     (speed_gain), top speed.
    BRAKES         — brake force ceiling, front/rear bias, tyre grip (μ).
    STEERING       — max angle, turn rate, auto-center rate, hold deadzone.
  wheel_radius/wheel_width (EXTERNALS > WHEELS) and axle topology/position
  (BLUEPRINT) are deliberately NOT duplicated here even though they're just
  as "mechanical" — every field has exactly one home across the panels.

L/W/H-style rows (letter label above a compact spinbox) follow the same
pattern already used in world_config.py's ground R/H/X/Y row. Several rows
display in centimeters while the blueprint stores meters — `scale=100.0` on
that row/field converts (displayed = stored * scale) at both read and
write time; everything else defaults to scale=1.0 (no conversion).

Because switching preset/axle-configuration/container-enabled can change
the *shape* of the editor itself, this widget does a full rebuild
(`_populate()`) on any such change rather than patching individual spinbox
values in place.

Only lists presets whose blueprint has the flat wheel_radius/powertrain
shape these fields assume (any "wheeled" vclass) — pedestrian and
articulated blueprints have a different shape entirely and would KeyError
if edited through this widget; they're sim/-only + smoke-tested until they
get their own editor sections.
"""

from __future__ import annotations

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel, QDoubleSpinBox, QSpinBox,
    QComboBox, QPushButton, QColorDialog, QInputDialog, QLineEdit, QCheckBox,
)
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor

from sim.vehicles import blueprint as bp_store
from sim.vehicles import geometry as _geometry
from sim.vehicles import motor as _motor
from gui.tabs.vehicle.throttle_curve import ThrottleCurveWidget as _ThrottleCurveWidget, DEFAULT_CURVE as _DEFAULT_THROTTLE_CURVE
from gui.widgets import CollapsibleSection, make_accordion, _CHECK_ICON, spinbox_stylesheet

# (letter/label, path, step, lo, hi, scale, unit) — scale=100.0 means the
# spinbox displays/edits the stored (meters) value * 100 (i.e. centimeters).
# `unit` drives the spinbox suffix ("cm"/"m"/"kg"/"N"/"m/s"/"deg") for real
# physical quantities, or "F" for a dimensionless fraction/ratio — fractions
# get no suffix on the SPINBOX, instead " (F)" is appended to the LABEL text
# (see _field_row/_letter_row/_windshield_row).

_UNIT_SUFFIX = {"cm": " cm", "m": " m", "kg": " kg", "N": " N", "m/s": " m/s", "deg": " °"}

# Every spinner's step is 0.01 (in whatever unit that field displays —
# fractions, cm, kg, N, ...) per an explicit, uniform request; only the
# lo/hi range varies per field. Matched by setDecimals(2) everywhere below
# (was 1) so the display actually shows the precision the step implies.
_STEP = 0.01

_WHEEL_ROW = [
    ("Radius", ("wheel_radius",), _STEP, 10.0, 80.0, 100.0, "cm"),
    ("Width", ("wheel_width",),  _STEP, 5.0, 50.0, 100.0, "cm"),
    # rim_size_frac: rim's own outer radius as a fraction of the tyre's
    # visible radius — 1.0 = rim fills the tyre (no sidewall showing),
    # 0.0 = no rim, bare tyre.
    ("Rim", ("body_template", "rim_size_frac"), _STEP, 0.0, 1.0, 1.0, "F"),
    ("Bevel", ("body_template", "tyre_bevel_frac"), _STEP, 0.0, 0.5, 1.0, "F"),
]

# dims now holds only length/width — body_height (the 3rd "H" column here)
# lives in body_template; there's no separate dims.height to keep in sync.
_DIMENSION_ROW = [
    ("Length", ("dims", "length"), _STEP,  1.0, 20.0, 1.0, "m"),
    ("Width", ("dims", "width"),  _STEP, 0.5, 4.0, 1.0, "m"),
    ("Height", ("body_template", "body_height"), _STEP, 0.05, 4.0, 1.0, "m"),
]
_GROUND_CLEARANCE = ("Ground clearance", ("ground_clearance",), _STEP, 0.0, 1.0, 1.0, "m")

# "Taper": 1.0 = no taper (tip at full body height), 0.0 = fully tapered to
# a point — same field as before (hood_height_frac/trunk_height_frac), UI
# label only.
_HOOD_ROW  = [("Length", ("body_template", "hood_frac"), _STEP, 0.0, 0.6, 1.0, "F"),
              ("Taper", ("body_template", "hood_height_frac"), _STEP, 0.0, 1.0, 1.0, "F")]
_TRUNK_ROW = [("Length", ("body_template", "trunk_frac"), _STEP, 0.0, 0.6, 1.0, "F"),
              ("Taper", ("body_template", "trunk_height_frac"), _STEP, 0.0, 1.0, 1.0, "F")]

# Container size, as fractions of the TRUNK's own length / body width /
# body height — only meaningful (and only shown) when container_enabled.
_CONTAINER_FRAC_ROW = [
    ("Length", ("body_template", "container_length_frac"), _STEP, 0.0, 1.5, 1.0, "F"),
    ("Width", ("body_template", "container_width_frac"), _STEP, 0.0, 1.5, 1.0, "F"),
    ("Height", ("body_template", "container_height_frac"), _STEP, 0.0, 3.0, 1.0, "F"),
]

# Roof L/W are fractions (of cabin_l / body width); H is a RATIO of
# body_height (1.0 = roof as tall as the body itself) — not meters.
_ROOF_DIM_ROW = [
    ("Length", ("body_template", "roof_length_frac"), _STEP, 0.0, 1.0, 1.0, "F"),
    ("Width", ("body_template", "roof_width_frac"), _STEP, 0.0, 1.0, 1.0, "F"),
    ("Height", ("body_template", "roof_height_ratio"), _STEP, 0.0, 1.5, 1.0, "F"),
]
_ROOF_OFFSET = ("Offset", ("body_template", "roof_offset_m"), _STEP, -2.0, 2.0, 1.0, "m")

# Upper limits raised (were 50cm) — too tight for wider vehicles (buses/
# trucks) where a windshield frame can legitimately be that wide.
_FRONT_WS_FRAME_H = ("H", ("body_template", "front_windshield_frame_h"), _STEP, 0.0, 100.0, 100.0, "cm")
_FRONT_WS_FRAME_V = ("V", ("body_template", "front_windshield_frame_v"), _STEP, 0.0, 100.0, 100.0, "cm")
_REAR_WS_FRAME_H  = ("H", ("body_template", "rear_windshield_frame_h"), _STEP, 0.0, 100.0, 100.0, "cm")
_REAR_WS_FRAME_V  = ("V", ("body_template", "rear_windshield_frame_v"), _STEP, 0.0, 100.0, 100.0, "cm")
# Upper limits raised (were 30cm / 15cm) — same reason.
_WINDOW_FRAME_ROW = [
    ("First", ("body_template", "window_frame_first"), _STEP, 0.0, 60.0, 100.0, "cm"),
    ("Last", ("body_template", "window_frame_last"), _STEP, 0.0, 60.0, 100.0, "cm"),
    ("Gaps", ("body_template", "window_frame_mid"), _STEP, 0.0, 60.0, 100.0, "cm"),
]
_SIDE_WINDOW_V_FRAME = ("Side window frame V", ("body_template", "glass_frame"), _STEP, 0.0, 30.0, 100.0, "cm")

# Light rows: Height then Width (per the mockup's column order).
_FRONT_LIGHT_ROW = [("Height", ("body_template", "front_light_height_frac"), _STEP, 0.02, 0.5, 1.0, "F"),
                    ("Width", ("body_template", "front_light_width_frac"), _STEP, 0.01, 0.3, 1.0, "F")]
_REAR_LIGHT_ROW  = [("Height", ("body_template", "rear_light_height_frac"), _STEP, 0.02, 0.5, 1.0, "F"),
                    ("Width", ("body_template", "rear_light_width_frac"), _STEP, 0.01, 0.3, 1.0, "F")]
# Indicator size shared front/rear (one pair of fractions, not two).
_INDICATOR_ROW   = [("Height", ("body_template", "indicator_height_frac"), _STEP, 0.02, 0.3, 1.0, "F"),
                    ("Width", ("body_template", "indicator_width_frac"), _STEP, 0.01, 0.2, 1.0, "F")]

# INTERNALS — 5 mutually collapsible sub-sections (same accordion pattern as
# EXTERNALS' WHEELS/BODY/ROOF/GLASSES/LIGHTS): MASS & BALANCE / SUSPENSION /
# MOTOR / BRAKES / STEERING (split out of one flat POWERTRAIN section,
# mirroring LANCER-2D's own Motor/Brakes/Axle-Controllers separation).
# wheel_radius/wheel_width live in EXTERNALS > WHEELS and axle
# topology/position lives in BLUEPRINT — deliberately NOT duplicated here,
# even though they're just as "mechanical" — each field has exactly one
# home. Suspension was previously only editable by hand-editing the
# blueprint JSON/preset source; this is its first real UI exposure.
_MASS_BALANCE_FIELDS = [
    ("Mass", ("mass",), _STEP, 50.0, 10000.0, "kg"),
    ("CoM drop", ("com_drop",), _STEP, 0.0, 2.0, "m"),
    ("CoM offset (lateral)", ("com_offset_x",), _STEP, -2.0, 2.0, "m"),
    ("CoM offset (fore/aft)", ("com_offset_y",), _STEP, -2.0, 2.0, "m"),
]

# Suspension fields are raw Bullet solver coefficients, not real-world
# physical units — no "cm"/"kg"-style suffix applies (max_travel_cm is the
# one exception: it's a literal centimeters value, named for it in the
# schema itself). roll_influence reads naturally as a 0..1-ish coupling
# fraction, hence "(F)"; the rest get no unit tag at all (empty string).
# NOTE per the log: roll_influence's effect is COUNTERINTUITIVE — LOWER
# values resist rollover better, not higher (bit two presets already).
_SUSPENSION_FIELDS = [
    ("Stiffness", ("suspension", "stiffness"), _STEP, 0.0, 150.0, ""),
    ("Damping compression", ("suspension", "damping_compression"), _STEP, 0.0, 20.0, ""),
    ("Damping relaxation", ("suspension", "damping_relaxation"), _STEP, 0.0, 20.0, ""),
    ("Max travel", ("suspension", "max_travel_cm"), _STEP, 0.0, 100.0, "cm"),
    ("Friction slip", ("suspension", "friction_slip"), _STEP, 0.0, 300.0, ""),
    ("Roll influence (lower = more rollover-resistant)", ("suspension", "roll_influence"), _STEP, 0.0, 1.0, "F"),
]

# INTERNALS overhaul (mirroring LANCER-2D's Motor/Brakes/Axle-Controllers
# split, gui/tabs/vehicle_design/internals.py) — POWERTRAIN split into 3
# focused sub-sections instead of one flat list, one per concern actually
# implemented in wheeled.py::apply_control:
#   MOTOR    — torque/power envelope + speed-target responsiveness + top speed
#   BRAKES   — force ceiling, front/rear bias, tyre grip coefficient
#   STEERING — max angle, turn rate, auto-center rate, hold deadzone
_MOTOR_FIELDS = [
    ("Max torque", ("powertrain", "max_torque_nm"), _STEP, 50.0, 20000.0, "Nm"),
    ("Max power", ("powertrain", "max_power_kw"), _STEP, 5.0, 1000.0, "kW"),
    ("Max motor RPM", ("powertrain", "max_rpm"), _STEP, 1000.0, 20000.0, "rpm"),
    ("Speed gain (k)", ("powertrain", "speed_gain"), _STEP, 0.1, 5.0, "F"),
    ("Top speed", ("powertrain", "top_speed"), _STEP, 3.0, 60.0, "m/s"),
]

_BRAKE_FIELDS = [
    ("Brake force", ("powertrain", "max_brake_force"), _STEP, 200.0, 15000.0, "N"),
    ("Front bias", ("powertrain", "brake_front_bias"), _STEP, 0.0, 1.0, "F"),
    ("Grip (μ)", ("powertrain", "tire_grip_mu"), _STEP, 0.1, 2.0, "F"),
]

_STEERING_FIELDS = [
    ("Max steer", ("powertrain", "max_steer_deg"), _STEP, 5.0, 60.0, "deg"),
    ("Turn rate", ("powertrain", "steer_rate_deg_s"), _STEP, 10.0, 500.0, ""),
    ("Autocenter rate", ("powertrain", "steer_autocenter_rate_deg_s"), _STEP, 10.0, 500.0, ""),
    ("Deadzone (hold point)", ("powertrain", "steer_deadzone"), _STEP, 0.0, 0.9, "F"),
]

# Legacy seed defaults for the new BRAKES/STEERING fields on a blueprint
# that predates them — matches wheeled.py's own _DEFAULT_* fallback
# constants exactly, so the UI shows the same values physics already
# falls back to (see _populate()'s seeding block below).
_LEGACY_DEFAULTS = {
    "tire_grip_mu": 1.0, "brake_front_bias": 0.65,
    "steer_rate_deg_s": 120.0, "steer_autocenter_rate_deg_s": 90.0,
    "steer_deadzone": 0.1,
    # Drivetrain no-op defaults (motor rpm == wheel rpm, no torque
    # multiplication) — matches wheeled.py's own fallback exactly, so a
    # legacy preset's driving feel is unaffected until the user explicitly
    # tunes DRIVE TRAIN.
    "gear_ratio": 1.0, "drivetrain_eta": 1.0, "differential": "locked",
}

_DRIVETRAIN_FIELDS = [
    ("Gear ratio", ("powertrain", "gear_ratio"), _STEP, 1.0, 20.0, "F"),
    ("Efficiency", ("powertrain", "drivetrain_eta"), _STEP, 0.5, 1.0, "F"),
]


def _editable_names() -> list[str]:
    names = []
    for name in bp_store.list_names():
        bp = bp_store.load(name)
        if "wheel_radius" in bp and "powertrain" in bp:
            names.append(name)
    return names


class _ColorButton(QPushButton):
    """Swatch button — shows the current color, opens a picker on click.
    (Same small widget as world_config.py's — duplicated rather than
    imported cross-tab-module to keep this file self-contained.)"""

    def __init__(self, rgb: tuple, on_change, parent=None):
        super().__init__(parent)
        self._rgb = tuple(rgb[:3])
        self._on_change = on_change
        self.setFixedHeight(22)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clicked.connect(self._pick)
        self._apply()

    def _apply(self) -> None:
        r, g, b = (int(c * 255) for c in self._rgb)
        self.setStyleSheet(
            f"background: rgb({r},{g},{b}); border: 1px solid #33335a; border-radius: 3px;"
        )

    def set_rgb(self, rgb: tuple) -> None:
        self._rgb = tuple(rgb[:3])
        self._apply()

    def _pick(self) -> None:
        r, g, b = (int(c * 255) for c in self._rgb)
        c = QColorDialog.getColor(QColor(r, g, b), self, "Select Color")
        if c.isValid():
            self._rgb = (c.redF(), c.greenF(), c.blueF())
            self._apply()
            self._on_change(self._rgb + (1.0,))


def _new_content_widget(theme: dict) -> tuple[QWidget, QVBoxLayout]:
    w = QWidget()
    w.setStyleSheet(BlueprintConfigWidget._stylesheet(theme))
    lay = QVBoxLayout(w)
    lay.setContentsMargins(10, 8, 10, 12)
    lay.setSpacing(6)
    return w, lay


def _sub_content_widget(theme: dict) -> tuple[QWidget, QVBoxLayout]:
    """Content wrapper for one EXTERNALS sub-section (WHEELS/BODY/ROOF/
    GLASSES/LIGHTS). Carries its OWN full copy of the shared stylesheet
    rather than relying on inheriting the parent EXTERNALS widget's: this
    content gets wrapped in a `CollapsibleSection`, which calls
    `self.setStyleSheet("border: none;")` on itself — and in Qt, ANY
    setStyleSheet() call on an intermediate ancestor widget fully blocks
    style cascade from widgets further up the tree, even for selectors the
    intermediate widget's own sheet never mentions (confirmed with an
    isolated repro: a QDoubleSpinBox nested one level below a widget with
    even a trivial `"border: none;"` stylesheet rendered completely
    unstyled, ignoring an ancestor's spinbox rule entirely). This is why
    WHEELS/BODY/ROOF/GLASSES/LIGHTS spinboxes looked different from WORLD's
    and BLUEPRINT's — those never cross a CollapsibleSection boundary."""
    w = QWidget()
    w.setStyleSheet(BlueprintConfigWidget._stylesheet(theme))
    lay = QVBoxLayout(w)
    lay.setContentsMargins(10, 8, 10, 10)
    lay.setSpacing(5)
    return w, lay


class BlueprintConfigWidget:
    """Controller (not itself a QWidget) owning the live blueprint editing
    state and three separate content widgets — `blueprint_widget`,
    `externals_widget`, `internals_widget` — meant to be wrapped in their
    own top-level `CollapsibleSection`s by `tab.py`'s `_ConfigPanel`, as
    siblings of WORLD/PAYLOAD rather than nested inside one another."""

    def __init__(self, theme: dict, vehicle_binding):
        self._vb = vehicle_binding
        self._theme = theme

        self.blueprint_widget, self._bp_lay = _new_content_widget(theme)
        self.externals_widget, self._ext_lay = _new_content_widget(theme)
        self.internals_widget, self._int_lay = _new_content_widget(theme)

        self._populate()

    # ── Full rebuild ──────────────────────────────────────────────────────

    @staticmethod
    def _clear(lay: QVBoxLayout) -> None:
        while lay.count():
            item = lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

    def _populate(self) -> None:
        """(Re)builds every row in all three content widgets from the
        current `self._vb.bp` from scratch. Called on init and on any
        change that can alter the editor's shape (preset spawn, axle-
        configuration switch, container-enabled toggle) — a full rebuild
        sidesteps tracking which widgets are still valid for the new shape."""
        self._clear(self._bp_lay)
        self._clear(self._ext_lay)
        self._clear(self._int_lay)

        t = self._theme
        bp = self._vb.bp
        self._spins: list[tuple[tuple, QDoubleSpinBox, float]] = []
        self._body_spins: list[QDoubleSpinBox] = []
        self._block_color_btns: list[tuple[tuple, QPushButton]] = []
        has_body = bool(bp.get("body_template"))

        # ══ BLUEPRINT: preset choice + structural/topology fields ═══════
        preset_row = QHBoxLayout()
        self._preset_combo = QComboBox()
        # The current blueprint might be a fresh "New" or a just-Save-As'd
        # name not yet round-tripped through disk — _editable_names() only
        # sees saved files, so without this the combo can silently select a
        # DIFFERENT entry (setCurrentText no-ops on a missing item for a
        # non-editable combo), and a later Spawn would load the wrong thing.
        names = _editable_names()
        if self._vb.name not in names:
            names = sorted(names + [self._vb.name])
        self._preset_combo.addItems(names)
        self._preset_combo.setCurrentText(self._vb.name)
        self._spawn_btn = QPushButton("Spawn")
        self._spawn_btn.setObjectName("demoBtn")
        self._spawn_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        preset_row.addWidget(self._preset_combo, 1)
        preset_row.addWidget(self._spawn_btn)
        self._bp_lay.addLayout(preset_row)

        action_row = QHBoxLayout()
        self._new_btn = QPushButton("New")
        self._save_btn = QPushButton("Save")
        self._save_as_btn = QPushButton("Save As…")
        self._delete_btn = QPushButton("Delete")
        for b in (self._new_btn, self._save_btn, self._save_as_btn, self._delete_btn):
            b.setObjectName("demoBtn")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            action_row.addWidget(b)
        self._delete_btn.setEnabled(bp_store.is_saved(self._vb.name))
        self._bp_lay.addLayout(action_row)

        axle_cfg_row = QHBoxLayout()
        axle_cfg_row.setContentsMargins(0, 0, 0, 0)
        axcfg_lbl = QLabel("Axle configuration")
        axcfg_lbl.setObjectName("rowLabel")
        self._axle_cfg_combo = QComboBox()
        self._axle_cfg_combo.addItems(bp_store.AXLE_CONFIGS)
        current_cfg = bp_store.axle_config_for(bp.get("axles", [])) if "axles" in bp else None
        if current_cfg:
            self._axle_cfg_combo.setCurrentText(current_cfg)
        axle_cfg_row.addWidget(axcfg_lbl, 1)
        axle_cfg_row.addWidget(self._axle_cfg_combo)
        self._bp_lay.addLayout(axle_cfg_row)

        axle_widget = QWidget()
        axle_lay = QVBoxLayout(axle_widget)
        axle_lay.setContentsMargins(0, 2, 0, 4)
        axle_lay.setSpacing(3)
        self._axle_spins: list[tuple[int, str, QDoubleSpinBox]] = []
        for idx, axle in enumerate(bp.get("axles", [])):
            axle_lay.addWidget(self._sub_label(f"Axle {idx + 1} ({axle['wheel_count']}W) — longitudinal / lateral"))
            axle_lay.addLayout(self._axle_row(idx, axle))
        self._bp_lay.addWidget(axle_widget)

        self._axle_cfg_combo.currentTextChanged.connect(self._on_axle_config_changed)

        # ══ EXTERNALS: 5 mutually collapsible sub-sections ═══════════════
        wheels_content, wheels_lay = _sub_content_widget(t)
        wheels_lay.addLayout(self._letter_row(bp, _WHEEL_ROW))
        wheels_lay.addLayout(self._color_row(bp, "Rim color", ("body_template", "rim_color")))
        # Compensates Bullet's raycast-vehicle resting suspension droop (see
        # wheel_rig.py's mount_wheels docstring) — tune per-vehicle if the
        # tire mesh sits visibly embedded in (raise it) or floating above
        # (lower it) the ground at rest. Missing on any preset predating
        # this field — _field_row's own missing-key default (0.0, clamped
        # into range) would be WRONG here unlike com_offset_x/y, since this
        # field's real default is WHEEL_MOUNT_RAISE (0.35), not 0 — so its
        # initial value is seeded onto the blueprint dict itself, once,
        # right here, before the row is built.
        if "wheel_mount_raise" not in bp:
            bp["wheel_mount_raise"] = _geometry.WHEEL_MOUNT_RAISE
        wheels_lay.addLayout(self._field_row(
            bp, "Mount raise", ("wheel_mount_raise",), _STEP, 0.0, 1.0, unit="m"))
        wheels_sec = CollapsibleSection("WHEELS", t, content=wheels_content)

        body_content, body_lay = _sub_content_widget(t)
        body_lay.addLayout(self._color_row(bp, "Body Color", ("color",)))
        body_lay.addWidget(self._sub_label("Additional Colors:"))
        body_lay.addLayout(self._block_color_quad_row(bp, [
            ("Roof", ("body_template", "roof_color")),
            ("Cabin", ("body_template", "cabin_color")),
            ("Hood", ("body_template", "hood_color")),
            ("Trunk", ("body_template", "trunk_color")),
        ]))
        body_lay.addWidget(self._sub_label("Dimensions (Length / Width / Height)"))
        body_lay.addLayout(self._letter_row(bp, _DIMENSION_ROW))
        label, path, step, lo, hi, scale, unit = _GROUND_CLEARANCE
        body_lay.addLayout(self._field_row(bp, label, path, step, lo, hi, scale, unit, body_gated=False))
        body_lay.addWidget(self._sub_label("Hood (Length frac / Taper)"))
        body_lay.addLayout(self._letter_row(bp, _HOOD_ROW))
        body_lay.addWidget(self._sub_label("Trunk (Length frac / Taper)"))
        body_lay.addLayout(self._letter_row(bp, _TRUNK_ROW))
        bt = bp.get("body_template", {})
        cabin_frac = max(0.0, 1.0 - bt.get("hood_frac", 0.0) - bt.get("trunk_frac", 0.0))
        self._cabin_auto_lbl = QLabel(f"Cabin (Auto) — {cabin_frac:.2f}")
        self._cabin_auto_lbl.setObjectName("subLabel")
        body_lay.addWidget(self._cabin_auto_lbl)
        container_row = QHBoxLayout()
        container_row.setContentsMargins(0, 0, 0, 0)
        cont_lbl = QLabel("Cargo container (needs a trunk)")
        cont_lbl.setObjectName("rowLabel")
        self._container_cb = QCheckBox()
        self._container_cb.setChecked(bool(bt.get("container_enabled", False)))
        container_row.addWidget(cont_lbl, 1)
        container_row.addWidget(self._container_cb)
        body_lay.addLayout(container_row)
        if bt.get("container_enabled", False):
            body_lay.addLayout(self._color_row(bp, "Container color", ("body_template", "container_color")))
            body_lay.addWidget(self._sub_label("Container size (fraction of the TRUNK's own Length/Width/Height)"))
            body_lay.addLayout(self._letter_row(bp, _CONTAINER_FRAC_ROW))
        self._container_cb.toggled.connect(self._on_container_toggled)
        body_sec = CollapsibleSection("BODY", t, content=body_content)

        roof_content, roof_lay = _sub_content_widget(t)
        roof_lay.addWidget(self._sub_label("Dimensions (Length, Width of cabin/body — Height: ratio of body height)"))
        roof_lay.addLayout(self._letter_row(bp, _ROOF_DIM_ROW))
        label, path, step, lo, hi, scale, unit = _ROOF_OFFSET
        roof_lay.addLayout(self._field_row(bp, label, path, step, lo, hi, scale, unit))
        front_deg, rear_deg = bp_store.windshield_angles_deg(bp) if has_body else (90.0, 90.0)
        self._front_ws_angle_lbl = QLabel(f"Front windshield angle (Auto) — {front_deg:.0f}°")
        self._rear_ws_angle_lbl = QLabel(f"Rear windshield angle (Auto) — {rear_deg:.0f}°")
        for lbl in (self._front_ws_angle_lbl, self._rear_ws_angle_lbl):
            lbl.setObjectName("subLabel")
            roof_lay.addWidget(lbl)
        roof_sec = CollapsibleSection("ROOF", t, content=roof_content)

        glass_content, glass_lay = _sub_content_widget(t)
        glass_lay.addLayout(self._windshield_row(bp, "Front windshield", "front_windshield_enabled", _FRONT_WS_FRAME_H, _FRONT_WS_FRAME_V))
        glass_lay.addLayout(self._windshield_row(bp, "Rear windshield", "rear_windshield_enabled", _REAR_WS_FRAME_H, _REAR_WS_FRAME_V))
        win_row = QHBoxLayout()
        win_row.setContentsMargins(0, 0, 0, 0)
        win_lbl = QLabel("Side windows per side")
        win_lbl.setObjectName("rowLabel")
        self._windows_spin = QSpinBox()
        self._windows_spin.setRange(0, 8)
        self._windows_spin.setValue(bt.get("num_windows", 2))
        self._windows_spin.setButtonSymbols(QSpinBox.ButtonSymbols.UpDownArrows)
        self._windows_spin.valueChanged.connect(
            lambda v: self._on_field_changed(("body_template", "num_windows"), v))
        win_row.addWidget(win_lbl, 1)
        win_row.addWidget(self._windows_spin)
        glass_lay.addLayout(win_row)
        glass_lay.addWidget(self._sub_label("Side window pillars (First / Last / Gaps)"))
        glass_lay.addLayout(self._letter_row(bp, _WINDOW_FRAME_ROW))
        label, path, step, lo, hi, scale, unit = _SIDE_WINDOW_V_FRAME
        glass_lay.addLayout(self._field_row(bp, label, path, step, lo, hi, scale, unit))
        glass_sec = CollapsibleSection("GLASSES", t, content=glass_content)

        lights_content, lights_lay = _sub_content_widget(t)
        lights_lay.addWidget(self._sub_label("Front (Height / Width)"))
        lights_lay.addLayout(self._letter_row(bp, _FRONT_LIGHT_ROW))
        lights_lay.addWidget(self._sub_label("Rear (Height / Width)"))
        lights_lay.addLayout(self._letter_row(bp, _REAR_LIGHT_ROW))
        lights_lay.addWidget(self._sub_label("Indicator (Height / Width — shared front/rear)"))
        lights_lay.addLayout(self._letter_row(bp, _INDICATOR_ROW))
        lights_sec = CollapsibleSection("LIGHTS", t, content=lights_content)

        externals_sections = [wheels_sec, body_sec, roof_sec, glass_sec, lights_sec]
        make_accordion(externals_sections)
        for sec in externals_sections:
            self._ext_lay.addWidget(sec)

        # ══ INTERNALS: 3 mutually collapsible sub-sections ═══════════════
        mass_content, mass_lay = _sub_content_widget(t)
        for label, path, step, lo, hi, unit in _MASS_BALANCE_FIELDS:
            mass_lay.addLayout(self._field_row(bp, label, path, step, lo, hi, unit=unit))
        com_height = bp_store.com_height_above_ground(bp) if has_body else 0.0
        self._com_height_lbl = QLabel(f"CoM bias height (Auto) — {com_height:.3f} m")
        self._com_height_lbl.setObjectName("subLabel")
        mass_lay.addWidget(self._com_height_lbl)
        debug_row = QHBoxLayout()
        debug_row.setContentsMargins(0, 0, 0, 0)
        debug_lbl = QLabel("Visualize collision box + CoM")
        debug_lbl.setObjectName("rowLabel")
        self._debug_visual_cb = QCheckBox()
        # Read the persisted flag off VehicleBinding, not a fresh default —
        # _populate() fully rebuilds this whole panel on every field edit,
        # so without this the checkbox would silently reset to unchecked on
        # the very next edit even while the overlay is still showing.
        self._debug_visual_cb.setChecked(getattr(self._vb, "_debug_visual_enabled", False))
        debug_row.addWidget(debug_lbl, 1)
        debug_row.addWidget(self._debug_visual_cb)
        mass_lay.addLayout(debug_row)
        self._debug_visual_cb.toggled.connect(self._vb.set_debug_visual)
        mass_sec = CollapsibleSection("MASS & BALANCE", t, content=mass_content)

        susp_content, susp_lay = _sub_content_widget(t)
        for label, path, step, lo, hi, unit in _SUSPENSION_FIELDS:
            susp_lay.addLayout(self._field_row(bp, label, path, step, lo, hi, unit=unit))
        susp_sec = CollapsibleSection("SUSPENSION", t, content=susp_content)

        # Seed the motor-envelope + BRAKES/STEERING fields onto the
        # blueprint itself (once) for any preset that predates them, using
        # the SAME defaults wheeled.py itself falls back to — so the UI
        # shows the actual currently-effective values (not a generic
        # range-clamped default) the first time a legacy preset's
        # INTERNALS section is opened. Same pattern as the
        # wheel_mount_raise seeding elsewhere in this file.
        if "wheeled" == bp.get("vclass"):
            pwr = bp["powertrain"]
            if "max_torque_nm" not in pwr:
                pwr.update(_motor.resolve_motor_params(pwr, bp.get("wheel_radius", 0.33)))
            for key, default in _LEGACY_DEFAULTS.items():
                pwr.setdefault(key, default)
            if "throttle_curve" not in pwr:
                pwr["throttle_curve"] = [list(p) for p in _DEFAULT_THROTTLE_CURVE]   # fresh copy — never share the default list

        motor_content, motor_lay = _sub_content_widget(t)
        for label, path, step, lo, hi, unit in _MOTOR_FIELDS:
            motor_lay.addLayout(self._field_row(bp, label, path, step, lo, hi, unit=unit))
        motor_lay.addWidget(self._sub_label("Throttle sensitivity curve (pedal -> mapped fraction)"))
        throttle_curve_widget = _ThrottleCurveWidget(t)
        throttle_curve_widget.set_points(bp["powertrain"].get("throttle_curve", _DEFAULT_THROTTLE_CURVE))
        throttle_curve_widget.curve_changed.connect(
            lambda pts: self._on_field_changed(("powertrain", "throttle_curve"), pts))
        motor_lay.addWidget(throttle_curve_widget)
        motor_sec = CollapsibleSection("MOTOR", t, content=motor_content)

        brake_content, brake_lay = _sub_content_widget(t)
        for label, path, step, lo, hi, unit in _BRAKE_FIELDS:
            brake_lay.addLayout(self._field_row(bp, label, path, step, lo, hi, unit=unit))
        brake_sec = CollapsibleSection("BRAKES", t, content=brake_content)

        drivetrain_content, drivetrain_lay = _sub_content_widget(t)
        for label, path, step, lo, hi, unit in _DRIVETRAIN_FIELDS:
            drivetrain_lay.addLayout(self._field_row(bp, label, path, step, lo, hi, unit=unit))
        diff_row = QHBoxLayout()
        diff_row.setContentsMargins(0, 0, 0, 0)
        diff_lbl = QLabel("Differential")
        diff_lbl.setObjectName("rowLabel")
        diff_combo = QComboBox()
        diff_combo.addItems(["locked", "open"])
        diff_combo.setCurrentText(bp["powertrain"].get("differential", "locked"))
        diff_combo.currentTextChanged.connect(
            lambda v: self._on_field_changed(("powertrain", "differential"), v))
        diff_row.addWidget(diff_lbl, 1)
        diff_row.addWidget(diff_combo)
        drivetrain_lay.addLayout(diff_row)
        drivetrain_sec = CollapsibleSection("DRIVE TRAIN", t, content=drivetrain_content)

        steer_content, steer_lay = _sub_content_widget(t)
        for label, path, step, lo, hi, unit in _STEERING_FIELDS:
            steer_lay.addLayout(self._field_row(bp, label, path, step, lo, hi, unit=unit))
        steer_sec = CollapsibleSection("STEERING", t, content=steer_content)

        internals_sections = [mass_sec, susp_sec, motor_sec, drivetrain_sec, brake_sec, steer_sec]
        make_accordion(internals_sections)
        for sec in internals_sections:
            self._int_lay.addWidget(sec)

        self._set_body_fields_enabled(has_body)

        self._spawn_btn.clicked.connect(self._on_spawn_clicked)
        self._new_btn.clicked.connect(self._on_new_clicked)
        self._save_btn.clicked.connect(self._vb.save)
        self._save_as_btn.clicked.connect(self._on_save_as)
        self._delete_btn.clicked.connect(self._on_delete_clicked)

    # ── Field row construction ───────────────────────────────────────────

    @staticmethod
    def _apply_unit(sb: QDoubleSpinBox, unit: str) -> None:
        """Real physical units show as a spinbox suffix (cm/m/kg/N/m/s/deg);
        a dimensionless fraction/ratio ("F") gets no suffix here — its label
        gets " (F)" appended instead (see callers)."""
        if unit and unit != "F":
            sb.setSuffix(_UNIT_SUFFIX.get(unit, f" {unit}"))

    @staticmethod
    def _labeled(label: str, unit: str) -> str:
        return f"{label} (F)" if unit == "F" else label

    def _field_row(self, bp: dict, label: str, path: tuple, step: float, lo: float, hi: float,
                   scale: float = 1.0, unit: str = "", body_gated: bool = True):
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        lbl = QLabel(self._labeled(label, unit))
        lbl.setObjectName("rowLabel")
        sb = QDoubleSpinBox()
        sb.setRange(lo, hi)
        sb.setSingleStep(step)
        sb.setDecimals(2)
        self._apply_unit(sb, unit)
        # A genuinely-missing field (e.g. com_offset_x/y on a blueprint that
        # predates them) defaults to 0.0 clamped into range, NOT `lo` — `lo`
        # is a range bound, not a meaningful default, and for a field whose
        # natural rest value is 0 sitting in the middle of its range (like
        # a +/-2m offset), silently defaulting to the MINIMUM is both wrong
        # and, worse, gets WRITTEN into the blueprint as a real edit below
        # (blockSignals during this initial setValue stops that: without
        # it, setValue away from QDoubleSpinBox's own built-in 0.0 default
        # fires valueChanged immediately at construction, silently
        # committing a phantom edit before the user ever touches anything).
        default = min(max(0.0, lo), hi)
        sb.blockSignals(True)
        sb.setValue(self._read_field(bp, path) * scale if self._has_path(bp, path) else default)
        sb.blockSignals(False)
        sb.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.UpDownArrows)
        sb.valueChanged.connect(lambda v, p=path, s=scale: self._on_field_changed(p, v, s))
        row.addWidget(lbl, 1)
        row.addWidget(sb)
        self._spins.append((path, sb, scale))
        if body_gated and path and path[0] == "body_template":
            self._body_spins.append(sb)
        return row

    def _letter_row(self, bp: dict, items: list) -> QGridLayout:
        """A compact row of letter-labelled spinboxes side by side — same
        pattern as world_config.py's _axis_row."""
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(6)
        grid.setVerticalSpacing(1)
        for col, (letter, path, step, lo, hi, scale, unit) in enumerate(items):
            lbl = QLabel(self._labeled(letter, unit))
            lbl.setObjectName("axisLabel")
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            sb = QDoubleSpinBox()
            sb.setRange(lo, hi)
            sb.setSingleStep(step)
            sb.setDecimals(2)
            self._apply_unit(sb, unit)
            # Same missing-field default fix as _field_row above.
            default = min(max(0.0, lo), hi)
            sb.blockSignals(True)
            sb.setValue(self._read_field(bp, path) * scale if self._has_path(bp, path) else default)
            sb.blockSignals(False)
            sb.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.UpDownArrows)
            sb.valueChanged.connect(lambda v, p=path, s=scale: self._on_field_changed(p, v, s))
            grid.addWidget(lbl, 0, col)
            grid.addWidget(sb, 1, col)
            grid.setColumnStretch(col, 1)
            self._spins.append((path, sb, scale))
            if path[0] == "body_template":
                self._body_spins.append(sb)
        return grid

    def _color_row(self, bp: dict, label: str, path: tuple) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        lbl = QLabel(label)
        lbl.setObjectName("rowLabel")
        rgb = self._read_field(bp, path) if self._has_path(bp, path) else (0.6, 0.6, 0.6, 1.0)
        btn = _ColorButton(rgb, lambda rgba, p=path: self._on_field_changed(p, rgba))
        row.addWidget(lbl, 1)
        row.addWidget(btn)
        return row

    def _block_color_quad_row(self, bp: dict, items: list) -> QHBoxLayout:
        """"Additional Colors" row: one labeled swatch per optional per-block
        override (roof/cabin/hood/trunk), `items` = [(label, path), ...] with
        each `path` under `body_template`. Registered in
        self._block_color_btns so `_reset_block_colors_to_body` can force
        every one of them back to the main Body color whenever it changes —
        Body color is the master; these are always kept in sync with it,
        not an independent choice that merely starts out matching. Picking a
        swatch here repaints that ONE block until the next Body-color
        change resets it back."""
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(10)
        self._block_color_btns: list[tuple[tuple, QPushButton]] = getattr(self, "_block_color_btns", [])
        for label, path in items:
            col = QVBoxLayout()
            col.setSpacing(2)
            lbl = QLabel(label)
            lbl.setObjectName("axisLabel")
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            val = self._read_field(bp, path) if self._has_path(bp, path) else None
            rgb = val if val else bp.get("color", (0.6, 0.6, 0.6, 1.0))
            btn = _ColorButton(rgb, lambda rgba, p=path: self._on_field_changed(p, rgba))
            col.addWidget(lbl)
            col.addWidget(btn, 0, Qt.AlignmentFlag.AlignHCenter)
            row.addLayout(col, 1)
            self._block_color_btns.append((path, btn))
        return row

    def _reset_block_colors_to_body(self) -> None:
        """Called right after Body color changes: unconditionally clears
        every block's stored override back to None (inherit) and repaints
        its swatch to the new Body color — Body color is the single master,
        so ANY change to it immediately overwrites Roof/Cabin/Hood/Trunk,
        even ones the user had previously picked independently."""
        bp = self._vb.bp
        bt = bp.get("body_template")
        if bt is None:
            return
        body_color = bp.get("color", (0.6, 0.6, 0.6, 1.0))
        changed = False
        for path, btn in self._block_color_btns:
            key = path[-1]
            if bt.get(key) is not None:
                bt[key] = None
                changed = True
            btn.set_rgb(body_color)
        if changed:
            self._vb.rebuild()

    def _windshield_row(self, bp: dict, label: str, enabled_key: str,
                        h_field: tuple, v_field: tuple) -> QHBoxLayout:
        """Enabled checkbox + independent Horizontal/Vertical frame spinboxes
        (cm) on one row — the checkbox is the only way to turn a windshield
        off entirely (a frame value alone can't express "no glass here").
        H cuts the frame from the left/right sides, V from the top/bottom."""
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        lbl = QLabel(label)
        lbl.setObjectName("rowLabel")
        bt = bp.get("body_template", {})
        cb = QCheckBox()
        cb.setChecked(bool(bt.get(enabled_key, True)))
        cb.toggled.connect(lambda v, k=enabled_key: self._on_field_changed(("body_template", k), v))
        row.addWidget(cb)
        row.addWidget(lbl, 1)
        for letter, path, step, lo, hi, scale, unit in (h_field, v_field):
            col = QVBoxLayout()
            col.setSpacing(0)
            col_lbl = QLabel(self._labeled(letter, unit))
            col_lbl.setObjectName("axisLabel")
            col_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            sb = QDoubleSpinBox()
            sb.setRange(lo, hi)
            sb.setSingleStep(step)
            sb.setDecimals(2)
            self._apply_unit(sb, unit)
            sb.setFixedWidth(72)
            sb.setValue(self._read_windshield_frame(bp, path, scale, lo))
            sb.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.UpDownArrows)
            sb.valueChanged.connect(lambda v, p=path, s=scale: self._on_field_changed(p, v, s))
            self._spins.append((path, sb, scale))
            self._body_spins.append(sb)
            col.addWidget(col_lbl)
            col.addWidget(sb)
            row.addLayout(col)
        return row

    def _axle_row(self, axle_idx: int, axle: dict) -> QGridLayout:
        """One axle's Y position (longitudinal, fraction of body length
        from the FRONT) + a single lateral offset in cm (the outer wheel's
        "meters from flush", 0=flush/+outward/-inward) — disabled for a
        1-wheel/centered axle. Writes directly into
        `bp["axles"][axle_idx]` (a list, not a dict path) rather than
        through the `(path, spinbox)` tracking `_field_row`/`_letter_row`
        use, since axle entries aren't addressable by a fixed dict-key path."""
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(6)
        grid.setVerticalSpacing(1)

        y_lbl = QLabel("Longitudinal (F)")
        y_lbl.setObjectName("axisLabel")
        y_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        y_sb = QDoubleSpinBox()
        y_sb.setRange(-0.5, 1.5)
        y_sb.setSingleStep(0.01)
        y_sb.setDecimals(2)
        y_sb.setValue(axle["y_frac"])
        y_sb.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.UpDownArrows)
        y_sb.valueChanged.connect(lambda v, i=axle_idx: self._on_axle_changed(i, "y_frac", v))
        grid.addWidget(y_lbl, 0, 0)
        grid.addWidget(y_sb, 1, 0)
        grid.setColumnStretch(0, 1)
        self._axle_spins.append((axle_idx, "y_frac", y_sb))

        lat_lbl = QLabel("Lateral")
        lat_lbl.setObjectName("axisLabel")
        lat_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lat_sb = QDoubleSpinBox()
        lat_sb.setRange(-100.0, 100.0)
        lat_sb.setSingleStep(0.01)
        lat_sb.setDecimals(2)
        lat_sb.setSuffix(" cm")
        lat_sb.setValue(axle["lateral_offset"] * 100.0)
        lat_sb.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.UpDownArrows)
        lat_sb.setEnabled(axle["wheel_count"] != 1)
        lat_sb.valueChanged.connect(lambda v, i=axle_idx: self._on_axle_changed(i, "lateral_offset", v / 100.0))
        grid.addWidget(lat_lbl, 0, 1)
        grid.addWidget(lat_sb, 1, 1)
        grid.setColumnStretch(1, 1)
        self._axle_spins.append((axle_idx, "lateral_offset", lat_sb))

        # Explicit per-axle Driven/Steer toggles — previously only settable
        # indirectly via the Axle Configuration quick-pick template
        # (default_axles_for_config) or by hand-editing a preset's source;
        # this is their first direct UI exposure. Multiple steerable axles
        # Multiple axles can be Driven (more overall torque — see
        # WheeledActor.apply_control's F_max scaling with n_driven), but
        # only ONE axle is ever steerable — Steer is exclusive across
        # axles (checking one unchecks the rest), matching wheeled.py's
        # single-steer-axle Ackermann geometry.
        driven_cb = QCheckBox("Driven")
        driven_cb.setChecked(bool(axle.get("driven", False)))
        driven_cb.toggled.connect(lambda v, i=axle_idx: self._on_axle_changed(i, "driven", v))
        steer_cb = QCheckBox("Steer")
        steer_cb.setChecked(bool(axle.get("steer", False)))
        steer_cb.toggled.connect(lambda v, i=axle_idx: self._on_axle_steer_changed(i, v))
        grid.addWidget(driven_cb, 0, 2)
        grid.addWidget(steer_cb, 1, 2)

        return grid

    @staticmethod
    def _sub_label(text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setObjectName("subLabel")
        return lbl

    @staticmethod
    def _read_field(bp: dict, path: tuple):
        d = bp
        for k in path:
            d = d[k]
        return d

    def _read_windshield_frame(self, bp: dict, path: tuple, scale: float, lo: float) -> float:
        """Reads a front/rear_windshield_frame_h|_v field, falling back to
        the old singular front/rear_windshield_frame (same value the
        renderer falls back to — see geometry.py) for a blueprint saved
        before the H/V split, so the panel doesn't show a stale 0 for an
        already-customized value."""
        if self._has_path(bp, path):
            return self._read_field(bp, path) * scale
        legacy_path = path[:-1] + (path[-1].rsplit("_", 1)[0],)
        if self._has_path(bp, legacy_path):
            return self._read_field(bp, legacy_path) * scale
        return lo

    def _refresh_auto_labels(self) -> None:
        """Updates the read-only "Cabin (Auto)", windshield-angle, and CoM-
        height labels — cheap enough to just call unconditionally after any
        field edit rather than tracking exactly which paths affect them."""
        bp = self._vb.bp
        bt = bp.get("body_template")
        if not bt:
            return
        cabin_frac = max(0.0, 1.0 - bt.get("hood_frac", 0.0) - bt.get("trunk_frac", 0.0))
        if hasattr(self, "_cabin_auto_lbl"):
            self._cabin_auto_lbl.setText(f"Cabin (Auto) — {cabin_frac:.2f}")
        if hasattr(self, "_front_ws_angle_lbl"):
            front_deg, rear_deg = bp_store.windshield_angles_deg(bp)
            self._front_ws_angle_lbl.setText(f"Front windshield angle (Auto) — {front_deg:.0f}°")
            self._rear_ws_angle_lbl.setText(f"Rear windshield angle (Auto) — {rear_deg:.0f}°")
        if hasattr(self, "_com_height_lbl"):
            com_height = bp_store.com_height_above_ground(bp)
            self._com_height_lbl.setText(f"CoM bias height (Auto) — {com_height:.3f} m")

    def _on_field_changed(self, path: tuple, value, scale: float = 1.0) -> None:
        self._vb.update_field(path, value / scale if scale != 1.0 else value)
        self._refresh_auto_labels()
        if path == ("color",):
            self._reset_block_colors_to_body()

    def _on_axle_changed(self, axle_idx: int, key: str, value: float) -> None:
        self._vb.bp["axles"][axle_idx][key] = value
        self._vb.rebuild()

    def _on_axle_steer_changed(self, axle_idx: int, checked: bool) -> None:
        """Steer is exclusive across axles — only one axle is ever
        steerable (wheeled.py's Ackermann geometry assumes exactly one).
        Checking this axle's box unchecks every other axle's; unchecking
        it just clears this one. Repopulates (not just rebuilds) since
        OTHER axle rows' checkboxes also need to visually update."""
        axles = self._vb.bp["axles"]
        if checked:
            for i, ax in enumerate(axles):
                ax["steer"] = (i == axle_idx)
        else:
            axles[axle_idx]["steer"] = False
        self._vb.rebuild()
        self._populate()

    def _on_container_toggled(self, checked: bool) -> None:
        self._vb.update_field(("body_template", "container_enabled"), checked)
        self._populate()

    def _on_save_as(self) -> None:
        name, ok = QInputDialog.getText(
            self.blueprint_widget, "Save As", "New blueprint name:", QLineEdit.EchoMode.Normal, "")
        name = name.strip()
        if not ok or not name:
            return
        self._vb.save_as(name)
        self._populate()

    def _on_spawn_clicked(self) -> None:
        name = self._preset_combo.currentText()
        if not name:
            return
        self._vb.load_preset(name)
        self._populate()

    def _on_new_clicked(self) -> None:
        self._vb.new_blueprint()
        self._populate()

    def _on_delete_clicked(self) -> None:
        self._vb.delete_current()
        self._populate()

    def _on_axle_config_changed(self, config: str) -> None:
        if not config:
            return
        self._vb.set_axle_config(config)
        self._populate()

    def _set_body_fields_enabled(self, enabled: bool) -> None:
        """Disable (not just skip-refreshing) the body-shape/light fields
        while a preset without body_template is selected, so editing one
        can't KeyError either — not just refreshing it."""
        for sb in self._body_spins:
            sb.setEnabled(enabled)
        self._windows_spin.setEnabled(enabled)

    @staticmethod
    def _has_path(bp: dict, path: tuple) -> bool:
        d = bp
        for k in path:
            if not isinstance(d, dict) or k not in d:
                return False
            d = d[k]
        return True

    @staticmethod
    def _stylesheet(t: dict) -> str:
        return f"""
            QWidget {{ background: {t['collapsible_open_bg']}; }}
            QLabel#rowLabel {{ color: {t['label_dim']}; font-size: 12px; }}
            QLabel#subLabel {{
                color: {t['label_dim']}; font-size: 11px; padding-top: 3px;
            }}
            QLabel#axisLabel {{ color: {t['label_dim']}; font-size: 10px; font-weight: 600; }}
            QComboBox {{
                background: {t['input_bg']}; color: {t['input_text']};
                border: 1px solid {t['input_border']}; border-radius: 3px;
                padding: 2px 4px; font-size: 12px; min-height: 20px;
            }}
            {spinbox_stylesheet(t)}
            QCheckBox {{ background: transparent; spacing: 6px; }}
            QCheckBox::indicator {{ width: 16px; height: 16px; border-radius: 3px; }}
            QCheckBox::indicator:unchecked {{
                border: 2px solid {t['label_bright']}; background: {t['input_bg']};
            }}
            QCheckBox::indicator:unchecked:hover {{ border: 2px solid {t['accent']}; }}
            QCheckBox::indicator:checked {{
                border: 2px solid {t['accent']}; background: {t['accent']};
                image: url({_CHECK_ICON});
            }}
            QPushButton#demoBtn {{
                background: {t['btn_bg']}; color: {t['btn_text']};
                border: 1px solid {t['input_border']}; border-radius: 3px;
                padding: 4px 10px; font-size: 12px;
            }}
            QPushButton#demoBtn:hover {{
                background: {t['btn_hover_bg']}; color: {t['btn_hover_text']};
                border: 1px solid {t['accent']};
            }}
            QPushButton#demoBtn:disabled {{
                color: {t['label_dim']}; border: 1px solid {t['border']};
            }}
        """
