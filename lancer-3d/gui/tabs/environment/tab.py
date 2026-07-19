from PyQt6.QtWidgets import QWidget, QFrame, QHBoxLayout, QVBoxLayout

from gui.widgets import SectionHeader
from gui.viewport3d.panda_widget import Viewport3D
from gui.viewport3d.view_toolbar import ViewToolbar
from gui.viewport3d.world import World


class EnvironmentTab(QWidget):
    """Same 3-column shape as the Vehicle tab — its own independent viewport
    (placeholder content: a sphere), all side/control panels left blank.

      Configuration Panel (280 px, left)   — blank
      View Panel (stretch, middle)         — viewport (top) + Control Panel (bottom)
      Telemetry Panel (280 px, right)      — blank
    """

    def __init__(self, theme: dict, parent=None):
        super().__init__(parent)
        t = theme
        self.setStyleSheet(f"background: {t['window_bg']}; border: none;")

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self._config    = _BlankPanel("CONFIGURATION PANEL", t, fixed_width=360)
        self._view      = _ViewPanel(t)
        self._telemetry = _BlankPanel("TELEMETRY PANEL", t, fixed_width=360)

        # Attach World (ground/sky/sun/lighting) to this tab's viewport.
        # Shares the same Panda3D engine and viewport infrastructure as Vehicle tab,
        # but has its own isolated scene (each tab's World instance is independent).
        self._world = World(self._view.viewport)

        root.addWidget(self._config)
        root.addWidget(_VSep(t))
        root.addWidget(self._view, 1)
        root.addWidget(_VSep(t))
        root.addWidget(self._telemetry)


class _BlankPanel(QWidget):
    """Titled column with a blank body."""

    def __init__(self, title: str, theme: dict, fixed_width: int | None = None, parent=None):
        super().__init__(parent)
        self.setStyleSheet(f"background: {theme['window_bg']}; border: none;")
        if fixed_width is not None:
            self.setFixedWidth(fixed_width)

        vbox = QVBoxLayout(self)
        vbox.setContentsMargins(0, 0, 0, 0)
        vbox.setSpacing(0)
        vbox.addWidget(SectionHeader(title, theme))
        vbox.addStretch(1)


class _ViewPanel(QWidget):
    """Middle column: 3D viewport (top, stretch) + Control Panel (bottom, fixed row)."""

    _CONTROL_PANEL_H = 140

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

        control = QWidget()
        control.setFixedHeight(self._CONTROL_PANEL_H)
        control.setStyleSheet(f"background: {t['window_bg']}; border: none;")
        control_vbox = QVBoxLayout(control)
        control_vbox.setContentsMargins(0, 0, 0, 0)
        control_vbox.setSpacing(0)
        control_vbox.addWidget(SectionHeader("CONTROL PANEL", t))
        control_vbox.addStretch(1)

        vbox.addWidget(viewport_col, 1)
        vbox.addWidget(_HSep(t))
        vbox.addWidget(control)

    @property
    def viewport(self) -> Viewport3D:
        return self._viewport

    def _on_view_changed(self, key: str) -> None:
        self._viewport.set_view(key)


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
