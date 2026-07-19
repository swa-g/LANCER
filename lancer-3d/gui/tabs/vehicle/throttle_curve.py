"""Accelerator throttle-sensitivity curve editor — ported from LANCER-2D's
`_ThrottleCurveWidget` (gui/tabs/vehicle_design/internals.py), re-themed to
this app's own QSS/color convention. Maps raw pedal input (0..1) to the
fraction actually fed into WheeledActor's speed-target controller (see
sim/vehicles/motor.py::map_throttle) — a piecewise-linear curve with the
0%/100% endpoints fixed (0->0, 1->1) and 4 draggable interior control
points at 10/20/40/80% pedal.
"""

from __future__ import annotations

import math

from PyQt6.QtWidgets import QWidget, QVBoxLayout, QLabel, QSizePolicy
from PyQt6.QtCore import Qt, QPointF, pyqtSignal
from PyQt6.QtGui import QPainter, QPen, QBrush, QColor, QFont

# Fixed pedal x-positions for the curve's 6 points (0%/100% endpoints +
# 4 draggable interior points) — matches LANCER-2D's own _CURVE_XS exactly.
CURVE_XS = [0.0, 0.10, 0.20, 0.40, 0.80, 1.0]
DEFAULT_CURVE = [[x, x] for x in CURVE_XS]   # linear passthrough


class ThrottleCurveWidget(QWidget):
    """Interactive 2-D editor for the throttle-sensitivity curve — X axis
    pedal input (0-100%), Y axis mapped output fraction (0-100%). Emits
    curve_changed([[pedal, output], ...]) when a drag ends."""

    curve_changed = pyqtSignal(list)

    _MARGIN_L = 34
    _MARGIN_B = 20
    _MARGIN_T = 8
    _MARGIN_R = 8
    _PT_R = 5

    def __init__(self, theme: dict, parent=None) -> None:
        super().__init__(parent)
        self._t = theme
        self._points: list = [list(p) for p in DEFAULT_CURVE]
        self._drag_idx = -1
        self.setMinimumHeight(120)
        self.setMaximumHeight(150)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.CrossCursor)

    def get_points(self) -> list:
        return [list(p) for p in self._points]

    def set_points(self, pts: list) -> None:
        if pts and len(pts) == len(CURVE_XS):
            self._points = [[CURVE_XS[i], float(p[1])] for i, p in enumerate(pts)]
        else:
            self._points = [list(p) for p in DEFAULT_CURVE]
        self._points[0][1] = 0.0
        self._points[-1][1] = 1.0
        self.update()

    def _is_draggable(self, idx: int) -> bool:
        return 0 < idx < len(self._points) - 1

    def _plot_rect(self):
        w, h = self.width(), self.height()
        return (self._MARGIN_L, self._MARGIN_T,
                w - self._MARGIN_L - self._MARGIN_R,
                h - self._MARGIN_T - self._MARGIN_B)

    def _pt_to_px(self, pedal: float, out: float) -> QPointF:
        x0, y0, pw, ph = self._plot_rect()
        return QPointF(x0 + pw * pedal, y0 + ph * (1.0 - out))

    def _px_to_out(self, py: float) -> float:
        _, y0, _, ph = self._plot_rect()
        return max(0.0, min(1.0, 1.0 - (py - y0) / ph))

    def _nearest_idx(self, mx: float, my: float) -> int:
        best_d, best_i = 1e9, -1
        for i, (pedal, out) in enumerate(self._points):
            p = self._pt_to_px(pedal, out)
            d = math.hypot(mx - p.x(), my - p.y())
            if d < best_d:
                best_d, best_i = d, i
        return best_i if best_d < 22 else -1

    def paintEvent(self, _event) -> None:
        t = self._t
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        x0, y0, pw, ph = self._plot_rect()

        p.fillRect(self.rect(), QColor(t["input_bg"]))

        grid_pen = QPen(QColor(t["border"])); grid_pen.setWidth(1)
        label_col = QColor(t["label_dim"])
        font = QFont(); font.setPixelSize(9); p.setFont(font)

        for pct in range(0, 101, 25):
            out = pct / 100.0
            py = y0 + ph * (1.0 - out)
            p.setPen(grid_pen)
            p.drawLine(x0, int(py), x0 + pw, int(py))
            p.setPen(label_col)
            p.drawText(0, int(py) - 6, self._MARGIN_L - 4, 14,
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                       f"{pct}%")

        for pedal, _out in self._points:
            px = x0 + pw * pedal
            p.setPen(grid_pen)
            p.drawLine(int(px), y0, int(px), y0 + ph)
            p.setPen(label_col)
            p.drawText(int(px) - 14, y0 + ph + 2, 28, self._MARGIN_B - 2,
                       Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop,
                       f"{int(round(pedal * 100))}")

        if len(self._points) >= 2:
            curve_pen = QPen(QColor(t["accent"])); curve_pen.setWidth(2)
            p.setPen(curve_pen)
            pts_px = [self._pt_to_px(pedal, out) for pedal, out in self._points]
            for i in range(len(pts_px) - 1):
                p.drawLine(pts_px[i], pts_px[i + 1])

        for i, (pedal, out) in enumerate(self._points):
            px = self._pt_to_px(pedal, out)
            if i == self._drag_idx:
                p.setBrush(QBrush(QColor(t["accent"])))
                p.setPen(QPen(QColor(t["label_bright"]), 2))
                p.drawEllipse(px, self._PT_R + 2, self._PT_R + 2)
            else:
                p.setBrush(QBrush(QColor(t["slider_handle"])))
                p.setPen(QPen(QColor(t["label_bright"]), 1))
                p.drawEllipse(px, self._PT_R, self._PT_R)

        p.end()

    def mousePressEvent(self, e) -> None:
        idx = self._nearest_idx(e.position().x(), e.position().y())
        self._drag_idx = idx if self._is_draggable(idx) else -1
        self.update()

    def mouseMoveEvent(self, e) -> None:
        if self._drag_idx < 0:
            return
        self._points[self._drag_idx][1] = self._px_to_out(e.position().y())
        self.update()

    def mouseReleaseEvent(self, _event) -> None:
        if self._drag_idx >= 0:
            self.curve_changed.emit(self.get_points())
        self._drag_idx = -1
        self.update()
