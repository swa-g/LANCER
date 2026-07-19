"""WORLD configuration controls for the Vehicle tab — drives a viewport `World`.

Four groups, each headed by an enable/disable checkbox:
  GROUND — dimensions (L/B/H), position (X/Y), color
  SKY    — color
  SUN    — show-sun, max-altitude / azimuth / time-of-day sliders, shadows
  CUBE   — (enable only)

Every control writes straight through to the bound `World`, so the viewport
updates live. Sliders show a value label and reset to their default on
double-click.
"""

from __future__ import annotations

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel, QDoubleSpinBox,
    QCheckBox, QPushButton, QColorDialog, QSlider, QComboBox,
)
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QColor

from gui.widgets import _CHECK_ICON, spinbox_stylesheet
from sim.world import surfaces


# ── Small reusable controls ──────────────────────────────────────────────────

class _ColorButton(QPushButton):
    """Swatch button — shows the current color, opens a picker on click."""

    color_changed = pyqtSignal(tuple)   # (r, g, b) floats in 0..1

    def __init__(self, rgb: tuple, parent=None):
        super().__init__(parent)
        self._rgb = tuple(rgb)
        self.setFixedHeight(22)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clicked.connect(self._pick)
        self._apply()

    def rgb(self) -> tuple:
        return self._rgb

    def _apply(self) -> None:
        r, g, b = (int(c * 255) for c in self._rgb)
        self.setStyleSheet(
            f"background: rgb({r},{g},{b}); border: 1px solid #33335a; border-radius: 3px;"
        )

    def _pick(self) -> None:
        r, g, b = (int(c * 255) for c in self._rgb)
        c = QColorDialog.getColor(QColor(r, g, b), self, "Select Color")
        if c.isValid():
            self._rgb = (c.redF(), c.greenF(), c.blueF())
            self._apply()
            self.color_changed.emit(self._rgb)


def _spin(minimum: float, maximum: float, value: float, step: float = 1.0,
          decimals: int = 2) -> QDoubleSpinBox:
    sb = QDoubleSpinBox()
    sb.setRange(minimum, maximum)
    sb.setSingleStep(step)
    sb.setDecimals(decimals)
    sb.setValue(value)
    sb.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.UpDownArrows)
    return sb


class _Slider(QSlider):
    """Horizontal slider that emits `double_clicked` (for reset-to-default)."""

    double_clicked = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(Qt.Orientation.Horizontal, parent)

    def mouseDoubleClickEvent(self, event) -> None:
        self.double_clicked.emit()
        super().mouseDoubleClickEvent(event)


class LabeledSlider(QWidget):
    """Named slider over a float range with a live value label; double-click
    resets to the default. Integer-backed at the given step resolution."""

    value_changed = pyqtSignal(float)

    def __init__(self, name: str, minimum: float, maximum: float, default: float,
                 step: float, fmt, parent=None):
        super().__init__(parent)
        self._name = name
        self._min = minimum
        self._step = step
        self._default = default
        self._fmt = fmt   # callable(value) -> str
        self._steps = max(1, round((maximum - minimum) / step))

        vbox = QVBoxLayout(self)
        vbox.setContentsMargins(0, 2, 0, 2)
        vbox.setSpacing(2)

        self._label = QLabel()
        self._label.setObjectName("sliderLabel")

        self._slider = _Slider()
        self._slider.setRange(0, self._steps)
        self._slider.setValue(self._to_int(default))
        self._slider.valueChanged.connect(self._on_change)
        self._slider.double_clicked.connect(self.reset)

        vbox.addWidget(self._label)
        vbox.addWidget(self._slider)
        self._update_label()

    def _to_int(self, v: float) -> int:
        return round((v - self._min) / self._step)

    def value(self) -> float:
        return self._min + self._slider.value() * self._step

    def reset(self) -> None:
        self._slider.setValue(self._to_int(self._default))

    def _on_change(self, _i: int) -> None:
        self._update_label()
        self.value_changed.emit(self.value())

    def _update_label(self) -> None:
        self._label.setText(f"{self._name}   {self._fmt(self.value())}")


def _clock(v: float) -> str:
    h = int(v) % 24
    m = int(round((v - int(v)) * 60))
    if m == 60:
        h = (h + 1) % 24
        m = 0
    return f"{h:02d}:{m:02d}"


# ── Main widget ──────────────────────────────────────────────────────────────

class WorldConfigWidget(QWidget):
    """Ground / Sky / Sun / Cube groups, each with an enable toggle, bound to a
    `World`."""

    def __init__(self, theme: dict, world, parent=None):
        super().__init__(parent)
        self._world = world
        t = theme
        self.setStyleSheet(self._stylesheet(t))

        outer = QVBoxLayout(self)
        outer.setContentsMargins(10, 8, 10, 12)
        outer.setSpacing(4)

        g = world._ground

        # ── OCEAN ───────────────────────────────────────────────────────
        ocean_body, ocean_lay = self._group(outer, "OCEAN", world.ocean_enabled,
                                            world.set_ocean_enabled)
        self._ocean_color = _ColorButton(world.ocean_color)
        ocean_lay.addLayout(self._labeled_row("Color", self._ocean_color))
        self._ocean_color.color_changed.connect(world.set_ocean_color)

        # ── GROUND ──────────────────────────────────────────────────────
        ground_body, ground_lay = self._group(outer, "GROUND", world._ground_enabled,
                                               world.set_ground_enabled)
        self._radius  = _spin(0.1, 10000.0, g["radius"], step=0.1)
        self._height  = _spin(0.1, 1000.0, g["height"], step=0.1)
        self._cx      = _spin(-5000.0, 5000.0, g["cx"], step=0.1)
        self._cy      = _spin(-5000.0, 5000.0, g["cy"], step=0.1)
        self._ground_color = _ColorButton(g["color"])

        ground_lay.addWidget(self._sub_label("Dimensions / Position (Radius · Height · X · Y)"))
        ground_lay.addLayout(self._axis_row(("Radius", self._radius), ("Height", self._height),
                                            ("X", self._cx), ("Y", self._cy)))
        ground_lay.addLayout(self._labeled_row("Color", self._ground_color))

        # Surface material (sim/world/surfaces.py) — only "grass" ships for
        # now; the schema (rigid/deformable, friction/texture vs.
        # deformation-capacity/cohesiveness) exists so more terrain types
        # can be added later without touching ground geometry code.
        self._surface_combo = QComboBox()
        self._surface_combo.addItems(surfaces.list_names())
        self._surface_combo.setCurrentText(g.get("surface", surfaces.DEFAULT_SURFACE))
        ground_lay.addLayout(self._labeled_row("Surface", self._surface_combo))

        for sb in (self._radius, self._height):
            sb.valueChanged.connect(self._on_ground_size)
        for sb in (self._cx, self._cy):
            sb.valueChanged.connect(self._on_ground_center)
        self._ground_color.color_changed.connect(world.set_ground_color)
        self._surface_combo.currentTextChanged.connect(world.set_ground_surface)

        # ── SKY ─────────────────────────────────────────────────────────
        sky_body, sky_lay = self._group(outer, "SKY", world._sky_enabled,
                                        world.set_sky_enabled)
        self._sky_color = _ColorButton(world._sky_color)
        sky_lay.addLayout(self._labeled_row("Color", self._sky_color))
        self._sky_color.color_changed.connect(world.set_sky_color)

        # ── SUN ─────────────────────────────────────────────────────────
        sun_body, sun_lay = self._group(outer, "SUN", world._sun_enabled,
                                        world.set_sun_enabled)
        s = world._sun_state
        self._show_sun = QCheckBox("Show sun")
        self._show_sun.setChecked(world._show_sun)
        self._max_alt = LabeledSlider("Max altitude", 0.0, 90.0, s["max_alt"], 1.0,
                                      lambda v: f"{v:.0f}°")
        self._azimuth = LabeledSlider("Azimuth", -180.0, 180.0, s["azimuth"], 1.0,
                                      lambda v: f"{v:.0f}°")
        self._time    = LabeledSlider("Time of day", 0.0, 24.0, s["hour"], 0.25, _clock)
        self._shadows = QCheckBox("Shadows")
        self._shadows.setChecked(world._shadows_enabled)

        sun_lay.addWidget(self._show_sun)
        sun_lay.addWidget(self._max_alt)
        sun_lay.addWidget(self._azimuth)
        sun_lay.addWidget(self._time)
        sun_lay.addWidget(self._shadows)

        self._show_sun.toggled.connect(world.set_show_sun)
        self._max_alt.value_changed.connect(lambda v: world.set_sun(max_alt=v))
        self._azimuth.value_changed.connect(lambda v: world.set_sun(azimuth=v))
        self._time.value_changed.connect(lambda v: world.set_sun(hour=v))
        self._shadows.toggled.connect(world.set_shadows_enabled)

        # ── DEMO OBJECTS ─────────────────────────────────────────────────
        demo_header = QLabel("DEMO OBJECTS")
        demo_header.setObjectName("groupHeader")
        outer.addWidget(demo_header)

        demo_row = QHBoxLayout()
        demo_row.setContentsMargins(14, 0, 0, 0)
        demo_row.setSpacing(6)
        self._drop_btn = QPushButton("Drop objects")
        self._drop_btn.setObjectName("demoBtn")
        self._drop_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._clear_btn = QPushButton("Clear")
        self._clear_btn.setObjectName("demoBtn")
        self._clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        demo_row.addWidget(self._drop_btn, 2)
        demo_row.addWidget(self._clear_btn, 1)
        outer.addLayout(demo_row)

        self._drop_btn.clicked.connect(world.drop_demo_objects)
        self._clear_btn.clicked.connect(world.clear_demo_objects)

    # ── Change handlers ────────────────────────────────────────────────

    def _on_ground_size(self) -> None:
        self._world.set_ground_size(
            self._radius.value(), self._height.value()
        )

    def _on_ground_center(self) -> None:
        self._world.set_ground_center(self._cx.value(), self._cy.value())

    # ── Layout helpers ─────────────────────────────────────────────────

    def _group(self, outer: QVBoxLayout, title: str, enabled: bool, on_toggle):
        """Add a group: an enable checkbox titled `title` + an indented body
        whose controls are disabled when the group is off. Returns (body, body_layout)."""
        cb = QCheckBox(title)
        cb.setObjectName("groupToggle")
        cb.setChecked(enabled)
        outer.addWidget(cb)

        body = QWidget()
        lay = QVBoxLayout(body)
        lay.setContentsMargins(14, 2, 0, 6)
        lay.setSpacing(3)
        body.setEnabled(enabled)
        outer.addWidget(body)

        cb.toggled.connect(body.setEnabled)
        cb.toggled.connect(on_toggle)
        return body, lay

    def _axis_row(self, *pairs) -> QGridLayout:
        """A compact row of letter-labelled spinboxes side by side."""
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(6)
        grid.setVerticalSpacing(1)
        for col, (letter, spin) in enumerate(pairs):
            lbl = QLabel(letter)
            lbl.setObjectName("axisLabel")
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            grid.addWidget(lbl, 0, col)
            grid.addWidget(spin, 1, col)
            grid.setColumnStretch(col, 1)
        return grid

    def _labeled_row(self, label: str, widget: QWidget) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        lbl = QLabel(label)
        lbl.setObjectName("rowLabel")
        row.addWidget(lbl)
        row.addWidget(widget, 1)
        return row

    def _sub_label(self, text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setObjectName("subLabel")
        return lbl

    @staticmethod
    def _stylesheet(t: dict) -> str:
        return f"""
            QWidget {{ background: {t['collapsible_open_bg']}; }}
            QLabel {{ color: {t['label_dim']}; font-size: 12px; background: transparent; }}
            QLabel#subLabel {{ color: {t['label_dim']}; font-size: 11px; padding-top: 2px; }}
            QLabel#rowLabel {{ color: {t['label_dim']}; font-size: 12px; }}
            QLabel#axisLabel {{ color: {t['label_dim']}; font-size: 10px; font-weight: 600; }}
            QLabel#sliderLabel {{ color: {t['label_bright']}; font-size: 11px; }}
            QCheckBox {{ color: {t['label_dim']}; font-size: 12px; background: transparent; spacing: 6px; }}
            QCheckBox#groupToggle {{
                color: {t['label_bright']}; font-size: 11px; font-weight: 600;
                letter-spacing: 1px; padding-top: 4px;
            }}
            QLabel#groupHeader {{
                color: {t['label_bright']}; font-size: 11px; font-weight: 600;
                letter-spacing: 1px; padding-top: 4px;
            }}
            QPushButton#demoBtn {{
                background: {t['btn_bg']}; color: {t['btn_text']};
                border: 1px solid {t['input_border']}; border-radius: 3px;
                padding: 5px 8px; font-size: 12px;
            }}
            QPushButton#demoBtn:hover {{
                background: {t['btn_hover_bg']}; color: {t['btn_hover_text']};
                border: 1px solid {t['accent']};
            }}
            QPushButton#demoBtn:pressed {{ background: {t['btn_active_bg']}; }}
            QCheckBox::indicator {{ width: 16px; height: 16px; border-radius: 3px; }}
            QCheckBox::indicator:unchecked {{
                border: 2px solid {t['label_bright']}; background: {t['input_bg']};
            }}
            QCheckBox::indicator:unchecked:hover {{ border: 2px solid {t['accent']}; }}
            QCheckBox::indicator:checked {{
                border: 2px solid {t['accent']}; background: {t['accent']};
                image: url({_CHECK_ICON});
            }}
            {spinbox_stylesheet(t)}
            QSlider::groove:horizontal {{
                height: 4px; background: {t['slider_groove']}; border-radius: 2px;
            }}
            QSlider::sub-page:horizontal {{
                background: {t['slider_fill']}; border-radius: 2px;
            }}
            QSlider::handle:horizontal {{
                background: {t['slider_handle']}; width: 12px; margin: -5px 0;
                border-radius: 6px;
            }}
        """
