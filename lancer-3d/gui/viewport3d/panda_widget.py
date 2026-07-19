"""Reusable Panda3D 3D viewport painted into a Qt widget.

Each `Viewport3D` borrows the ONE shared engine (`engine.get_base()`) and owns
an independent render target — its own offscreen buffer, camera, and scene root
(see `engine.make_target`). So any number of tabs can each embed their own
viewport; they never fight over a `ShowBase` (which is a process singleton).
Rendering is gated on visibility: a viewport activates its buffer and runs its
frame timer only while shown, so hidden tabs cost nothing and only the visible
one renders (matches "independent viewports, not simultaneously on").

We render to an offscreen buffer and blit the pixels into a QImage each frame
rather than reparenting a native Panda3D window into Qt: on macOS the Cocoa
backend's legacy `lockFocusIfCanDraw` path hard-crashes (SIGABRT) against Qt6's
layer-backed views. Offscreen blitting behaves identically on all platforms and
lets Qt own mouse/keyboard input normally.
"""

from PyQt6.QtWidgets import QWidget, QLabel
from PyQt6.QtCore import Qt, QTimer, QPointF, QEvent, pyqtSignal
from PyQt6.QtGui import QImage, QPainter, QColor

from panda3d.core import (
    PerspectiveLens, OrthographicLens, AntialiasAttrib,
    DirectionalLight, AmbientLight, LColor, Point2, Point3,
)

from gui.viewport3d import engine
from gui.viewport3d.orbit_camera import OrbitCamera
from gui.viewport3d.axes import build_axes
from gui.viewport3d.grid import GridPlanes, format_spacing

_FALLBACK_BG = QColor(36, 36, 36)

_DOLLY_KEY_SPEED = 12.0   # per-FRAME dolly step while a W/A/S/D key is held (pixel-equivalent)


class Viewport3D(QWidget):
    """Blender-style 3D viewport: orbit / look / dolly / zoom navigation and
    perspective/orthographic presets, rendered via an independent offscreen
    Panda3D buffer and painted into this widget while visible.

    Reusable across tabs — construct one per tab. Add content to `.scene`
    (a NodePath); it is lit by a directional + ambient light already in the
    scene, and isolated from every other viewport's scene.

    A `World` (ground/sky/sun/physics) attaches via the extension hooks:
    `add_frame_callback` (per-frame stepping), `viewport_clicked` (a plain
    left-click, for picking), `world_ray` (film→world pick ray), and
    `set_clear_color` / `disable_default_lights`.
    """

    # Emitted on a plain left-click (no Shift, no drag), with the click point in
    # normalized film coords ([-1,1], y up) — used for scene picking.
    viewport_clicked = pyqtSignal(float, float)

    _CLICK_SLOP = 4.0   # px of movement below which a press+release counts as a click

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        self.setMinimumSize(50, 50)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)   # right-drag is a nav gesture, not a menu

        self._qimage    = None
        self._last_pos  = QPointF()
        self._keys_down = set()   # W/A/S/D currently held → applied per frame in _tick
        self._key_consumer = None   # when set, WASD goes here instead of camera dolly (drive mode)
        self._frame_callbacks = []   # fn(dt) run each rendered frame (e.g. physics step)
        self._press_pos    = QPointF()
        self._press_moved  = 0.0     # accumulated |movement| since last press, for click detection

        self.base = engine.get_base()
        self._buffer, self._tex, self._cam, self.scene = engine.make_target(
            max(self.width(), 1), max(self.height(), 1)
        )
        # MMultisample smooths polygon edges (needs the MSAA buffer from
        # engine.make_target); MLine keeps the grid/axis lines smooth.
        self.scene.setAntialias(AntialiasAttrib.MMultisample | AntialiasAttrib.MLine)

        self._persp_lens = PerspectiveLens()
        self._persp_lens.setFov(50)
        self._persp_lens.setNear(0.05)
        self._persp_lens.setFar(5000)

        self._ortho_lens = OrthographicLens()
        self._ortho_lens.setNear(-5000)
        self._ortho_lens.setFar(5000)

        self._cam.node().setLens(self._persp_lens)

        # Lights so any content added to .scene reads as 3D (grid/axes are unlit).
        dl = DirectionalLight("viewport_dl")
        dl.setColor((0.9, 0.9, 0.9, 1.0))
        dlnp = self.scene.attachNewNode(dl)
        dlnp.setHpr(-40, -60, 0)
        al = AmbientLight("viewport_al")
        al.setColor((0.35, 0.35, 0.4, 1.0))
        alnp = self.scene.attachNewNode(al)
        self.scene.setLight(dlnp)
        self.scene.setLight(alnp)
        self._default_light_nps = [dlnp, alnp]   # a World clears these to own lighting

        self.axes = build_axes(self.scene)
        self.grid_planes = GridPlanes(self.scene)
        self.camera_rig = OrbitCamera(self._cam, self.scene, self._persp_lens, self._ortho_lens)

        # Corner readout of the current grid scale (minor square / major square).
        self._scale_label = QLabel(self)
        self._scale_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._scale_label.setStyleSheet(
            "color: rgba(200,200,205,0.85); background: rgba(0, 0, 0, 0.4); "
            "border-radius: 4px; padding: 3px 6px; font-size: 11px;"
        )
        self._scale_text = ""

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)

        self._aux_buffers = []   # extra offscreen buffers (e.g. a World's shadow map) gated the same way

    # ── Visibility-gated rendering ───────────────────────────────────────
    # Only the visible viewport activates its buffer and runs its frame timer,
    # so hidden tabs use zero GPU/CPU and only one viewport renders at a time.

    def showEvent(self, event) -> None:
        self._buffer.setActive(True)
        for buf in self._aux_buffers:
            buf.setActive(True)
        if not self._timer.isActive():
            self._timer.start(16)   # ~60 fps
        super().showEvent(event)

    def hideEvent(self, event) -> None:
        self._timer.stop()
        self._buffer.setActive(False)
        for buf in self._aux_buffers:
            buf.setActive(False)
        self._keys_down.clear()
        super().hideEvent(event)

    # ── Render loop ──────────────────────────────────────────────────────

    def _tick(self) -> None:
        self._apply_key_dolly()
        for cb in self._frame_callbacks:
            cb(1.0 / 60.0)
        self.base.taskMgr.step()
        self.grid_planes.update_camera(self._cam, self.scene, self.camera_rig.distance)
        self._refresh_scale_label()
        self._refresh_image()
        self.update()

    def _apply_key_dolly(self) -> None:
        # Smooth WASD: drive the dolly from the held-key set once per frame,
        # not from OS key-repeat events (which stutter). dolly(dx, dy): +dx =
        # right, -dy = forward.
        keys = self._keys_down
        if self._key_consumer is not None:
            self._key_consumer(keys)   # drive mode: WASD goes to the vehicle instead
            return
        if not keys:
            return
        s = _DOLLY_KEY_SPEED
        dx = (s if Qt.Key.Key_D in keys else 0.0) - (s if Qt.Key.Key_A in keys else 0.0)
        dy = (s if Qt.Key.Key_S in keys else 0.0) - (s if Qt.Key.Key_W in keys else 0.0)
        if dx or dy:
            self.camera_rig.dolly(dx, dy)

    def _refresh_scale_label(self) -> None:
        minor = self.grid_planes.minor_cell
        # Minor square (fine lines) / major square (bold lines, 10x the minor).
        text = f"grid  {format_spacing(minor)}  /  {format_spacing(minor * 10.0)}"
        if text != self._scale_text:
            self._scale_text = text
            self._scale_label.setText(text)
            self._scale_label.adjustSize()
            self._position_scale_label()

    def _position_scale_label(self) -> None:
        self._scale_label.move(10, self.height() - self._scale_label.height() - 8)

    def _refresh_image(self) -> None:
        got = engine.render_texture(self._tex)
        if got is None:
            return
        w, h, data = got
        raw = QImage(data, w, h, QImage.Format.Format_RGBA8888)
        # Panda3D textures are stored bottom-row-first; QImage expects top-first.
        # .mirrored() deep-copies, so `raw` (backed by the local `data`) is safe to drop.
        self._qimage = raw.mirrored(False, True)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        if self._qimage is not None:
            painter.drawImage(self.rect(), self._qimage)
        else:
            painter.fillRect(self.rect(), _FALLBACK_BG)
        painter.end()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        w, h = max(self.width(), 1), max(self.height(), 1)
        self._buffer.setSize(w, h)
        self.camera_rig.refresh_aspect(w / h)
        self._position_scale_label()

    def closeEvent(self, event) -> None:
        self._timer.stop()
        self._buffer.setActive(False)
        self.base.graphicsEngine.removeWindow(self._buffer)
        super().closeEvent(event)

    # ── Mouse / trackpad navigation ─────────────────────────────────────
    #                        Trackpad                     Mouse & keyboard
    #   Dolly ...... two-finger drag (no click)           W / A / S / D
    #   Orbit ...... Shift + one-finger click-drag        Shift + left-drag
    #   Look ....... Shift + two-finger drag (no click)   Shift + right-drag
    #   Zoom ....... pinch                                wheel
    #
    # How the gestures reach Qt:
    #   • one-finger click-drag → mouseMoveEvent with LeftButton held (a
    #     trackpad one-finger click == LeftButton). Shift = orbit.
    #   • mouse right-drag → mouseMoveEvent with RightButton held. Shift = look.
    #   • two-finger drag (no click) → wheelEvent with a non-null pixelDelta.
    #     No Shift = dolly; Shift = look. (A real mouse wheel has a null
    #     pixelDelta, so wheel = zoom, never confused with this.)
    # Orbit and Look BOTH require Shift; without it, a button drag does nothing.
    # look-around and orbit share the yaw+pitch math but differ in what stays
    # fixed: look-around holds the camera position (target slides), orbit holds
    # the target (camera revolves around it).
    #
    # NOTE on zoom: the request was once three-finger drag, but macOS does not
    # hand continuous three-finger drag deltas to an app (they're OS-reserved /
    # only arrive as discrete swipes), so trackpad zoom is pinch — handled as a
    # NativeGesture in event() below. Mouse zoom is the wheel.

    def event(self, e) -> bool:
        # macOS trackpad pinch arrives as a native gesture, not a wheel event.
        if e.type() == QEvent.Type.NativeGesture:
            if e.gestureType() == Qt.NativeGestureType.ZoomNativeGesture:
                # value() > 0 = fingers apart = zoom in; zoom() takes notches
                # where positive notches move the camera closer.
                self.camera_rig.zoom(e.value() * 12.0)
                return True
        return super().event(e)

    def mousePressEvent(self, event) -> None:
        self.setFocus(Qt.FocusReason.MouseFocusReason)   # so W/A/S/D reach keyPressEvent
        self._last_pos = event.position()
        self._press_pos = event.position()
        self._press_moved = 0.0
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        # Recenter pivot on the origin, reset zoom and rotation to defaults.
        self.camera_rig.reset_view()
        super().mouseDoubleClickEvent(event)

    def mouseMoveEvent(self, event) -> None:
        pos = event.position()
        dx = pos.x() - self._last_pos.x()
        dy = pos.y() - self._last_pos.y()
        self._last_pos = pos
        self._press_moved += abs(dx) + abs(dy)   # gate click-vs-drag detection
        # Orbit/Look only while Shift is held (live, so it can engage mid-drag):
        #   Left button → orbit  |  Right button → look.
        if (dx or dy) and (event.modifiers() & Qt.KeyboardModifier.ShiftModifier):
            btns = event.buttons()
            if btns & Qt.MouseButton.LeftButton:
                self.camera_rig.orbit(dx, dy)
            elif btns & Qt.MouseButton.RightButton:
                self.camera_rig.look_around(dx, dy)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        # A plain left button press+release that didn't drag and wasn't a Shift
        # nav gesture = a pick click. Emit it in film coords for scene picking.
        if (event.button() == Qt.MouseButton.LeftButton
                and not (event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
                and self._press_moved <= self._CLICK_SLOP):
            fx, fy = self._film_coords(event.position())
            self.viewport_clicked.emit(fx, fy)
        super().mouseReleaseEvent(event)

    def _film_coords(self, pos: QPointF) -> tuple[float, float]:
        """Widget pixel → normalized film coords in [-1, 1] with y up."""
        w, h = max(self.width(), 1), max(self.height(), 1)
        return (2.0 * pos.x() / w - 1.0, 1.0 - 2.0 * pos.y() / h)

    _DOLLY_KEYS = frozenset({Qt.Key.Key_W, Qt.Key.Key_A, Qt.Key.Key_S, Qt.Key.Key_D})

    def keyPressEvent(self, event) -> None:
        # Record the held key; actual movement happens per frame in _tick so it
        # stays smooth regardless of the OS key-repeat cadence.
        k = event.key()
        if k in self._DOLLY_KEYS:
            self._keys_down.add(k)
            event.accept()
        else:
            super().keyPressEvent(event)

    def keyReleaseEvent(self, event) -> None:
        # Ignore auto-repeat releases (X11/Windows synthesize them between
        # repeats); only a real release should stop the movement.
        if event.isAutoRepeat():
            event.accept()
            return
        k = event.key()
        if k in self._DOLLY_KEYS:
            self._keys_down.discard(k)
            event.accept()
        else:
            super().keyReleaseEvent(event)

    def focusOutEvent(self, event) -> None:
        # Drop held keys so movement can't get "stuck" if focus leaves mid-press.
        self._keys_down.clear()
        super().focusOutEvent(event)

    def wheelEvent(self, event) -> None:
        pixel_delta = event.pixelDelta()
        if not pixel_delta.isNull():
            # Trackpad two-finger drag, no click (Qt reports pixelDelta only for
            # trackpads, never for a real mouse wheel): Shift = look, else dolly.
            if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                self.camera_rig.look_around(pixel_delta.x(), pixel_delta.y())
            else:
                self.camera_rig.dolly(pixel_delta.x(), pixel_delta.y())
        else:
            # Real mouse wheel = zoom.
            notches = event.angleDelta().y() / 120.0
            if notches:
                self.camera_rig.zoom(notches)
        super().wheelEvent(event)

    # ── Public API ───────────────────────────────────────────────────────

    def set_view(self, name: str) -> None:
        self.camera_rig.set_view(name)
        self.grid_planes.set_view_plane(name)

    def current_view(self) -> str:
        return self.camera_rig.current_view_label()

    # ── World / content extension hooks ─────────────────────────────────

    def add_frame_callback(self, cb) -> None:
        """Register fn(dt) to run once per rendered frame (e.g. a physics step).
        Only fires while the viewport is visible (the frame timer is gated)."""
        self._frame_callbacks.append(cb)

    def set_key_consumer(self, cb) -> None:
        """When set, WASD no longer dollies the camera each frame — instead
        cb(keys_down: set[Qt.Key]) is called (drive mode, PLAN.md Phase 1).
        Pass None to restore normal camera dolly. Runs before this frame's
        other callbacks (see `_tick`), so a vehicle's control gets applied
        before the physics step that same frame."""
        self._key_consumer = cb

    def world_ray(self, fx: float, fy: float):
        """Pick ray for a film-space point ([-1,1], y up): returns (near, far)
        world-space Points through that pixel, or None. Uses the current lens
        (perspective or orthographic)."""
        lens = self._cam.node().getLens()
        near, far = Point3(), Point3()
        if not lens.extrude(Point2(fx, fy), near, far):
            return None
        return (self.scene.getRelativePoint(self._cam, near),
                self.scene.getRelativePoint(self._cam, far))

    def set_clear_color(self, r: float, g: float, b: float) -> None:
        """Override the viewport background (e.g. a sky color)."""
        self._buffer.setClearColor(LColor(r, g, b, 1.0))

    def reset_clear_color(self) -> None:
        self._buffer.setClearColor(engine.VIEWPORT_BG)

    def disable_default_lights(self) -> None:
        """Detach the built-in directional+ambient lights so an attached World
        can own all lighting (its sun + ambient)."""
        for np in self._default_light_nps:
            self.scene.clearLight(np)

    def add_auxiliary_buffer(self, buffer) -> None:
        """Register an extra offscreen GraphicsOutput (e.g. a World's shadow
        map) to be activated/deactivated in lockstep with this viewport's main
        buffer, so it also costs nothing while hidden."""
        self._aux_buffers.append(buffer)
        buffer.setActive(self.isVisible())
