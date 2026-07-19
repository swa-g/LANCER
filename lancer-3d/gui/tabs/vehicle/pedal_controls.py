"""Mouse-driven accelerator/brake/steering sliders for the Control Panel —
an alternative to Drive mode's WASD (gui/viewport3d/vehicle_binding.py's
_on_keys), with pedal/wheel-like release behavior instead of a plain
QSlider's "stays wherever you let go":

  Accelerator (0..1)  — stays at its released position (normal QSlider
                        behavior); double-click resets it to 0.
  Brake (0..1)        — snaps back to 0 the instant the mouse releases
                        (a momentary/spring-loaded control, not a held one).
  Steering (-1..1)    — ALSO snaps back to 0 on release, same as Brake —
                        this is a steering-wheel TORQUE/rate command (see
                        sim/vehicles/wheeled.py's _STEER_RATE_DEG_S), not a
                        wheel-angle position: releasing the mouse means "no
                        longer applying force," which should read as 0, not
                        some held nonzero rate that would keep turning the
                        actual wheel forever. The self-centering feel (wheel
                        angle drifting back to straight when you're not
                        steering) is now physics' job, not this slider's —
                        see _STEER_AUTOCENTER_RATE_DEG_S in wheeled.py.

Not tied to Drive mode's key_consumer at all — these apply every frame via
the viewport's own frame-callback list (see VehicleControlSliders.bind),
independent of whether Drive/WASD is also toggled on. At rest all three
default to 0 (no throttle/brake/steer), so having both active
simultaneously is harmless — whichever last calls apply_control this frame
wins, and idle sliders never override real WASD input with anything.

A D/N/R selector (3 exclusive buttons) sits above the sliders — Drive/
Neutral/Reverse gate and sign the throttle's target-speed controller (see
sim/vehicles/wheeled.py::apply_control); Neutral fully decouples the engine
(coasts under road-load drag only, brakes/steering still work).

Laid out as "REAL CONTROLS" — the D/N/R row plus a vertical stack of 3
slider rows, meant to sit on the right side of SimControlRow.
"""

from __future__ import annotations

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QSlider, QPushButton, QButtonGroup,
)
from PyQt6.QtCore import Qt

from sim.vehicles.actor import ControlState

_SCALE = 1000   # QSlider is int-only; 1000 steps gives 3-decimal resolution


class _AccelSlider(QSlider):
    """0..1, stays wherever released; double-click resets to 0."""

    def mouseDoubleClickEvent(self, event) -> None:
        super().mouseDoubleClickEvent(event)
        self.setValue(0)


class _BrakeSlider(QSlider):
    """0..1, snaps back to 0 the instant the mouse releases."""

    def mouseReleaseEvent(self, event) -> None:
        super().mouseReleaseEvent(event)
        self.setValue(0)


class _SteerSlider(QSlider):
    """-1..1, snaps back to 0 the instant the mouse releases — a torque/rate
    command (see module docstring), not a position, so releasing means "no
    force applied" (0), same momentary behavior as the Brake slider. Wheel
    self-centering happens in physics now (_STEER_AUTOCENTER_RATE_DEG_S in
    wheeled.py), not here."""

    def mouseReleaseEvent(self, event) -> None:
        super().mouseReleaseEvent(event)
        self.setValue(0)


def _slider_row(theme: dict, name: str, slider: QSlider, value_fmt) -> tuple[QHBoxLayout, QLabel]:
    row = QHBoxLayout()
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(6)
    name_lbl = QLabel(name)
    name_lbl.setStyleSheet(f"color: {theme['label_dim']}; font-size: 10px;")
    name_lbl.setFixedWidth(68)
    slider.setOrientation(Qt.Orientation.Horizontal)
    value_lbl = QLabel(value_fmt(0.0))
    value_lbl.setStyleSheet(f"color: {theme['label_dim']}; font-size: 11px;")
    value_lbl.setFixedWidth(38)
    row.addWidget(name_lbl)
    row.addWidget(slider, 1)
    row.addWidget(value_lbl)
    return row, value_lbl


class VehicleControlSliders(QWidget):
    """"REAL CONTROLS" — a vertical stack of Accelerator/Brake/Steering
    sliders (see module docstring for each one's release behavior), meant
    to sit on the right side of SimControlRow. `bind(world, vehicle_binding)`
    hooks a per-frame callback (via the viewport, one frame of lag versus
    WASD's same-frame path — negligible at 60fps and consistent with this
    codebase's other one-tick-lag mechanisms) that reads the current slider
    values and calls apply_control every frame, regardless of Drive-mode
    state."""

    def __init__(self, theme: dict, parent=None):
        super().__init__(parent)
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(3)

        title = QLabel("REAL CONTROLS")
        title.setStyleSheet(f"color: {theme['label_bright']}; font-size: 10px; font-weight: 600;")
        col.addWidget(title)

        # D/N/R selector — exclusive 3-way, default Drive (+1). Gear values
        # match ControlState.gear directly (+1/0/-1), read in _apply below.
        self._gear = 1
        gear_row = QHBoxLayout()
        gear_row.setContentsMargins(0, 0, 0, 2)
        gear_row.setSpacing(4)
        gear_style = f"""
            QPushButton {{
                background: {theme['btn_bg']}; color: {theme['btn_text']};
                border: 1px solid {theme['input_border']}; border-radius: 3px;
                padding: 2px 0; font-size: 11px;
            }}
            QPushButton:hover {{ background: {theme['btn_hover_bg']}; color: {theme['btn_hover_text']}; }}
            QPushButton:checked {{ background: {theme['accent']}; color: {theme['btn_hover_text']}; }}
        """
        self._gear_group = QButtonGroup(self)
        for label, value in (("D", 1), ("N", 0), ("R", -1)):
            btn = QPushButton(label)
            btn.setCheckable(True)
            btn.setChecked(value == 1)
            btn.setStyleSheet(gear_style)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.toggled.connect(lambda on, v=value: self._on_gear_toggled(on, v))
            self._gear_group.addButton(btn)
            gear_row.addWidget(btn, 1)
        col.addLayout(gear_row)

        self._accel = _AccelSlider()
        self._accel.setRange(0, _SCALE)
        self._brake = _BrakeSlider()
        self._brake.setRange(0, _SCALE)
        self._steer = _SteerSlider()
        self._steer.setRange(-_SCALE, _SCALE)

        accel_row, self._accel_lbl = _slider_row(theme, "Accelerator", self._accel, lambda v: f"{v:.2f}")
        brake_row, self._brake_lbl = _slider_row(theme, "Brake", self._brake, lambda v: f"{v:.2f}")
        steer_row, self._steer_lbl = _slider_row(theme, "Steering", self._steer, lambda v: f"{v:+.2f}")

        self._accel.valueChanged.connect(lambda v: self._accel_lbl.setText(f"{v / _SCALE:.2f}"))
        self._brake.valueChanged.connect(lambda v: self._brake_lbl.setText(f"{v / _SCALE:.2f}"))
        self._steer.valueChanged.connect(lambda v: self._steer_lbl.setText(f"{v / _SCALE:+.2f}"))

        col.addLayout(accel_row)
        col.addLayout(brake_row)
        col.addLayout(steer_row)

    def _on_gear_toggled(self, on: bool, value: int) -> None:
        if on:
            self._gear = value

    def bind(self, world, vehicle_binding) -> None:
        world.viewport.add_frame_callback(lambda _dt: self._apply(vehicle_binding))

    def _apply(self, vehicle_binding) -> None:
        control = ControlState(
            steer=self._steer.value() / _SCALE,
            throttle=self._accel.value() / _SCALE,
            brake=self._brake.value() / _SCALE,
            gear=self._gear,
        )
        vehicle_binding.actor.apply_control(control)
