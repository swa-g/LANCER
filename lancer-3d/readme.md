# lancer-3d

A PyQt6 + Panda3D/Bullet vehicle-physics simulation and design tool: build a parametric vehicle (body shape, suspension, EV-style powertrain, brakes, steering) in the BLUEPRINT/EXTERNALS/INTERNALS panels, spawn it into a live 3D world, and drive it with keyboard, on-screen pedal/steering sliders, or edit its parameters in real time.

## Setup

```bash
pip install -r requirements.txt
python main.py
```

## Structure

- `main.py` — application entry point.
- `gui/` — PyQt6 UI (tabs, viewport, config panels).
- `sim/` — Qt-free physics/vehicle/world simulation core (Panda3D + Bullet), safe to drive headless.
- `config/application.json` — theme/UI configuration.
- `assets/` — icon assets used by the UI.
- `data/vehicles/` — vehicle blueprint presets (JSON).
- `tools/vehicle_data_sync.py` — Excel export/import for bulk-editing vehicle data.
