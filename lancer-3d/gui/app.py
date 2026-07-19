import sys

from PyQt6.QtWidgets import QMainWindow, QWidget, QVBoxLayout, QStackedWidget, QLabel, QFrame, QMessageBox
from PyQt6.QtCore import Qt, QUrl
from PyQt6.QtGui import QDesktopServices

from gui.widgets import MenuBarWidget, TabSelectorWidget, StatusBarWidget
from gui.tabs.vehicle.tab import VehicleTab
from gui.tabs.environment.tab import EnvironmentTab
from tools import vehicle_data_sync


def _hsep(theme: dict) -> QFrame:
    """1 px full-width horizontal separator line."""
    f = QFrame()
    f.setFixedHeight(1)
    f.setStyleSheet(f"background: {theme['border']}; border: none;")
    return f


class MainWindow(QMainWindow):

    def __init__(self, cfg: dict):
        super().__init__()
        app_cfg    = cfg["window"]
        layout_cfg = cfg["layout"]
        theme      = cfg["theme"]
        tabs       = cfg["tabs"]

        self.setWindowTitle(app_cfg["title"])
        self.setMinimumSize(900, 600)
        self.setStyleSheet(f"background: {theme['window_bg']}; border: none;")

        # Hide native menu / status bars — we use custom widgets for full layout control
        self.menuBar().setVisible(False)
        self.statusBar().setVisible(False)

        # ── Root widget (fills entire window) ──────────────────────────────────
        root = QWidget()
        root.setStyleSheet("border: none;")
        self.setCentralWidget(root)

        vbox = QVBoxLayout(root)
        vbox.setContentsMargins(0, 0, 0, 0)
        vbox.setSpacing(0)

        # ── Row 1 · Menu Bar (30 px) ───────────────────────────────────────────
        self._menu_bar = MenuBarWidget(
            theme, layout_cfg["menu_bar_height"],
            on_open_vehicle_data_excel=self._open_vehicle_data_excel,
            on_sync_vehicle_data_excel=self._sync_vehicle_data_excel,
        )
        vbox.addWidget(self._menu_bar)
        vbox.addWidget(_hsep(theme))          # full-width 1 px separator

        # ── Row 2 · Tab Selector (40 px) ──────────────────────────────────────
        self._tab_bar = TabSelectorWidget(tabs, theme, layout_cfg["tab_selector_height"])
        self._tab_bar.tab_changed.connect(self._on_tab_changed)
        self._tab_bar.reload_clicked.connect(self._reload)
        vbox.addWidget(self._tab_bar)

        # ── Row 4 · Status Bar — created first so it can be connected below ──────
        self._status_bar = StatusBarWidget(theme, layout_cfg["status_bar_height"])

        # ── Row 3 · Tab Content (expands to fill remaining space) ────────────
        self._stack = QStackedWidget()
        self._stack.setStyleSheet(f"background: {theme['content_bg']}; border: none;")
        for tab in tabs:
            if tab["id"] == "vehicle":
                page = VehicleTab(theme)
            elif tab["id"] == "environment":
                page = EnvironmentTab(theme)
            else:
                page = self._make_placeholder(tab["label"], theme)
            page.setProperty("tab_label", tab["label"])
            self._stack.addWidget(page)
        vbox.addWidget(self._stack, 1)

        vbox.addWidget(_hsep(theme))          # full-width 1 px separator
        vbox.addWidget(self._status_bar)

    # ── Slots ──────────────────────────────────────────────────────────────────

    def _on_tab_changed(self, idx: int) -> None:
        self._stack.setCurrentIndex(idx)
        tab_label = self._stack.currentWidget().property("tab_label") or ""
        self._status_bar.set_message(tab_label)

    def _reload(self) -> None:
        """Restart the process in place."""
        import os
        os.execv(sys.executable, [sys.executable] + sys.argv)

    def _open_vehicle_data_excel(self) -> None:
        """Data > Vehicle Data > Open in Excel: just opens vehicle_data.xlsx
        in the OS's default spreadsheet app — no re-export, so it never
        clobbers edits already sitting open in Excel (in-app Save/Save As
        already keeps the file current via `upsert_vehicle`, and Sync with
        Excel pulls in whatever you've edited there — this action is purely
        "show me the file"). The workbook is created via one export ONLY if
        it doesn't exist yet (nothing to open otherwise). If a Microsoft
        Excel lock file (`~$<name>.xlsx`) is present alongside it, warns
        that the workbook may already be open elsewhere before opening
        anyway — Excel's own convention for this, though apps like Numbers
        don't create that marker, so the check isn't foolproof."""
        path = vehicle_data_sync.DEFAULT_PATH
        lock_path = path.with_name(f"~${path.name}")
        if lock_path.exists():
            QMessageBox.warning(
                self, "Open in Excel",
                f"{path.name} appears to already be open (found a lock file: {lock_path.name}).\n\n"
                "Opening it again anyway — if you have unsaved edits in the already-open "
                "window, switch to that instead of editing a second copy.")
        if not path.exists():
            try:
                vehicle_data_sync.export_workbook(path)
            except Exception as e:
                QMessageBox.critical(self, "Open in Excel", f"Could not create {path.name}:\n{e}")
                return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def _sync_vehicle_data_excel(self) -> None:
        """Data > Vehicle Data > Sync with Excel: reads vehicle_data.xlsx
        (whatever's currently saved there — edit it in Excel and save first)
        and writes each row back into data/vehicles/<name>.json, shadowing
        any built-in preset of the same name (see vehicle_data_sync.py's
        docstring for the full precedence rules). Does not touch the
        currently-loaded live vehicle in the Vehicle tab — reselect its
        preset and click Spawn there to see updated values."""
        path = vehicle_data_sync.DEFAULT_PATH
        if not path.exists():
            QMessageBox.warning(
                self, "Sync with Excel",
                f"{path} does not exist yet.\nUse Data > Vehicle Data > Open in Excel first.")
            return
        try:
            result = vehicle_data_sync.import_workbook(path)
        except Exception as e:
            QMessageBox.critical(self, "Sync with Excel", f"Import failed:\n{e}")
            return
        msg = f"Imported {len(result['written'])} vehicles from:\n{path}"
        if result["skipped"]:
            lines = "\n".join(f"  {n}: {reason}" for n, reason in result["skipped"])
            msg += f"\n\nSkipped rows:\n{lines}"
        msg += "\n\nReselect a preset and click Spawn in the BLUEPRINT panel to see updated values."
        QMessageBox.information(self, "Sync with Excel", msg)

    # ── Helpers ────────────────────────────────────────────────────────────────

    @staticmethod
    def _make_placeholder(label: str, theme: dict) -> QWidget:
        page = QWidget()
        page.setProperty("tab_label", label)
        page.setStyleSheet(f"background: {theme['content_bg']};")

        text = QLabel(label)
        text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        text.setStyleSheet(
            f"color: {theme['border']};"
            f"font-size: 22px;"
            f"font-family: 'Helvetica Neue', Arial;"
            f"font-weight: 300;"
            f"letter-spacing: 2px;"
            f"background: transparent;"
        )

        lay = QVBoxLayout(page)
        lay.addStretch()
        lay.addWidget(text)
        lay.addStretch()

        return page
