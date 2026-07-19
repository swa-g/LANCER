"""Minimal envelope + atomic JSON store for data/<kind>/<name>.json (PLAN.md
data layout). Nothing in Phase 0 writes real data yet — vehicle blueprints,
environments, sensor rigs, etc. arrive in later phases — but this is the one
place every later phase reads/writes through, so it's built now against the
frozen envelope shape rather than retrofitted later.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

SCHEMA_VERSION = 1
DATA_ROOT = Path(__file__).resolve().parent.parent.parent / "data"

_KIND_DIRS = {
    "vehicles": "vehicles",
    "environments": "environments",
    "rigs": "rigs",
    "scenarios": "scenarios",
}


class MissingReferenceError(Exception):
    pass


def _kind_dir(kind: str) -> Path:
    d = DATA_ROOT / _KIND_DIRS.get(kind, kind)
    d.mkdir(parents=True, exist_ok=True)
    return d


def make_envelope(schema: str, name: str, body: dict, display_name: str | None = None,
                  requires: dict | None = None, created: str | None = None,
                  modified: str | None = None) -> dict:
    return {
        "schema": schema,
        "schema_version": SCHEMA_VERSION,
        "name": name,
        "display_name": display_name or name,
        "created": created,
        "modified": modified,
        "requires": requires or {},
        "body": body,
    }


def save(kind: str, name: str, envelope: dict) -> Path:
    """Atomic write: tmp file + os.replace, so a OneDrive sync mid-write can
    never observe (or leave behind) a half-written file."""
    path = _kind_dir(kind) / f"{name}.json"
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(envelope, indent=2), encoding="utf-8")
    os.replace(tmp, path)
    return path


def load(kind: str, name: str) -> dict:
    path = _kind_dir(kind) / f"{name}.json"
    if not path.exists():
        raise MissingReferenceError(f"{kind}/{name} not found")
    return json.loads(path.read_text(encoding="utf-8"))


def list_names(kind: str) -> list[str]:
    return sorted(p.stem for p in _kind_dir(kind).glob("*.json"))


def delete(kind: str, name: str) -> None:
    """Removes a saved <kind>/<name>.json — a no-op if it doesn't exist (the
    caller may only have a built-in in-code default under that name, which
    this store knows nothing about)."""
    path = _kind_dir(kind) / f"{name}.json"
    path.unlink(missing_ok=True)
