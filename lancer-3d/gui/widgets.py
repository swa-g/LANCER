from pathlib import Path

from PyQt6.QtWidgets import (
    QWidget, QPushButton, QHBoxLayout, QVBoxLayout, QLabel, QMenuBar, QCheckBox,
)
from PyQt6.QtCore import pyqtSignal, Qt

_CHECK_ICON = (Path(__file__).resolve().parent.parent / "assets" / "icons" / "check.svg").as_posix()
_SPIN_UP_ICON = (Path(__file__).resolve().parent.parent / "assets" / "icons" / "spin_up.svg").as_posix()
_SPIN_DOWN_ICON = (Path(__file__).resolve().parent.parent / "assets" / "icons" / "spin_down.svg").as_posix()


def spinbox_stylesheet(t: dict) -> str:
    """Shared QDoubleSpinBox/QSpinBox look for every config panel in the app
    (world_config.py, blueprint_config.py, ...) — a soft rounded border that
    lightens on hover and lights up with the accent color on focus, plus
    custom chevron up/down buttons (replacing the native OS arrows, which
    read as a jarring visual mismatch against this app's own dark theme)
    that highlight on hover and go solid-accent on press. One definition
    shared app-wide so every spinner looks and behaves identically —
    duplicating this per-file was how the app ended up with inconsistent
    spinner styling (and one file, world_config.py, hiding its arrows
    entirely) in the first place."""
    return f"""
        QDoubleSpinBox, QSpinBox {{
            background: {t['input_bg']}; color: {t['input_text']};
            border: 1px solid {t['input_border']}; border-radius: 5px;
            padding: 2px 3px; font-size: 12px; min-height: 20px;
        }}
        QDoubleSpinBox:hover, QSpinBox:hover {{ border: 1px solid {t['label_dim']}; }}
        QDoubleSpinBox:focus, QSpinBox:focus {{ border: 1px solid {t['accent']}; }}
        QDoubleSpinBox:disabled, QSpinBox:disabled {{
            color: {t['label_dim']}; border: 1px solid {t['border']};
        }}
        QDoubleSpinBox::up-button, QSpinBox::up-button {{
            subcontrol-origin: border; subcontrol-position: top right;
            width: 15px; height: 10px;
            border-left: 1px solid {t['input_border']};
            border-bottom: 1px solid {t['input_border']};
            border-top-right-radius: 5px;
            background: transparent;
        }}
        QDoubleSpinBox::down-button, QSpinBox::down-button {{
            subcontrol-origin: border; subcontrol-position: bottom right;
            width: 15px; height: 10px;
            border-left: 1px solid {t['input_border']};
            border-bottom-right-radius: 5px;
            background: transparent;
        }}
        QDoubleSpinBox::up-button:hover, QSpinBox::up-button:hover,
        QDoubleSpinBox::down-button:hover, QSpinBox::down-button:hover {{
            background: {t['collapsible_hover']};
        }}
        QDoubleSpinBox::up-button:pressed, QSpinBox::up-button:pressed,
        QDoubleSpinBox::down-button:pressed, QSpinBox::down-button:pressed {{
            background: {t['accent']};
        }}
        QDoubleSpinBox::up-button:disabled, QSpinBox::up-button:disabled,
        QDoubleSpinBox::down-button:disabled, QSpinBox::down-button:disabled {{
            background: transparent;
        }}
        QDoubleSpinBox::up-arrow, QSpinBox::up-arrow {{
            image: url({_SPIN_UP_ICON}); width: 8px; height: 6px;
        }}
        QDoubleSpinBox::down-arrow, QSpinBox::down-arrow {{
            image: url({_SPIN_DOWN_ICON}); width: 8px; height: 6px;
        }}
        QDoubleSpinBox::up-arrow:disabled, QSpinBox::up-arrow:disabled,
        QDoubleSpinBox::down-arrow:disabled, QSpinBox::down-arrow:disabled {{
            opacity: 0.35;
        }}
    """


class TabSelectorWidget(QWidget):
    """Custom tab bar: tab buttons on the left, reload icon pinned to the right."""

    tab_changed    = pyqtSignal(int)
    reload_clicked = pyqtSignal()

    def __init__(self, tabs: list[dict], theme: dict, height: int, parent=None):
        super().__init__(parent)
        self.setFixedHeight(height)

        t = theme
        self.setStyleSheet(f"background: {t['tab_bar_bg']}; border: none;")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        inactive_style = f"""
            QPushButton {{
                background: {t['tab_inactive_bg']};
                color: {t['tab_inactive_text']};
                border: none;
                border-bottom: 3px solid transparent;
                padding: 0px 22px;
                font-size: 14px;
                font-family: 'Helvetica Neue', Arial;
                font-weight: 500;
                height: {height}px;
            }}
            QPushButton:hover:!checked {{
                background: {t['tab_hover_bg']};
                color: {t['tab_hover_text']};
            }}
        """

        self._buttons: list[QPushButton] = []
        for i, tab in enumerate(tabs):
            raw   = tab.get("color", t.get("accent", "#3d7eff"))
            color = t.get(raw, raw)   # resolve token name → hex, or pass through
            btn = QPushButton(tab["label"])
            btn.setCheckable(True)
            btn.setStyleSheet(
                inactive_style +
                f"QPushButton:checked {{"
                f"  background: {t['tab_active_bg']};"
                f"  color: {color};"
                f"  border-bottom: 3px solid {color};"
                f"}}"
            )
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _checked, idx=i: self._on_tab(idx))
            layout.addWidget(btn)
            self._buttons.append(btn)

        layout.addStretch()

        reload_style = f"""
            QPushButton {{
                background: {t['reload_bg']};
                color: {t['reload_text']};
                border: none;
                border-left: 1px solid {t['border']};
                font-size: 18px;
                width: 44px;
                height: {height}px;
                padding: 0px;
            }}
            QPushButton:hover {{
                background: {t['reload_hover_bg']};
                color: {t['reload_hover_text']};
            }}
        """
        reload_btn = QPushButton("↺")
        reload_btn.setFixedWidth(44)
        reload_btn.setToolTip("Reload Application")
        reload_btn.setStyleSheet(reload_style)
        reload_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        reload_btn.clicked.connect(self.reload_clicked)
        layout.addWidget(reload_btn)

        self._buttons[0].setChecked(True)

    def _on_tab(self, idx: int) -> None:
        for i, btn in enumerate(self._buttons):
            btn.setChecked(i == idx)
        self.tab_changed.emit(idx)

    def set_active(self, idx: int) -> None:
        self._on_tab(idx)


class MenuBarWidget(QWidget):
    """Thin top bar hosting a native QMenuBar on the left."""

    def __init__(self, theme: dict, height: int, parent=None,
                on_open_vehicle_data_excel=None, on_sync_vehicle_data_excel=None):
        super().__init__(parent)
        self.setFixedHeight(height)

        t = theme
        self.setStyleSheet(f"background: {t['menu_bg']};")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        menu_bar = QMenuBar(self)
        # On macOS, Qt defaults to merging ANY QMenuBar into the native
        # system menu bar at the top of the screen — even one that's just a
        # child widget in an ordinary layout, not the window's real
        # menuBar(). Here that merge silently fails (this bar was never
        # registered as the window's official menu via setMenuBar()), so
        # the menu ends up rendered NOWHERE: not in this widget (native mode
        # assumes it'll show at the screen top) and not in the system bar
        # either (nothing to properly merge). setNativeMenuBar(False) forces
        # true in-window rendering on every platform, matching this class's
        # whole reason for existing ("we use custom widgets for full layout
        # control" — see the class docstring). Root-caused by screenshotting
        # the live app: the embedded bar's row was present but visibly
        # empty, and the real macOS menu bar showed only the bare "python"
        # process name with no File/View/Data/Help items at all.
        menu_bar.setNativeMenuBar(False)
        menu_bar.setStyleSheet(f"""
            QMenuBar {{
                background: transparent;
                color: {t['menu_text']};
                font-size: 13px;
                font-family: 'Helvetica Neue', Arial;
                padding: 0px 4px;
            }}
            QMenuBar::item {{
                background: transparent;
                padding: 4px 10px;
            }}
            QMenuBar::item:selected {{
                background: {t['tab_hover_bg']};
                color: {t['tab_active_text']};
            }}
            QMenu {{
                background: {t['menu_bg']};
                color: {t['menu_text']};
                border: 1px solid {t['border']};
                font-size: 13px;
            }}
            QMenu::item:selected {{
                background: {t['tab_active_bg']};
                color: {t['tab_active_text']};
            }}
        """)

        file_menu = menu_bar.addMenu("File")
        file_menu.addAction("Reload")
        file_menu.addSeparator()
        file_menu.addAction("Exit")

        view_menu = menu_bar.addMenu("View")
        view_menu.addAction("Full Screen")

        # Data > Vehicle Data > Open in Excel / Sync with Excel — bulk data
        # entry via tools/vehicle_data_sync.py (see gui/app.py's handlers).
        data_menu = menu_bar.addMenu("Data")
        vehicle_data_menu = data_menu.addMenu("Vehicle Data")
        open_action = vehicle_data_menu.addAction("Open in Excel")
        if on_open_vehicle_data_excel is not None:
            open_action.triggered.connect(on_open_vehicle_data_excel)
        sync_action = vehicle_data_menu.addAction("Sync with Excel")
        if on_sync_vehicle_data_excel is not None:
            sync_action.triggered.connect(on_sync_vehicle_data_excel)

        help_menu = menu_bar.addMenu("Help")
        help_menu.addAction("About")

        layout.addWidget(menu_bar)
        layout.addStretch()


class StatusBarWidget(QWidget):
    """Thin bottom bar for status messages."""

    def __init__(self, theme: dict, height: int, parent=None):
        super().__init__(parent)
        self.setFixedHeight(height)

        t = theme
        self.setStyleSheet(f"background: {t['status_bg']};")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 0, 10, 0)
        layout.setSpacing(0)

        self._label = QLabel("Ready")
        self._label.setStyleSheet(
            f"color: {t['status_text']}; font-size: 13px;"
            f"font-family: 'Helvetica Neue', Arial;"
            f"background: transparent;"
        )
        layout.addWidget(self._label)
        layout.addStretch()

    def set_message(self, text: str) -> None:
        self._label.setText(text)


# ── Shared panel widgets ───────────────────────────────────────────────────────


class SectionHeader(QWidget):
    """Full-width panel title bar: ALL-CAPS label on a dark strip."""

    def __init__(self, title: str, theme: dict, parent=None):
        super().__init__(parent)
        self.setFixedHeight(30)
        self.setStyleSheet(
            f"background: {theme['panel_header_bg']};"
            f"border-bottom: 1px solid {theme['border']};"
        )
        h = QHBoxLayout(self)
        h.setContentsMargins(12, 0, 12, 0)
        lbl = QLabel(title)
        lbl.setStyleSheet(
            f"color: {theme['panel_header_text']}; font-size: 12px;"
            f"letter-spacing: 1px; font-weight: 600; background: transparent;"
        )
        h.addWidget(lbl)
        h.addStretch()


class CollapsibleSection(QWidget):
    """
    Expandable panel section.  Pass ``content`` to embed a widget inside the
    body; omit it to get a placeholder "· · ·" label.

    Pass ``checkable=True`` to add a show/hide checkbox to the left of the
    header.  When the checkbox state changes, ``visibility_changed(bool)`` is
    emitted.

    For mutual-exclusion (accordion) behaviour, connect ``opened`` to the
    ``collapse()`` slots of sibling sections.
    """

    opened             = pyqtSignal()
    visibility_changed = pyqtSignal(bool)  # only fired when checkable=True

    def __init__(self, title: str, theme: dict,
                 content: "QWidget | None" = None,
                 checkable: bool = False,
                 checked: bool = True,
                 parent=None):
        super().__init__(parent)
        self.setStyleSheet("border: none;")

        t = theme
        vbox = QVBoxLayout(self)
        vbox.setContentsMargins(0, 0, 0, 0)
        vbox.setSpacing(0)

        self._title    = title
        self._subtitle = ""

        if checkable:
            # Header row = QWidget container (provides bg) + checkbox + button
            hdr_row = QWidget()
            hdr_row.setFixedHeight(36)
            hdr_row.setStyleSheet(
                f"background: {t['collapsible_bg']};"
                f"border-bottom: 1px solid {t['border']};"
            )
            hrl = QHBoxLayout(hdr_row)
            hrl.setContentsMargins(0, 0, 0, 0)
            hrl.setSpacing(0)

            self._vis_cb = QCheckBox()
            self._vis_cb.setChecked(checked)
            self._vis_cb.setFixedWidth(34)
            self._vis_cb.setStyleSheet(
                f"QCheckBox {{ background: transparent; padding-left: 6px; }}"
                f"QCheckBox::indicator {{"
                f"  width: 16px; height: 16px; border-radius: 3px; }}"
                # 2px + a bright border (was 1px t['border'], too close to the
                # dark background to see — see the matching fix in
                # world_config.py / blueprint_config.py's _stylesheet).
                f"QCheckBox::indicator:unchecked {{"
                f"  border: 2px solid {t['label_bright']}; background: {t['input_bg']}; }}"
                f"QCheckBox::indicator:unchecked:hover {{"
                f"  border: 2px solid {t['accent']}; }}"
                f"QCheckBox::indicator:checked {{"
                f"  border: 2px solid {t['accent']}; background: {t['accent']};"
                f"  image: url({_CHECK_ICON}); }}"
            )
            self._vis_cb.stateChanged.connect(self._on_vis_changed)
            hrl.addWidget(self._vis_cb)

            # Button is transparent — the container row provides the background
            btn_ss = (
                f"QPushButton {{ background: transparent; color: {t['collapsible_text']};"
                f"border: none; text-align: left; padding: 0 12px; font-size: 13px; }}"
                f"QPushButton:hover {{ color: {t['label_bright']}; }}"
                f"QPushButton:checked {{ color: {t['label_bright']};"
                f"border-bottom: 1px solid {t['accent']}; }}"
            )
            self._hdr = QPushButton(self._header_text(False))
            self._hdr.setCheckable(True)
            self._hdr.setStyleSheet(btn_ss)
            self._hdr.setCursor(Qt.CursorShape.PointingHandCursor)
            self._hdr.clicked.connect(self._toggle)
            hrl.addWidget(self._hdr, 1)
            vbox.addWidget(hdr_row)
        else:
            hdr_ss = (
                f"QPushButton {{ background: {t['collapsible_bg']};"
                f"color: {t['collapsible_text']};"
                f"border: none; border-bottom: 1px solid {t['border']};"
                f"text-align: left; padding: 0 12px; font-size: 13px; }}"
                f"QPushButton:hover {{ background: {t['collapsible_hover']};"
                f"color: {t['label_bright']}; }}"
                f"QPushButton:checked {{ background: {t['collapsible_open_bg']};"
                f"color: {t['label_bright']}; border-bottom: 1px solid {t['accent']}; }}"
            )
            self._hdr = QPushButton(self._header_text(False))
            self._hdr.setCheckable(True)
            self._hdr.setFixedHeight(36)
            self._hdr.setStyleSheet(hdr_ss)
            self._hdr.setCursor(Qt.CursorShape.PointingHandCursor)
            self._hdr.clicked.connect(self._toggle)
            vbox.addWidget(self._hdr)

        self._body = QWidget()
        self._body.setVisible(False)
        self._body.setStyleSheet(
            f"background: {t['collapsible_open_bg']};"
            f"border-bottom: 1px solid {t['border']};"
        )
        body_lay = QVBoxLayout(self._body)
        if content is not None:
            body_lay.setContentsMargins(0, 0, 0, 0)
            body_lay.setSpacing(0)
            body_lay.addWidget(content)
        else:
            body_lay.setContentsMargins(14, 10, 14, 10)
            placeholder = QLabel("· · ·")
            placeholder.setStyleSheet(
                f"color: {t['border']}; font-size: 13px; background: transparent;"
            )
            body_lay.addWidget(placeholder)
        vbox.addWidget(self._body)

    def _on_vis_changed(self, state: int) -> None:
        self.visibility_changed.emit(state == Qt.CheckState.Checked.value)

    def is_component_visible(self) -> bool:
        """State of the show/hide checkbox (True when not checkable)."""
        return self._vis_cb.isChecked() if hasattr(self, "_vis_cb") else True

    def set_component_visible(self, on: bool) -> None:
        """Set the show/hide checkbox without emitting visibility_changed."""
        if hasattr(self, "_vis_cb"):
            self._vis_cb.blockSignals(True)
            self._vis_cb.setChecked(bool(on))
            self._vis_cb.blockSignals(False)

    def _header_text(self, checked: bool) -> str:
        arrow = "▼" if checked else "▶"
        base  = f"{arrow}   {self._title}"
        return f"{base}   {self._subtitle}" if self._subtitle else base

    def set_subtitle(self, text: str) -> None:
        """Set a right-aligned info string displayed in the header (e.g. '450 kg')."""
        self._subtitle = text
        self._hdr.setText(self._header_text(self._hdr.isChecked()))

    def _toggle(self, checked: bool) -> None:
        self._hdr.setText(self._header_text(checked))
        self._body.setVisible(checked)
        if checked:
            self.opened.emit()

    def collapse(self) -> None:
        """Programmatically collapse without emitting opened."""
        self._hdr.setChecked(False)
        self._hdr.setText(self._header_text(False))
        self._body.setVisible(False)

    def expand(self) -> None:
        """Programmatically expand, emitting opened."""
        self._hdr.setChecked(True)
        self._hdr.setText(self._header_text(True))
        self._body.setVisible(True)
        self.opened.emit()

    def body(self) -> QWidget:
        """Return the body widget (useful when no content widget was passed)."""
        return self._body


def make_accordion(sections: "list[CollapsibleSection]") -> None:
    """Wire a list of CollapsibleSections for mutual exclusion: expanding one
    collapses all the others."""
    for i, sec in enumerate(sections):
        others = [s for j, s in enumerate(sections) if j != i]
        sec.opened.connect(lambda _o=others: [o.collapse() for o in _o])
