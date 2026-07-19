"""Compatibility shim — moved to sim/visuals/primitives.py (PLAN.md Phase 0):
this geometry code was already Qt-free, so it now lives in the sim/ package
alongside the rest of the physics-only content it's used to build."""

from sim.visuals.primitives import (  # noqa: F401
    make_box, make_cuboid, make_sphere, make_cylinder, make_cone, make_pyramid,
)
