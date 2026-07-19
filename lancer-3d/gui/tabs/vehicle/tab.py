from PyQt6.QtWidgets import (
    QWidget, QFrame, QHBoxLayout, QVBoxLayout, QLabel, QPushButton, QTextEdit,
)
from PyQt6.QtCore import Qt, QTimer, pyqtSignal

from gui.widgets import SectionHeader, CollapsibleSection, make_accordion
from gui.viewport3d.panda_widget import Viewport3D
from gui.viewport3d.view_toolbar import ViewToolbar
from gui.viewport3d.world import World
from gui.viewport3d.vehicle_binding import VehicleBinding
from gui.tabs.vehicle.world_config import WorldConfigWidget
from gui.tabs.vehicle.blueprint_config import BlueprintConfigWidget
from gui.tabs.vehicle.pedal_controls import VehicleControlSliders


class VehicleTab(QWidget):
    """
    3-column layout:
      Configuration Panel (280 px, left)  — component/config editing
      View Panel (stretch, middle)        — viewport (top) + Control Panel (bottom, narrow row)
      Telemetry Panel (280 px, right)     — live readouts

    The Configuration Panel's WORLD section drives a `World` (ground/sky/sun/
    physics) attached to this tab's viewport. The Control Panel's Run/Pause/
    Step buttons and the Telemetry Panel's tick/physics/feedback readouts are
    the first real content built against `World.simulation`/`World.binding`
    (PLAN.md Phase 0).
    """

    def __init__(self, theme: dict, parent=None):
        super().__init__(parent)
        t = theme
        self.setStyleSheet(f"background: {t['window_bg']}; border: none;")

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self._view      = _ViewPanel(t)
        self._world     = World(self._view.viewport)
        self._vehicle   = VehicleBinding(self._view.viewport, self._world.simulation, self._world.ground_top)
        self._view.bind_world(self._world, self._vehicle)
        self._config    = _ConfigPanel(t, self._world, self._vehicle, fixed_width=360)
        self._telemetry = _TelemetryPanel(self._world, t, fixed_width=360)

        root.addWidget(self._config)
        root.addWidget(_VSep(t))
        root.addWidget(self._view, 1)
        root.addWidget(_VSep(t))
        root.addWidget(self._telemetry)


class _ConfigPanel(QWidget):
    """Configuration Panel: title header + collapsible sections (accordion).
    WORLD holds the ground/sky/sun/demo-object controls; the rest are blank
    for now."""

    # EXTERNALS/INTERNALS used to be nested INSIDE the BLUEPRINT section's
    # own widget (via _MiniSection); per user feedback (2026-07-16) they're
    # now top-level accordion sections, siblings of BLUEPRINT rather than
    # nested inside it — BlueprintConfigWidget exposes three separate content
    # widgets (blueprint_widget/externals_widget/internals_widget) from one
    # shared controller (state/rebuild logic stays unified; only where the
    # content widgets land in the accordion changed). PAYLOAD is unrelated to
    # this and still unbuilt.
    _SECTIONS = ("PAYLOAD",)

    def __init__(self, theme: dict, world, vehicle_binding, fixed_width: int | None = None, parent=None):
        super().__init__(parent)
        self.setStyleSheet(f"background: {theme['window_bg']}; border: none;")
        if fixed_width is not None:
            self.setFixedWidth(fixed_width)

        vbox = QVBoxLayout(self)
        vbox.setContentsMargins(0, 0, 0, 0)
        vbox.setSpacing(0)

        vbox.addWidget(SectionHeader("CONFIGURATION PANEL", theme))

        world_section = CollapsibleSection(
            "WORLD", theme, content=WorldConfigWidget(theme, world)
        )
        bpc = BlueprintConfigWidget(theme, vehicle_binding)
        blueprint_section = CollapsibleSection("BLUEPRINT", theme, content=bpc.blueprint_widget)
        externals_section = CollapsibleSection("EXTERNALS", theme, content=bpc.externals_widget)
        internals_section = CollapsibleSection("INTERNALS", theme, content=bpc.internals_widget)
        sections = [world_section, blueprint_section, externals_section, internals_section] + [
            CollapsibleSection(name, theme) for name in self._SECTIONS
        ]
        make_accordion(sections)
        for sec in sections:
            vbox.addWidget(sec)
        vbox.addStretch(1)


class _ViewPanel(QWidget):
    """Middle column: 3D viewport (top, stretch) + Control Panel (bottom, fixed-height row)."""

    _CONTROL_PANEL_H = 170   # SimControlRow includes REAL CONTROLS' D/N/R row + 3-row slider stack

    def __init__(self, theme: dict, parent=None):
        super().__init__(parent)
        t = theme
        self.setStyleSheet(f"background: {t['window_bg']}; border: none;")

        vbox = QVBoxLayout(self)
        vbox.setContentsMargins(0, 0, 0, 0)
        vbox.setSpacing(0)

        viewport_col = QWidget()
        viewport_col.setStyleSheet(f"background: {t['content_bg']}; border: none;")
        vc_vbox = QVBoxLayout(viewport_col)
        vc_vbox.setContentsMargins(0, 0, 0, 0)
        vc_vbox.setSpacing(0)

        self._view_toolbar = ViewToolbar(t)
        self._view_toolbar.view_changed.connect(self._on_view_changed)

        self._viewport = Viewport3D()

        vc_vbox.addWidget(self._view_toolbar)
        vc_vbox.addWidget(self._viewport, 1)

        self._control = QWidget()
        self._control.setFixedHeight(self._CONTROL_PANEL_H)
        self._control.setStyleSheet(f"background: {t['window_bg']}; border: none;")
        control_vbox = QVBoxLayout(self._control)
        control_vbox.setContentsMargins(0, 0, 0, 0)
        control_vbox.setSpacing(0)
        control_vbox.addWidget(SectionHeader("CONTROL PANEL", t))
        self.sim_controls = SimControlRow(t)
        control_vbox.addWidget(self.sim_controls)
        control_vbox.addStretch(1)

        vbox.addWidget(viewport_col, 1)
        vbox.addWidget(_HSep(t))
        vbox.addWidget(self._control)

    @property
    def viewport(self) -> Viewport3D:
        return self._viewport

    def bind_world(self, world, vehicle_binding) -> None:
        self.sim_controls.bind(world, vehicle_binding)

    def _on_view_changed(self, key: str) -> None:
        self._viewport.set_view(key)


class SimControlRow(QWidget):
    """Run/Pause + Step + sim-time/real-time-factor readout — the first real
    Control Panel content (PLAN.md Phase 0)."""

    run_toggled     = pyqtSignal(bool)   # True = running
    step_clicked    = pyqtSignal()
    drive_toggled   = pyqtSignal(bool)   # True = driving (WASD -> vehicle, not camera)
    respawn_clicked = pyqtSignal()

    def __init__(self, theme: dict, parent=None):
        super().__init__(parent)
        t = theme
        row = QHBoxLayout(self)
        row.setContentsMargins(12, 6, 12, 6)
        row.setSpacing(10)

        btn_style = f"""
            QPushButton {{
                background: {t['btn_bg']}; color: {t['btn_text']};
                border: 1px solid {t['input_border']}; border-radius: 3px;
                padding: 4px 12px; font-size: 12px;
            }}
            QPushButton:hover {{ background: {t['btn_hover_bg']}; color: {t['btn_hover_text']}; }}
            QPushButton:checked {{ background: {t['accent']}; color: {t['btn_hover_text']}; }}
        """

        self._run_btn = QPushButton("Pause")
        self._run_btn.setCheckable(True)
        self._run_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._run_btn.setStyleSheet(btn_style)
        self._step_btn = QPushButton("Step")
        self._step_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._step_btn.setStyleSheet(btn_style)
        self._drive_btn = QPushButton("Drive")
        self._drive_btn.setCheckable(True)
        self._drive_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._drive_btn.setStyleSheet(btn_style)
        self._drive_btn.setToolTip("WASD steers/throttles the vehicle instead of the camera")
        self._respawn_btn = QPushButton("Respawn")
        self._respawn_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._respawn_btn.setStyleSheet(btn_style)
        self._respawn_btn.setToolTip("Remove the current vehicle and drop a fresh one at the default pose")

        self._time_label  = QLabel("t = 0.00 s")
        self._rtf_label   = QLabel("RTF 1.00x")
        self._speed_label = QLabel("v = 0.0 m/s")
        self._slip_label  = QLabel("")
        for lbl in (self._time_label, self._rtf_label, self._speed_label, self._slip_label):
            lbl.setStyleSheet(f"color: {t['label_dim']}; font-size: 12px;")

        row.addWidget(self._run_btn)
        row.addWidget(self._step_btn)
        row.addWidget(self._drive_btn)
        row.addWidget(self._respawn_btn)
        row.addSpacing(12)
        row.addWidget(self._time_label)
        row.addWidget(self._rtf_label)
        row.addWidget(self._speed_label)
        row.addWidget(self._slip_label)
        row.addStretch(1)

        # "REAL CONTROLS" — Accelerator/Brake/Steering sliders, an
        # alternative to Drive mode's WASD (see pedal_controls.py for each
        # slider's distinct release behavior), stacked vertically on the
        # right side of this row. Not gated behind the Drive toggle: these
        # apply every frame independent of it, and idle at 0 so they never
        # interfere with WASD when unused.
        self._pedals = VehicleControlSliders(t)
        self._pedals.setFixedWidth(260)
        row.addWidget(self._pedals)

        self._run_btn.toggled.connect(self._on_run_toggled)
        self._step_btn.clicked.connect(self.step_clicked.emit)
        self._drive_btn.toggled.connect(self.drive_toggled.emit)
        self._respawn_btn.clicked.connect(self.respawn_clicked.emit)

    def _on_run_toggled(self, paused: bool) -> None:
        self._run_btn.setText("Run" if paused else "Pause")
        self.run_toggled.emit(not paused)

    def bind(self, world, vehicle_binding=None) -> None:
        self.run_toggled.connect(world.binding.set_running)
        self.step_clicked.connect(world.binding.step_once)
        if vehicle_binding is not None:
            self.drive_toggled.connect(vehicle_binding.set_driving)
            self.respawn_clicked.connect(vehicle_binding.respawn)
            self._pedals.bind(world, vehicle_binding)

        self._timer = QTimer(self)
        self._timer.timeout.connect(lambda: self._refresh(world, vehicle_binding))
        self._timer.start(200)

    def _refresh(self, world, vehicle_binding) -> None:
        secs = world.simulation.tick / 60.0
        self._time_label.setText(f"t = {secs:6.2f} s")
        self._rtf_label.setText(f"RTF {world.binding.real_time_factor:4.2f}x")
        if vehicle_binding is not None:
            st = vehicle_binding.actor.state()
            self._speed_label.setText(f"v = {st['speed']:4.1f} m/s")
            slip_state = st.get("slip_state", "none")
            self._slip_label.setText("" if slip_state == "none" else f"[{slip_state}]")


class _TelemetryPanel(QWidget):
    """Tick counter, physics step time, body count, and a scrolling tail of
    the most recent feedback-bus events — the first real Telemetry Panel
    content (PLAN.md Phase 0)."""

    def __init__(self, world, theme: dict, fixed_width: int | None = None, parent=None):
        super().__init__(parent)
        t = theme
        self.setStyleSheet(f"background: {t['window_bg']}; border: none;")
        if fixed_width is not None:
            self.setFixedWidth(fixed_width)

        vbox = QVBoxLayout(self)
        vbox.setContentsMargins(0, 0, 0, 0)
        vbox.setSpacing(0)
        vbox.addWidget(SectionHeader("TELEMETRY PANEL", t))

        body = QWidget()
        body.setStyleSheet(f"background: {t['collapsible_open_bg']};")
        blay = QVBoxLayout(body)
        blay.setContentsMargins(12, 10, 12, 10)
        blay.setSpacing(4)

        label_style = f"color: {t['label_dim']}; font-size: 12px;"
        self._tick_label = QLabel(); self._tick_label.setStyleSheet(label_style)
        self._phys_label = QLabel(); self._phys_label.setStyleSheet(label_style)
        self._body_label = QLabel(); self._body_label.setStyleSheet(label_style)
        for lbl in (self._tick_label, self._phys_label, self._body_label):
            blay.addWidget(lbl)

        events_header = QLabel("FEEDBACK EVENTS")
        events_header.setStyleSheet(
            f"color: {t['label_bright']}; font-size: 11px; font-weight: 600; "
            f"letter-spacing: 1px; padding-top: 8px;"
        )
        blay.addWidget(events_header)

        self._events = QTextEdit()
        self._events.setReadOnly(True)
        self._events.setStyleSheet(
            f"background: {t['input_bg']}; color: {t['label_dim']}; "
            f"border: 1px solid {t['input_border']}; border-radius: 3px; font-size: 11px;"
        )
        blay.addWidget(self._events, 1)

        vbox.addWidget(body, 1)

        self._world = world
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._refresh)
        self._timer.start(250)

    def _refresh(self) -> None:
        sim = self._world.simulation
        self._tick_label.setText(f"Tick        {sim.tick}")
        self._phys_label.setText(f"Physics     {self._world.binding.last_physics_ms:5.2f} ms")
        self._body_label.setText(f"Bodies      {sim.body_count()}")
        lines = [f"[{e.tick:>6}] {e.actor_id}: {e.channel} = {e.value:.2f}"
                 for e in sim.feedback.tail(50)]
        text = "\n".join(lines)
        if text != self._events.toPlainText():
            self._events.setPlainText(text)
            sb = self._events.verticalScrollBar()
            sb.setValue(sb.maximum())


class _VSep(QFrame):
    def __init__(self, theme: dict, parent=None):
        super().__init__(parent)
        self.setFixedWidth(1)
        self.setStyleSheet(f"background: {theme['border']}; border: none;")


class _HSep(QFrame):
    def __init__(self, theme: dict, parent=None):
        super().__init__(parent)
        self.setFixedHeight(1)
        self.setStyleSheet(f"background: {theme['border']}; border: none;")
