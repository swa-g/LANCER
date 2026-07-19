"""Compatibility shim — moved to sim/render/engine.py (PLAN.md Phase 0): the
render engine was already Qt-free, so it now lives in the sim/ package where
headless training can reach it without importing anything under gui/."""

from sim.render.engine import (  # noqa: F401
    get_base, make_target, render_texture, VIEWPORT_BG,
)
