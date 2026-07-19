"""Shared Panda3D engine for all 3D viewports.

Moved verbatim from gui/viewport3d/engine.py (PLAN.md Phase 0) — this module
was already Qt-free (only panda3d.core + direct.showbase.ShowBase), so it
belongs in the sim/ package where headless training can reach it directly.
gui/viewport3d/engine.py is now a re-export shim.

Panda3D's `ShowBase` is a process-global singleton, so we create exactly ONE
for the whole app (`get_base()`), and every `Viewport3D` borrows it. Each
viewport then owns an independent render target created by `make_target()`:
its own offscreen buffer (a child of the shared host window, so it shares the
GL context), its own camera, and its own scene root (`cam.node().setScene(...)`
isolates the scenes from one another). Only the visible viewport keeps its
buffer active, so hidden tabs cost nothing.

This is what makes the viewport reusable across tabs: constructing a second
`Viewport3D` no longer means a second `ShowBase` (which would crash).
"""

from direct.showbase.ShowBase import ShowBase
from panda3d.core import (
    loadPrcFileData, Texture, NodePath, LColor, GraphicsOutput,
    FrameBufferProperties, WindowProperties, GraphicsPipe,
)

_MULTISAMPLES = 4   # MSAA level for viewport buffers (smooths polygon edges)

VIEWPORT_BG = LColor(0.141, 0.141, 0.141, 1.0)   # Blender-esque neutral dark gray

_base = None
_target_serial = 0


def _configure_once() -> None:
    loadPrcFileData("", "gl-version 3 2")           # core profile for GLSL 1.50 grid shader
    loadPrcFileData("", "window-type offscreen")    # host window is offscreen; we never show it
    loadPrcFileData("", "win-size 64 64")           # host window is tiny/unused (viewports have their own buffers)
    loadPrcFileData("", "sync-video 0")
    loadPrcFileData("", "audio-library-name null")
    loadPrcFileData("", "notify-level warning")
    loadPrcFileData("", "framebuffer-multisample 1")   # allow MSAA framebuffers
    loadPrcFileData("", f"multisamples {_MULTISAMPLES}")


def get_base() -> ShowBase:
    """The one shared ShowBase. Created lazily on first viewport."""
    global _base
    if _base is None:
        _configure_once()
        _base = ShowBase()
        _base.disableMouse()   # cameras are driven by each viewport's OrbitCamera
    return _base


def make_target(w: int, h: int):
    """Create an independent render target: (buffer, texture, camera, scene).

    - buffer: offscreen GraphicsBuffer, child of the shared host window
    - texture: RAM-backed color texture (for the Qt QImage blit)
    - camera: NodePath, renders `scene` into `buffer`
    - scene: NodePath root for this viewport's content (isolated via setScene)

    The buffer starts INACTIVE — the widget activates it while visible.
    """
    global _target_serial
    base = get_base()
    _target_serial += 1
    name = f"viewport_{_target_serial}"

    tex = Texture(name + "_tex")

    # A multisampled offscreen buffer (created via makeOutput so we can request
    # MSAA in the FrameBufferProperties — makeTextureBuffer can't). The MSAA is
    # resolved automatically when the color is copied to the RAM texture we blit
    # into Qt, so edges come out anti-aliased.
    fb = FrameBufferProperties()
    fb.setRgbColor(True)
    fb.setRgbaBits(8, 8, 8, 8)
    fb.setDepthBits(24)
    fb.setMultisamples(_MULTISAMPLES)
    buf = base.graphicsEngine.makeOutput(
        base.pipe, name, 0, fb, WindowProperties.size(max(w, 1), max(h, 1)),
        GraphicsPipe.BFRefuseWindow, base.win.getGsg(), base.win)
    if buf is None:   # MSAA unsupported here → fall back to a plain texture buffer
        buf = base.win.makeTextureBuffer(name, max(w, 1), max(h, 1), tex, to_ram=True)
    else:
        buf.addRenderTexture(tex, GraphicsOutput.RTMCopyRam, GraphicsOutput.RTPColor)
    buf.setClearColorActive(True)
    buf.setClearColor(VIEWPORT_BG)
    buf.setActive(False)

    scene = NodePath(name + "_scene")
    cam = base.makeCamera(buf)
    cam.reparentTo(scene)
    cam.node().setScene(scene)

    return buf, tex, cam, scene


def render_texture(tex: Texture):
    """Return (w, h, rgba_bytes) for a RAM-backed texture, or None if not ready."""
    w, h = tex.getXSize(), tex.getYSize()
    if w <= 0 or h <= 0 or not tex.hasRamImage():
        return None
    return w, h, bytes(tex.getRamImageAs("RGBA"))
