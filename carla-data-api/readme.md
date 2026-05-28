# carla-data-api

A CARLA-based data collection pipeline that captures synchronized multi-modal sensor data from an ego vehicle (EV) driving through a simulated urban environment under various weather conditions.

## Overview

The script spawns a Dodge Charger 2020 as the ego vehicle, attaches a suite of sensors to its roof, populates the map with realistic NPC traffic and pedestrians, and records composite sensor grid images at configurable intervals as the EV follows a fixed route. The process repeats for each weather preset, producing a structured dataset organized by weather condition.

### Output

Each captured frame is saved as a single PNG image (`960 × 960 px`) containing a 4-row × 3-column grid:

| Row | Sensor | Left (−120°) | Front (0°) | Right (+120°) |
|-----|--------|:---:|:---:|:---:|
| 0 | RGB | ✓ | ✓ | ✓ |
| 1 | Depth (log) | ✓ | ✓ | ✓ |
| 2 | Semantic segmentation | ✓ | ✓ | ✓ |
| 3 | LiDAR projection | ← spans all three columns (960 px wide) → |

Each cell is 240 × 320 px. The LiDAR row is a horizontally concatenated projection of the single roof-mounted LiDAR cloud onto each camera plane.

Frames are saved to:
```
dataset/
└── <weather_preset_name>/
    ├── frame_0.png
    ├── frame_1.png
    └── ...
```

---

## Requirements

### Software

| Requirement | Version |
|---|---|
| CARLA Simulator | 0.9.14+ (server must be running) |
| Python | 3.8+ |
| carla (Python API) | Matching your CARLA server version |
| numpy | — |
| opencv-python (`cv2`) | — |
| scikit-image (`skimage`) | — |

### Install Python dependencies

```bash
pip install numpy opencv-python scikit-image
```

The `carla` Python package must be installed separately from your CARLA installation. Refer to the [CARLA documentation](https://carla.readthedocs.io/en/latest/start_quickstart/) for instructions.

---

## Files

| File | Description |
|---|---|
| `collect_data.py` | Main data collection script |
| `WEATHER_PRESETS.csv` | Named weather configurations (e.g. `clearday`, `heavyfog`, `wetroad`) |
| `VEHICLE_PROBABILITIES.csv` | NPC vehicle blueprint IDs, categories, and spawn probabilities |

---

## Usage

### 1. Start the CARLA server

```bash
./CarlaUE4.sh          # Linux
CarlaUE4.exe           # Windows
```

The server must be listening on `localhost:2000` (default port).

### 2. Run the script

```bash
cd carla-data-api
python collect_data.py
```

This runs `generate_dataset(max_images_per_weather=2, interval=20)`, collecting **2 frames** per weather preset with **20 simulation ticks (~2 s)** between captures, for the first **6** weather presets in `WEATHER_PRESETS.csv`.

### 3. Customise collection parameters

Call `generate_dataset` directly with different arguments:

```python
# In collect_data.py, or from a separate script:
from collect_data import generate_dataset

generate_dataset(
    max_images_per_weather=10,   # Up to 10 frames per weather condition
    interval=10                  # 10 ticks (~1 s) between captures
)
```

Or call `run_simulation` for a single weather condition:

```python
import carla
from collect_data import Simulation, run_simulation

client = carla.Client('localhost', 2000)
client.set_timeout(30.0)
sim = Simulation(client)

run_simulation(
    sim=sim,
    weather={'sun_altitude_angle': 60.0, 'cloudiness': 20.0, ...},
    max_images=5,
    interval=15,
    save_path_prefix='my_dataset/clearday/frame'
)
```

---

## Configuration

### Weather presets (`WEATHER_PRESETS.csv`)

Each row defines a named weather condition. The columns map directly to CARLA's `WeatherParameters` attributes:

| Column | Description |
|---|---|
| `name` | Preset identifier used as the output directory name |
| `cloudiness` | 0–100; sky cloud coverage |
| `fog_density` | 0–100; fog thickness |
| `fog_distance` | Distance at which fog starts (metres) |
| `fog_falloff` | Fog density falloff with altitude |
| `wetness` | 0–100; road surface wetness |
| `precipitation_deposits` | 0–100; water puddles on road |
| `precipitation` | 0–100; rainfall intensity |
| `wind_intensity` | 0–100 |
| `sun_altitude_angle` | −90° (below horizon) to 90° (zenith) |
| `sun_azimuth_angle` | 0–360° |
| `dust_storm` | 0–100 |
| `scattering_intensity` | Mie + Rayleigh combined intensity |
| `rayleigh_scattering_scale` | Blue-sky scattering coefficient |
| `mie_scattering_scale` | Haze/fog scattering coefficient |

### Vehicle probabilities (`VEHICLE_PROBABILITIES.csv`)

Controls the NPC traffic composition. Columns:

| Column | Description |
|---|---|
| `blueprint_id` | CARLA blueprint identifier (e.g. `vehicle.nissan.micra`) |
| `category` | `2W` (two-wheelers), `4WP` (passenger), `4WU` (utility), `4WS` (sports) |
| `category_probability` | Fractional share of that model within its category (must sum to ≤ 1 per category) |

The global category mix is fixed in `Simulation.__init__`:

| Category | Share |
|---|---|
| `2W` | 30 % |
| `4WP` | 50 % |
| `4WU` | 12 % |
| `4WS` | 8 % |

### EV route

The ego vehicle follows a fixed sequence of map spawn-point indices defined in `Simulation.get_spawn_points_and_drive_indices`. To change the route, edit the `drive_indices` list in that method.

---

## Notes

- The script runs in **synchronous mode** at a fixed 10 Hz (0.1 s/tick). This requires the CARLA server to also support synchronous mode.
- The Traffic Manager is bound to port **8000**. Ensure this port is free before running.
- Collection stops early for a given weather run if the EV reaches within 5 m of the penultimate route waypoint.
- Up to **200 pedestrians** are spawned per run. Walkers that reach their destination are automatically re-routed; walkers that die are replaced.

---

## Disclaimer

This is part of the postdoctoral project **LANCER** — *Learning Autonomous Navigation in Complex Environment using Reinforcement*.

**Fellow:** Dr. Swarnendu Ghosh, University of Ljubljana

This project is co-funded by the European Union's Horizon Europe research and innovation program under the Marie Sklodowska-Curie COFUND Postdoctoral Programme grant agreement No. 101081355 – SMASH and by the Republic of Slovenia and the European Union from the European Regional Development Fund.

> Views and opinions expressed are those of the author(s) only and do not necessarily reflect those of the European Union or European Research Executive Agency. Neither the European Union nor the granting authority can be held responsible for them.
