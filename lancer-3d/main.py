import json
import sys
from pathlib import Path

from PyQt6.QtWidgets import QApplication
from PyQt6.QtGui import QIcon, QPalette, QColor

from gui.app import MainWindow

CONFIG_PATH = Path(__file__).parent / "config" / "application.json"
ICON_PATH   = Path(__file__).parent / "gui" / "logo.png"


def load_config(path: Path) -> dict:
    with path.open() as f:
        return json.load(f)


def _set_dock_icon(icon_path: Path) -> None:
    """Set the macOS dock icon via AppKit (requires pyobjc-framework-Cocoa)."""
    try:
        from AppKit import NSApplication, NSImage
        image = NSImage.alloc().initWithContentsOfFile_(str(icon_path.resolve()))
        if image:
            NSApplication.sharedApplication().setApplicationIconImage_(image)
    except Exception:
        pass


def main():
    cfg = load_config(CONFIG_PATH)

    app = QApplication(sys.argv)
    app.setApplicationName(cfg["window"]["title"])
    app.setStyle("Fusion")   # Windows' native style ignores QSS border-radius on
                             # complex controls (sliders, spin buttons) — Fusion honours it.

    # QPalette.Highlight drives the platform's keyboard-focus ring on input
    # widgets (spinboxes, line edits) — this is a SEPARATE mechanism from any
    # QSS `:focus` border color, and macOS's default Highlight is system
    # blue regardless of app style, so a focused spinbox showed a stray blue
    # ring around our purple-accented QSS border. Overriding it here makes
    # every "selected/focused" affordance app-wide consistently use the
    # theme's accent color instead of the OS default.
    accent = QColor(cfg["theme"]["accent"])
    palette = app.palette()
    palette.setColor(QPalette.ColorRole.Highlight, accent)
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor(cfg["theme"]["label_bright"]))
    app.setPalette(palette)

    if ICON_PATH.exists():
        app.setWindowIcon(QIcon(str(ICON_PATH)))

    if sys.platform == "darwin":
        _set_dock_icon(ICON_PATH)

    window = MainWindow(cfg)
    window.showMaximized()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
