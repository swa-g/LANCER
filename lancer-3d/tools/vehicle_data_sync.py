"""Bulk vehicle-data sync between the app's blueprints and an Excel workbook.

Three sheets, one row per vehicle, one column per parameter, all keyed by a
shared "Vehicle" name column:
  BLUEPRINTS — topology only: Axle Configuration (one of `blueprint.
              AXLE_CONFIGS`, e.g. "2+4" — blank/non-matching means a custom,
              hand-tuned axle layout) + per-axle Y position ("Axle Offsets")
              and Lateral offset, matching exactly the two axle sub-fields
              the BLUEPRINT panel's own axle table lets you edit (Wheel
              count is shown too, for readability, but only used as the
              source of truth when Axle Configuration is blank/custom —
              see import_workbook's reconstruction logic below). Steer/
              driven aren't independently editable anywhere in the app
              either — they're always axle-position-derived (first axle
              steers, every other axle is driven, matching `blueprint.
              default_axles_for_config`'s own convention).
  EXTERNALS — everything about how the vehicle LOOKS: body color + the 4
              optional per-block color overrides, body/hood/trunk/roof
              shape, glass, lights, wheel appearance (tyre bevel/rim),
              cargo container, and `ground_clearance` (a real top-level
              blueprint field, but purely cosmetic — see geometry.py).
  INTERNALS — mechanical spec: dims, mass, CoM drop, wheel radius/width,
              suspension, powertrain.

Only "wheeled"-vclass blueprints are in scope — the same restriction the
BLUEPRINT/EXTERNALS/INTERNALS config panel already has (see
`gui/tabs/vehicle/blueprint_config.py::_editable_names`): pedestrian and
articulated blueprints have a structurally different shape (no flat
wheel_radius/powertrain/body_template) and would need their own sync
scheme entirely. `export` silently skips them (with a printed/returned
note); `import` refuses to touch a row missing from any of the 3 sheets.

Usage:
    conda run -n py310 python tools/vehicle_data_sync.py export [path]
    conda run -n py310 python tools/vehicle_data_sync.py import [path]

`path` defaults to `vehicle_data.xlsx` at the repo root. The app's own
"Data > Vehicle Data" menu (see gui/app.py) calls `export_workbook`/
`import_workbook` directly (Open in Excel / Sync with Excel).

Round-trip semantics: `import` writes each row via `sim.vehicles.blueprint.
save()` — i.e. into `data/vehicles/<name>.json`, which SHADOWS a built-in
PRESETS entry of the same name (see `blueprint.load()`'s lookup order) but
never edits `sim/vehicles/blueprint.py` itself. A row naming a vehicle that
doesn't exist yet creates a brand-new saved blueprint, seeded from
`blueprint.blank_blueprint()`'s defaults for any field the sheet leaves
blank. This is exactly what the GUI's own Save/Save As buttons do — bulk
Excel edits and the live app's edits are the same underlying store, so
either can override the other (whichever was written most recently wins).

Keeping Excel current without a timestamp/conflict scheme: `upsert_vehicle()`
writes ONE vehicle's current blueprint into every sheet of an ALREADY-
EXPORTED workbook — `gui/viewport3d/vehicle_binding.py`'s `save()`/`save_as()`
call it automatically, so every in-app Save/Save As immediately updates
`vehicle_data.xlsx` too (a no-op if that file doesn't exist yet — this only
keeps an existing export current, it doesn't create one). This sidesteps
needing "latest wins" conflict resolution entirely: the app is always the
one propagating its own changes outward the moment they happen, so Excel
never goes stale relative to in-app edits in the first place.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from openpyxl import Workbook, load_workbook
from openpyxl.utils import get_column_letter

from sim.vehicles import blueprint as bp_store

DEFAULT_PATH = Path(__file__).resolve().parent.parent / "vehicle_data.xlsx"

_NAME_COL = "Vehicle"
SHEET_BLUEPRINTS = "BLUEPRINTS"
SHEET_EXTERNALS = "EXTERNALS"
SHEET_INTERNALS = "INTERNALS"


# ── Field spec ────────────────────────────────────────────────────────────
# (header, path, kind) — `path` is a dict-path tuple resolved against the
# blueprint dict (e.g. ("suspension", "stiffness")); `kind` drives
# cell<->Python conversion: "float" | "int" | "bool" | "color" (RGBA tuple
# <-> "#RRGGBB" hex string, alpha always 1.0 in this schema) | "color_opt"
# (like "color" but None/blank means "inherit body color" — used by the 4
# optional per-block overrides).

INTERNALS_FIELDS = [
    ("Length (m)", ("dims", "length"), "float"),
    ("Width (m)", ("dims", "width"), "float"),
    ("Mass (kg)", ("mass",), "float"),
    ("CoM drop (m)", ("com_drop",), "float"),
    ("Wheel radius (m)", ("wheel_radius",), "float"),
    ("Wheel width (m)", ("wheel_width",), "float"),
    ("Suspension stiffness", ("suspension", "stiffness"), "float"),
    ("Suspension damping compression", ("suspension", "damping_compression"), "float"),
    ("Suspension damping relaxation", ("suspension", "damping_relaxation"), "float"),
    ("Suspension max travel (cm)", ("suspension", "max_travel_cm"), "float"),
    ("Suspension friction slip", ("suspension", "friction_slip"), "float"),
    ("Suspension roll influence", ("suspension", "roll_influence"), "float"),
    ("Engine force (N, legacy)", ("powertrain", "max_engine_force"), "float"),
    ("Max torque (Nm)", ("powertrain", "max_torque_nm"), "float"),
    ("Max power (kW)", ("powertrain", "max_power_kw"), "float"),
    ("Max motor RPM", ("powertrain", "max_rpm"), "float"),
    ("Speed gain (k)", ("powertrain", "speed_gain"), "float"),
    ("Brake force (N)", ("powertrain", "max_brake_force"), "float"),
    ("Brake front bias", ("powertrain", "brake_front_bias"), "float"),
    ("Tire grip mu", ("powertrain", "tire_grip_mu"), "float"),
    ("Max steer (deg)", ("powertrain", "max_steer_deg"), "float"),
    ("Steer rate (deg/s)", ("powertrain", "steer_rate_deg_s"), "float"),
    ("Steer autocenter rate (deg/s)", ("powertrain", "steer_autocenter_rate_deg_s"), "float"),
    ("Steer deadzone", ("powertrain", "steer_deadzone"), "float"),
    ("Top speed (m/s)", ("powertrain", "top_speed"), "float"),
]

EXTERNALS_FIELDS = [
    ("Body color", ("color",), "color"),
    ("Roof color (blank = body)", ("body_template", "roof_color"), "color_opt"),
    ("Cabin color (blank = body)", ("body_template", "cabin_color"), "color_opt"),
    ("Hood color (blank = body)", ("body_template", "hood_color"), "color_opt"),
    ("Trunk color (blank = body)", ("body_template", "trunk_color"), "color_opt"),
    ("Ground clearance (m)", ("ground_clearance",), "float"),
    ("Body height (m)", ("body_template", "body_height"), "float"),
    ("Roof height ratio (F)", ("body_template", "roof_height_ratio"), "float"),
    ("Hood length frac (F)", ("body_template", "hood_frac"), "float"),
    ("Hood taper (F)", ("body_template", "hood_height_frac"), "float"),
    ("Trunk length frac (F)", ("body_template", "trunk_frac"), "float"),
    ("Trunk taper (F)", ("body_template", "trunk_height_frac"), "float"),
    ("Roof length frac (F)", ("body_template", "roof_length_frac"), "float"),
    ("Roof width frac (F)", ("body_template", "roof_width_frac"), "float"),
    ("Roof offset (m)", ("body_template", "roof_offset_m"), "float"),
    ("Front windshield enabled", ("body_template", "front_windshield_enabled"), "bool"),
    ("Front windshield frame H (m)", ("body_template", "front_windshield_frame_h"), "float"),
    ("Front windshield frame V (m)", ("body_template", "front_windshield_frame_v"), "float"),
    ("Rear windshield enabled", ("body_template", "rear_windshield_enabled"), "bool"),
    ("Rear windshield frame H (m)", ("body_template", "rear_windshield_frame_h"), "float"),
    ("Rear windshield frame V (m)", ("body_template", "rear_windshield_frame_v"), "float"),
    ("Side windows per side", ("body_template", "num_windows"), "int"),
    ("Window frame first (m)", ("body_template", "window_frame_first"), "float"),
    ("Window frame last (m)", ("body_template", "window_frame_last"), "float"),
    ("Window frame mid (m)", ("body_template", "window_frame_mid"), "float"),
    ("Side window frame V (m)", ("body_template", "glass_frame"), "float"),
    ("Window color", ("body_template", "window_color"), "color"),
    ("Front light color", ("body_template", "light_color_front"), "color"),
    ("Rear light color", ("body_template", "light_color_rear"), "color"),
    ("Front light width frac (F)", ("body_template", "front_light_width_frac"), "float"),
    ("Front light height frac (F)", ("body_template", "front_light_height_frac"), "float"),
    ("Rear light width frac (F)", ("body_template", "rear_light_width_frac"), "float"),
    ("Rear light height frac (F)", ("body_template", "rear_light_height_frac"), "float"),
    ("Indicator color", ("body_template", "indicator_color"), "color"),
    ("Indicator width frac (F)", ("body_template", "indicator_width_frac"), "float"),
    ("Indicator height frac (F)", ("body_template", "indicator_height_frac"), "float"),
    ("Tyre bevel frac (F)", ("body_template", "tyre_bevel_frac"), "float"),
    ("Rim size frac (F)", ("body_template", "rim_size_frac"), "float"),
    ("Rim color", ("body_template", "rim_color"), "color"),
    ("Container enabled", ("body_template", "container_enabled"), "bool"),
    ("Container length frac (F)", ("body_template", "container_length_frac"), "float"),
    ("Container width frac (F)", ("body_template", "container_width_frac"), "float"),
    ("Container height frac (F)", ("body_template", "container_height_frac"), "float"),
    ("Container color", ("body_template", "container_color"), "color"),
]

# Per-axle columns for the BLUEPRINTS sheet, repeated for axle groups 1..N
# (N = the widest vehicle's axle count at export time; import reads however
# many axleN.* groups are actually present). A blank "Wheel count" cell
# means that vehicle simply has fewer axles than the sheet's widest row.
AXLE_FIELDS = [
    ("Y frac (0=front..1=rear)", "y_frac", "float"),
    ("Wheel count (1/2/4)", "wheel_count", "int"),
    ("Lateral offset (m)", "lateral_offset", "float"),
]


# ── Value conversion ──────────────────────────────────────────────────────

def _to_cell(value, kind: str):
    if kind == "color":
        r, g, b = value[0], value[1], value[2]
        return "#{:02X}{:02X}{:02X}".format(round(r * 255), round(g * 255), round(b * 255))
    if kind == "color_opt":
        if not value:
            return None
        return _to_cell(value, "color")
    if kind == "bool":
        return bool(value)
    return value  # float / int written as-is (full precision — no display rounding)


def _from_cell(raw, kind: str, default=None):
    if raw is None or raw == "":
        return default
    if kind == "float":
        return float(raw)
    if kind == "int":
        return int(round(float(raw)))
    if kind == "bool":
        if isinstance(raw, bool):
            return raw
        s = str(raw).strip().lower()
        return s in ("true", "1", "yes", "y")
    if kind in ("color", "color_opt"):
        s = str(raw).strip().lstrip("#")
        if not s:
            return None if kind == "color_opt" else default
        r = int(s[0:2], 16) / 255.0
        g = int(s[2:4], 16) / 255.0
        b = int(s[4:6], 16) / 255.0
        return (r, g, b, 1.0)
    return raw


def _get_path(bp: dict, path: tuple):
    d = bp
    for k in path:
        d = d[k]
    return d


def _set_path(bp: dict, path: tuple, value) -> None:
    d = bp
    for k in path[:-1]:
        d = d.setdefault(k, {})
    d[path[-1]] = value


def _has_path(bp: dict, path: tuple) -> bool:
    d = bp
    for k in path:
        if not isinstance(d, dict) or k not in d:
            return False
        d = d[k]
    return True


# ── Eligible vehicle selection (mirrors the GUI's own restriction) ────────

def _eligible_names() -> list[str]:
    names = []
    for name in bp_store.list_names():
        bp = bp_store.load(name)
        if "wheel_radius" in bp and "powertrain" in bp and "body_template" in bp:
            names.append(name)
    return sorted(names)


def _skipped_names() -> list[str]:
    return sorted(set(bp_store.list_names()) - set(_eligible_names()))


def _autosize(ws) -> None:
    for col_idx, col_cells in enumerate(ws.columns, start=1):
        width = max((len(str(c.value)) for c in col_cells if c.value is not None), default=8)
        ws.column_dimensions[get_column_letter(col_idx)].width = min(max(width + 2, 10), 40)


# ── Row builders (shared by export_workbook and upsert_vehicle) ──────────

def _blueprint_row_values(bp: dict, max_axles: int) -> list:
    """Row values for the BLUEPRINTS sheet, EXCLUDING the leading Vehicle
    name column: [Axle Configuration, then max_axles groups of
    (Y frac, Wheel count, Lateral offset)]."""
    axles = bp.get("axles", [])
    row = [bp_store.axle_config_for(axles)]
    for i in range(max_axles):
        axle = axles[i] if i < len(axles) else None
        for _, key, kind in AXLE_FIELDS:
            row.append(_to_cell(axle[key], kind) if axle is not None else None)
    return row


def _externals_row_values(bp: dict) -> list:
    row = []
    for _, field_path, kind in EXTERNALS_FIELDS:
        has = _has_path(bp, field_path)
        row.append(_to_cell(_get_path(bp, field_path), kind) if has else None)
    return row


def _internals_row_values(bp: dict) -> list:
    return [_to_cell(_get_path(bp, field_path), kind) for _, field_path, kind in INTERNALS_FIELDS]


def _blueprint_headers(max_axles: int) -> list:
    headers = [_NAME_COL, "Axle Configuration"]
    for i in range(1, max_axles + 1):
        for h, _, _ in AXLE_FIELDS:
            headers.append(f"Axle {i}: {h}")
    return headers


# ── Export ────────────────────────────────────────────────────────────────

def export_workbook(path: Path) -> dict:
    """Writes the 3-sheet workbook. Returns a summary dict:
    {"path": Path, "written": [names], "skipped": [names]}."""
    names = _eligible_names()
    skipped = _skipped_names()

    blueprints = {name: bp_store.load(name) for name in names}
    max_axles = max((len(bp.get("axles", [])) for bp in blueprints.values()), default=1)
    max_axles = max(max_axles, 1)

    wb = Workbook()
    wb.remove(wb.active)

    ws = wb.create_sheet(SHEET_BLUEPRINTS)
    ws.append(_blueprint_headers(max_axles))
    for name in names:
        ws.append([name] + _blueprint_row_values(blueprints[name], max_axles))
    _autosize(ws)

    ws = wb.create_sheet(SHEET_EXTERNALS)
    ws.append([_NAME_COL] + [h for h, _, _ in EXTERNALS_FIELDS])
    for name in names:
        ws.append([name] + _externals_row_values(blueprints[name]))
    _autosize(ws)

    ws = wb.create_sheet(SHEET_INTERNALS)
    ws.append([_NAME_COL] + [h for h, _, _ in INTERNALS_FIELDS])
    for name in names:
        ws.append([name] + _internals_row_values(blueprints[name]))
    _autosize(ws)

    wb.save(path)
    return {"path": Path(path), "written": names, "skipped": skipped}


# ── Keep-in-sync-on-save (no timestamps needed) ──────────────────────────

def _find_row_index(ws, name: str) -> int | None:
    """1-based row number of `name` in column A, or None if absent."""
    for row in ws.iter_rows(min_row=2, max_col=1):
        if row[0].value == name:
            return row[0].row
    return None


def _upsert_row(ws, name: str, values: list) -> None:
    """Overwrites the existing row for `name` (column A match), or appends
    a new one. `values` excludes the leading Vehicle-name column. If
    `values` is LONGER than the sheet's existing column count (e.g. this
    vehicle now has more axles than the sheet's widest row did at export
    time), extra columns are written past the current header — Excel will
    just show them without a header label; re-running a full Open in Excel
    export cleans this up properly with correct headers."""
    row_idx = _find_row_index(ws, name)
    if row_idx is None:
        ws.append([name] + values)
    else:
        ws.cell(row=row_idx, column=1, value=name)
        for col, v in enumerate(values, start=2):
            ws.cell(row=row_idx, column=col, value=v)


def upsert_vehicle(path: Path, name: str) -> bool:
    """Writes ONE vehicle's current blueprint into every sheet of an
    ALREADY-EXPORTED workbook, called automatically from `VehicleBinding.
    save()`/`save_as()` so an in-app Save immediately keeps Excel current —
    no "latest wins"/timestamp logic needed, since the app always pushes
    its own changes out the moment they happen. Returns False (a silent
    no-op) if `path` doesn't exist yet — this only maintains an existing
    export, it doesn't create one (use Open in Excel / `export_workbook`
    for that)."""
    path = Path(path)
    if not path.exists():
        return False
    if name not in _eligible_names():
        return False   # pedestrian/articulated — out of scope for this sync, same as export/import

    bp = bp_store.load(name)
    wb = load_workbook(path)
    missing_sheets = [s for s in (SHEET_BLUEPRINTS, SHEET_EXTERNALS, SHEET_INTERNALS) if s not in wb.sheetnames]
    if missing_sheets:
        return False

    bp_ws = wb[SHEET_BLUEPRINTS]
    headers = [str(c.value) if c.value is not None else "" for c in next(bp_ws.iter_rows(max_row=1))]
    max_axles = max(_axle_group_count(headers), len(bp.get("axles", [])), 1)

    _upsert_row(bp_ws, name, _blueprint_row_values(bp, max_axles))
    _upsert_row(wb[SHEET_EXTERNALS], name, _externals_row_values(bp))
    _upsert_row(wb[SHEET_INTERNALS], name, _internals_row_values(bp))

    wb.save(path)
    return True


# ── Import ────────────────────────────────────────────────────────────────

def _sheet_rows(ws) -> dict[str, dict[str, object]]:
    """{vehicle_name: {header: cell_value}} for one sheet, first column as
    the row key."""
    rows = list(ws.iter_rows(values_only=True))
    if not rows:
        return {}
    header = [str(h) if h is not None else "" for h in rows[0]]
    out = {}
    for r in rows[1:]:
        if r[0] is None or str(r[0]).strip() == "":
            continue
        name = str(r[0]).strip()
        out[name] = {header[i]: r[i] for i in range(1, len(header))}
    return out


def _axle_group_count(headers) -> int:
    n = 0
    for h in headers:
        m = re.match(r"Axle (\d+): Wheel count", h)
        if m:
            n = max(n, int(m.group(1)))
    return n


def _apply_fields(bp: dict, row: dict, fields: list) -> None:
    """Applies one sheet row's (header, path, kind) fields onto `bp`. A
    blank cell + no existing value means "leave this key absent," not "set
    it to null": some fields (e.g. the legacy front/rear_windshield_frame_h/
    _v fallback in geometry.py) rely on dict.get(key, fallback) only
    kicking in when the key is truly ABSENT — an explicitly stored null
    short-circuits that fallback to None, which is a real bug this guard
    prevents (caught via an actual round-trip + rebuild test, not just a
    compile check). color_opt is exempt: None IS its genuine "inherit body
    color" value."""
    for header, field_path, kind in fields:
        current = _get_path(bp, field_path) if _has_path(bp, field_path) else None
        value = _from_cell(row.get(header), kind, default=current)
        if value is None and kind != "color_opt":
            continue
        _set_path(bp, field_path, value)


def _reconstruct_axles(brow: dict, max_axles: int, width: float) -> list:
    """Rebuilds the `axles` list from one BLUEPRINTS row. If "Axle
    Configuration" names a known `blueprint.AXLE_CONFIGS` template, that
    template supplies wheel_count/steer/driven (steer=first axle, driven=
    every other — the app's own, only convention for generating axles);
    otherwise each axle's own "Wheel count" cell is the source of truth
    (steer/driven derived the same positional way). Either way, each
    axle's Y frac / Lateral offset cells — if present — OVERRIDE whatever
    the template default was, matching the app's real editing model (pick
    a configuration, then fine-tune position per axle)."""
    config = brow.get("Axle Configuration")
    config = str(config).strip() if config else ""
    if config in bp_store.AXLE_CONFIGS:
        axles = bp_store.default_axles_for_config(config, width)
    else:
        axles = []
        for i in range(1, max_axles + 1):
            wc = _from_cell(brow.get(f"Axle {i}: Wheel count (1/2/4)"), "int", default=None)
            if wc is None:
                continue
            axles.append({
                "y_frac": 0.5, "wheel_count": wc, "lateral_offset": 0.0,
                "steer": len(axles) == 0, "driven": len(axles) != 0,
            })

    for i, axle in enumerate(axles, start=1):
        y = _from_cell(brow.get(f"Axle {i}: Y frac (0=front..1=rear)"), "float", default=None)
        if y is not None:
            axle["y_frac"] = y
        lat = _from_cell(brow.get(f"Axle {i}: Lateral offset (m)"), "float", default=None)
        if lat is not None:
            axle["lateral_offset"] = lat
    return axles


def import_workbook(path: Path) -> dict:
    """Reads the 3-sheet workbook and writes each row via `blueprint.save()`.
    Returns a summary dict: {"written": [names], "skipped": [(name, reason)]}."""
    wb = load_workbook(path, data_only=True)
    missing_sheets = [s for s in (SHEET_BLUEPRINTS, SHEET_EXTERNALS, SHEET_INTERNALS) if s not in wb.sheetnames]
    if missing_sheets:
        raise ValueError(f"{path} is missing required sheet(s): {', '.join(missing_sheets)}")

    blueprints_ws = wb[SHEET_BLUEPRINTS]
    externals_ws = wb[SHEET_EXTERNALS]
    internals_ws = wb[SHEET_INTERNALS]
    blueprints_headers = [str(c.value) if c.value is not None else "" for c in next(blueprints_ws.iter_rows(max_row=1))]
    max_axles = _axle_group_count(blueprints_headers)

    blueprints_rows = _sheet_rows(blueprints_ws)
    externals_rows = _sheet_rows(externals_ws)
    internals_rows = _sheet_rows(internals_ws)

    all_names = sorted(set(blueprints_rows) | set(externals_rows) | set(internals_rows))
    written, skipped = [], []

    for name in all_names:
        missing_from = [s for s, rows in (
            (SHEET_BLUEPRINTS, blueprints_rows), (SHEET_EXTERNALS, externals_rows), (SHEET_INTERNALS, internals_rows),
        ) if name not in rows]
        if missing_from:
            skipped.append((name, f"missing from {', '.join(missing_from)}"))
            continue

        try:
            bp = bp_store.load(name)
        except Exception:
            bp = bp_store.blank_blueprint()
        bp = dict(bp)
        bp["body_template"] = dict(bp.get("body_template") or {})
        bp["suspension"] = dict(bp.get("suspension") or {})
        bp["powertrain"] = dict(bp.get("powertrain") or {})
        bp["dims"] = dict(bp.get("dims") or {})
        bp["vclass"] = "wheeled"

        _apply_fields(bp, internals_rows[name], INTERNALS_FIELDS)
        bp["axles"] = _reconstruct_axles(blueprints_rows[name], max_axles, bp["dims"]["width"])
        _apply_fields(bp, externals_rows[name], EXTERNALS_FIELDS)

        bp_store.save(name, bp)
        written.append(name)

    return {"written": written, "skipped": skipped}


# ── CLI ───────────────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_export = sub.add_parser("export", help="Write all wheeled-vclass blueprints to an Excel workbook.")
    p_export.add_argument("path", nargs="?", default=str(DEFAULT_PATH))

    p_import = sub.add_parser("import", help="Write an Excel workbook's rows back to data/vehicles/*.json.")
    p_import.add_argument("path", nargs="?", default=str(DEFAULT_PATH))

    args = parser.parse_args()
    path = Path(args.path)

    if args.cmd == "export":
        result = export_workbook(path)
        print(f"Wrote {len(result['written'])} vehicles to {result['path']}")
        print(f"  Sheets: {SHEET_BLUEPRINTS}, {SHEET_EXTERNALS}, {SHEET_INTERNALS}")
        if result["skipped"]:
            print(f"  Skipped (not a flat wheeled+body_template blueprint, different schema): {', '.join(result['skipped'])}")
    elif args.cmd == "import":
        if not path.exists():
            print(f"Error: {path} does not exist.", file=sys.stderr)
            sys.exit(1)
        result = import_workbook(path)
        print(f"Imported {len(result['written'])} vehicles from {path} into data/vehicles/*.json:")
        for n in result["written"]:
            print(f"  {n}")
        if result["skipped"]:
            print("Skipped rows:")
            for n, reason in result["skipped"]:
                print(f"  {n}: {reason}")
        print("\nNote: this writes SAVED overrides only (data/vehicles/<name>.json) — it")
        print("never edits sim/vehicles/blueprint.py's built-in PRESETS. A saved file")
        print("shadows a built-in preset of the same name (same precedence the GUI's")
        print("own Save button uses); to fully revert to a built-in, delete its")
        print("data/vehicles/<name>.json (or use the BLUEPRINT panel's Delete button).")


if __name__ == "__main__":
    main()
