"""Ground surface material schema — lets different terrain types (asphalt,
ice, stone, grass, mud, sand, ...) be distinguished later without touching
the ground's own geometry code. Only one preset ships for now ("grass",
the existing generic default); this just gives the environment-design
work a real schema to build on top of.

  kind: "rigid" | "deformable"
  # rigid:
  friction: float   — coefficient of friction, feeds the ground body's
                       BulletRigidBodyNode.setFriction() directly.
  texture:  str      — material id (asphalt/ice/stone/concrete/...);
                       VISUAL ONLY for now, no texture-mapping work yet —
                       just an identifier reserved for later.
  # deformable:
  deformation_capacity: float — how deep it sinks (grass shallow, mud deep).
  cohesiveness:         float — how loose/grippy (sand vs. dirt vs. gravel).
                       Both stored/plumbed through now but NOT given real
                       physics yet (no sinkage/rolling-resistance model) —
                       deferred until surfaces get played with properly.
"""

from __future__ import annotations

PRESETS: dict[str, dict] = {
    "grass": {
        "kind": "deformable",
        "friction": 0.8,
        "deformation_capacity": 0.02,
        "cohesiveness": 0.6,
    },
}

DEFAULT_SURFACE = "grass"


def load(name: str) -> dict:
    return dict(PRESETS.get(name, PRESETS[DEFAULT_SURFACE]))


def list_names() -> list[str]:
    return sorted(PRESETS)


def friction_for(surface: dict) -> float:
    """The value fed straight into the ground body's setFriction() —
    `friction` for rigid surfaces; deformable surfaces don't have a real
    physics model yet, so `friction` doubles as a placeholder ground-feel
    knob for them too until the sinkage/rolling-resistance pass exists."""
    return surface.get("friction", 0.8)
