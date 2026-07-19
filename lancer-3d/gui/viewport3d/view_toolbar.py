"""Thin toolbar row above the 3D viewport: camera view-mode buttons."""

from PyQt6.QtWidgets import QWidget, QHBoxLayout, QPushButton, QLabel
from PyQt6.QtCore import pyqtSignal, Qt

_VIEWS = [
    ("persp", "Persp"),
    ("top",   "Top"),
    ("front", "Front"),
    ("back",  "Back"),
    ("left",  "Left"),
    ("right", "Right"),
]


class ViewToolbar(QWidget):
    """Row of Persp/Top/Front/Back/Left/Right buttons; clicking one jumps
    straight to that camera view (also usable as a left-to-right cycle)."""

    view_changed = pyqtSignal(str)

    def __init__(self, theme: dict, parent=None):
        super().__init__(parent)
        t = theme
        self.setFixedHeight(28)
        self.setStyleSheet(
            f"background: {t['panel_header_bg']}; border-bottom: 1px solid {t['border']};"
        )

        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 0, 8, 0)
        layout.setSpacing(4)

        btn_style = f"""
            QPushButton {{
                background: transparent;
                color: {t['collapsible_text']};
                border: none;
                padding: 2px 10px;
                font-size: 11px;
                font-weight: 600;
                letter-spacing: 0.5px;
            }}
            QPushButton:hover {{ color: {t['label_bright']}; }}
            QPushButton:checked {{
                color: {t['accent']};
                border-bottom: 2px solid {t['accent']};
            }}
        """

        self._buttons: dict[str, QPushButton] = {}
        for key, label in _VIEWS:
            btn = QPushButton(label)
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setStyleSheet(btn_style)
            btn.clicked.connect(lambda _checked, k=key: self._on_click(k))
            layout.addWidget(btn)
            self._buttons[key] = btn

        self._buttons["persp"].setChecked(True)

        layout.addStretch()

        hint = QLabel("2-finger drag dolly · Shift+1-finger/LMB orbit · Shift+2-finger/RMB look · pinch/wheel zoom · WASD dolly")
        hint.setStyleSheet(f"color: {t['border']}; font-size: 10px; background: transparent;")
        layout.addWidget(hint)

    def _on_click(self, key: str) -> None:
        self.set_active(key)
        self.view_changed.emit(key)

    def set_active(self, key: str) -> None:
        for k, btn in self._buttons.items():
            btn.setChecked(k == key)
