"""
collect_data.py
===============
Carla simulation data collection pipeline for the LANCER project.

This module sets up a CARLA simulation environment and collects synchronized
multi-modal sensor data from an ego vehicle (EV) under varying weather conditions.
The output is a dataset of composite sensor grid images, each containing RGB,
depth, semantic segmentation, and projected LiDAR views from three camera angles.

Workflow
--------
1. A ``WeatherIterator`` cycles through presets defined in WEATHER_PRESETS.csv.
2. For each weather condition, ``run_simulation`` resets the world, spawns NPC
   vehicles and pedestrians, and attaches sensors to the EV.
3. ``collect_data`` drives the EV along a fixed route and saves a sensor grid
   image at regular tick intervals.
4. All frames for a given weather preset are stored in ``dataset/<preset_name>/``.

Dependencies
------------
- CARLA Python API (``carla``)
- NumPy, OpenCV (``cv2``), scikit-image (``skimage``)
- WEATHER_PRESETS.csv  — weather parameter configurations
- VEHICLE_PROBABILITIES.csv — NPC vehicle spawn distribution

Disclaimer
----------
This is part of the postdoctoral project LANCER — Learning Autonomous Navigation
in Complex Environment using Reinforcement.

Fellow: Dr. Swarnendu Ghosh, University of Ljubljana

This project is co-funded by the European Union's Horizon Europe research and
innovation program under the Marie Sklodowska-Curie COFUND Postdoctoral Programme
grant agreement No. 101081355 – SMASH and by the Republic of Slovenia and the
European Union from the European Regional Development Fund.

Views and opinions expressed are those of the author(s) only and do not
necessarily reflect those of the European Union or European Research Executive
Agency. Neither the European Union nor the granting authority can be held
responsible for them.
"""

import csv, random, carla, os, time
import numpy as np
from queue import Queue
import cv2
import skimage.io

class WeatherIterator:
    """
    Iterator over weather presets loaded from a CSV file.

    Each row in the CSV represents a named weather configuration. Numeric
    fields (all columns except ``name``) are cast to ``float`` so they can
    be passed directly to ``carla.WeatherParameters``.

    Parameters
    ----------
    weather_presets_path : str
        Path to a CSV file with columns: name, cloudiness, fog_density,
        fog_distance, fog_falloff, wetness, precipitation_deposits,
        precipitation, wind_intensity, sun_altitude_angle,
        sun_azimuth_angle, dust_storm, scattering_intensity,
        rayleigh_scattering_scale, mie_scattering_scale.
    """

    def __init__(self, weather_presets_path):
        with open(weather_presets_path) as csvfile:
            self.weather_presets = list(csv.DictReader(csvfile))
        # Convert all numeric fields to float; keep 'name' as a string.
        for i in range(len(self.weather_presets)):
            for key in self.weather_presets[i].keys():
                if key != 'name':
                    self.weather_presets[i][key] = float(self.weather_presets[i][key])
        self.index = 0
    
    def __iter__(self):
        return self
    
    def __next__(self):
        """Return the next weather preset dict and advance the internal index."""
        if self.index >= len(self.weather_presets):
            raise StopIteration
        weather_preset = self.weather_presets[self.index]
        self.index += 1
        return weather_preset
    
class EV:
    """
    Ego Vehicle (EV) wrapper.

    Manages the lifecycle of the player-controlled vehicle: spawning,
    autopilot path setup, sensor attachment, raw data processing, and
    saving composite sensor grid images to disk.

    Parameters
    ----------
    blueprint : carla.ActorBlueprint
        Blueprint of the vehicle to spawn (a Dodge Charger 2020 by default).
    spawn_point : carla.Transform
        Initial transform used when the actor is first placed in the world.
    """

    def __init__(self, blueprint, spawn_point):
        self.blueprint = blueprint
        self.spawn_point = spawn_point
        # The CARLA actor handle; set after a successful spawn.
        self.actor = None
    
    def spawn(self, simulation):
        """
        Attempt to spawn the EV at ``self.spawn_point``.

        Uses ``try_spawn_actor`` so the call is non-fatal if the point is
        occupied. ``self.actor`` will be ``None`` if spawning fails.
        """
        self.actor = simulation.world.try_spawn_actor(self.blueprint, self.spawn_point)

    def initialize_autopilot(self, simulation, enabled=True):
        """
        Teleport the EV to the route start and hand control to the Traffic Manager.

        The EV follows the ordered list of spawn-point indices stored in
        ``simulation.drive_indices``.  Lane-change behaviour is disabled so the
        vehicle stays in its lane throughout the data-collection run.

        Parameters
        ----------
        simulation : Simulation
            The active simulation context that owns the CARLA client and world.
        enabled : bool, optional
            Kept for API symmetry; autopilot is always enabled here (default True).
        """
        nav_points = simulation.world.get_map().get_spawn_points()
        starting_location = nav_points[simulation.drive_indices[0]].location
        starting_rotation = nav_points[simulation.drive_indices[0]].rotation    
        starting_position = carla.Transform(starting_location, starting_rotation)
        # Teleport the actor to the exact route start before enabling autopilot.
        self.actor.set_transform(starting_position)
        # Build an ordered list of waypoint locations that the TM will follow.
        self.drive_coordinates = [nav_points[i].location for i in simulation.drive_indices]
        tm = simulation.client.get_trafficmanager(8000)
        tm.set_path(self.actor, self.drive_coordinates)
        # Disable all lane-change behaviour to keep the EV on its planned path.
        tm.auto_lane_change(self.actor, False)
        tm.random_left_lanechange_percentage(self.actor, 0)
        tm.random_right_lanechange_percentage(self.actor, 0)
        tm.vehicle_lane_offset(self.actor, 0)
        tm.distance_to_leading_vehicle(self.actor, 1.0)
        self.actor.set_autopilot(True, tm.get_port())
    
    def setup_sensors(self, simulation):
        """
        Create and attach all sensors to the EV roof.

        Sensor layout
        -------------
        - **LiDAR** (single): 64-channel ray-cast, 100 m range, 500 k pts/s,
          mounted on the vehicle roof facing forward.
        - **RGB cameras** (×3): 1280×960 with post-processing, downsampled to
          320×240 during processing; one per ``view_angles`` yaw.
        - **Depth cameras** (×3): 320×240, 120° FoV, log-depth output.
        - **Semantic segmentation cameras** (×3): 320×240, 120° FoV.

        All sensors share the same vertical mount position (roof + 1 m) and
        push their data into ``self.sensor_queue`` tagged with
        ``(data, sensor_type, angle_str)``.

        Parameters
        ----------
        simulation : Simulation
            Active simulation context used to access the CARLA world and
            blueprint library.
        """
        # Three horizontal yaw angles: left, forward, right.
        self.view_angles = [-120, 0, 120]

        # --- LiDAR blueprint configuration ---
        lidar_bp = simulation.world.get_blueprint_library().find('sensor.lidar.ray_cast')
        lidar_bp.set_attribute('range', '100.0')
        lidar_bp.set_attribute('channels', '64')
        lidar_bp.set_attribute('points_per_second', '500000')
        lidar_bp.set_attribute('rotation_frequency', '10.0')
        lidar_bp.set_attribute('upper_fov', '20.0')
        lidar_bp.set_attribute('lower_fov', '-20.0')

        # --- RGB camera blueprint configuration ---
        # Captured at 4× resolution and downsampled to reduce aliasing.
        rgb_bp = simulation.world.get_blueprint_library().find('sensor.camera.rgb')
        rgb_bp.set_attribute('chromatic_aberration_intensity', '0.1')
        rgb_bp.set_attribute('lens_flare_intensity', '1.0')
        rgb_bp.set_attribute('enable_postprocess_effects', 'True')
        rgb_bp.set_attribute('gamma', '2.2')
        rgb_bp.set_attribute('iso', '100')
        rgb_bp.set_attribute('shutter_speed', '200')
        rgb_bp.set_attribute('motion_blur_intensity', '0.1')
        rgb_bp.set_attribute('image_size_x', str(4*320))
        rgb_bp.set_attribute('image_size_y', str(4*240))
        rgb_bp.set_attribute('fov', '120')
        
        # --- Depth camera blueprint configuration ---
        depth_bp = simulation.world.get_blueprint_library().find('sensor.camera.depth')
        depth_bp.set_attribute('image_size_x', '320')
        depth_bp.set_attribute('image_size_y', '240')
        depth_bp.set_attribute('fov', '120')

        # --- Semantic segmentation camera blueprint configuration ---
        semantic_bp = simulation.world.get_blueprint_library().find('sensor.camera.semantic_segmentation')
        semantic_bp.set_attribute('image_size_x', '320')
        semantic_bp.set_attribute('image_size_y', '240')
        semantic_bp.set_attribute('fov', '120')

        self.sensors = {}        # Dict keyed by (sensor_type, angle_str) -> CARLA actor.
        self.sensor_queue = Queue()  # Thread-safe queue for incoming sensor frames.

        # Mount point: directly above the vehicle bounding box with 1 m clearance.
        bbox = self.actor.bounding_box
        transform = carla.Transform(carla.Location(z=2*bbox.extent.z+1), carla.Rotation(0, 0, 0))
        self.sensors[('lidar', '0')] = simulation.world.spawn_actor(lidar_bp, transform, attach_to=self.actor)
        self.sensors[('lidar', '0')].listen(lambda data: self.sensor_queue.put((data, 'lidar', '0')))

        # Spawn one set of RGB / depth / semantic cameras per horizontal angle.
        for i, angle in enumerate(self.view_angles):
            transform = carla.Transform(carla.Location(z=2*bbox.extent.z+1), carla.Rotation(yaw=angle))
            self.sensors[('rgb', str(angle))] = simulation.world.spawn_actor(rgb_bp, transform, attach_to=self.actor)
            # Default argument captures the loop variable so each callback stores the correct angle.
            self.sensors[('rgb', str(angle))].listen(lambda data, a=angle: self.sensor_queue.put((data, 'rgb', str(a))))
            self.sensors[('depth', str(angle))] = simulation.world.spawn_actor(depth_bp, transform, attach_to=self.actor)
            self.sensors[('depth', str(angle))].listen(lambda data, a=angle: self.sensor_queue.put((data, 'depth', str(a))))
            self.sensors[('semantic', str(angle))] = simulation.world.spawn_actor(semantic_bp, transform, attach_to=self.actor)
            self.sensors[('semantic', str(angle))].listen(lambda data, a=angle: self.sensor_queue.put((data, 'semantic', str(a))))

    def process_frame(self, data, type):
        """
        Convert raw CARLA sensor data into an 8-bit BGR image (240×320×3).

        LiDAR processing
        ~~~~~~~~~~~~~~~~
        The raw XYZ point cloud is projected onto three virtual camera planes
        (one per ``view_angles`` yaw) using a pinhole camera model derived from
        the 120° FoV of the depth/semantic cameras.  Point brightness encodes
        distance logarithmically so that nearby points are bright and distant
        points are dark.  The three per-angle images are concatenated
        horizontally into a single 240×960 strip.

        Depth processing
        ~~~~~~~~~~~~~~~~
        CARLA's ``LogarithmicDepth`` colour converter is applied in-place
        before extracting the RGB channels.

        Semantic segmentation processing
        ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
        The Red channel of the raw BGRA image stores the semantic class label;
        colour-coding is handled by CARLA (CityScapes palette).

        RGB processing
        ~~~~~~~~~~~~~~
        The 4× oversampled image is resized to 320×240 using area interpolation.

        Parameters
        ----------
        data : carla.SensorData
            Raw sensor frame from the CARLA callback.
        type : str
            One of ``'lidar'``, ``'depth'``, ``'semantic'``, ``'rgb'``.

        Returns
        -------
        numpy.ndarray
            Processed image array.  Shape is (240, 960, 3) for LiDAR
            (three views side-by-side) and (240, 320, 3) for all camera types.
        """
        if type == 'lidar':
            raw_points = np.frombuffer(data.raw_data, dtype=np.float32).reshape(-1, 4)[:, :3]
            lidar_img = np.zeros((3, 240, 320, 3), dtype=np.uint8)
            # Focal length derived from the shared 120° FoV of depth / semantic cameras.
            f = 320 / (2.0 * np.tan(np.deg2rad(120) / 2.0))
            K = np.array([[f, 0, 320/2], [0, f, 240/2], [0, 0, 1]])

            for i, v in enumerate(self.view_angles):
                # Rotate all points into the frame of camera i (negative yaw = reverse rotation).
                yaw_reversed = np.deg2rad(-v)
                cos_y, sin_y = np.cos(yaw_reversed), np.sin(yaw_reversed)
                
                # Apply 2-D yaw rotation in the horizontal (XY) plane.
                points = np.zeros_like(raw_points)
                points[:, 0] = raw_points[:, 0] * cos_y - raw_points[:, 1] * sin_y
                points[:, 1] = raw_points[:, 0] * sin_y + raw_points[:, 1] * cos_y
                points[:, 2] = raw_points[:, 2]

                # Convert from CARLA (X-forward, Y-right, Z-up) to camera
                # coordinates (X-right, Y-down, Z-forward).
                points_cam = np.zeros_like(points)
                points_cam[:, 0] = points[:, 1]    # right
                points_cam[:, 1] = -points[:, 2]   # down  (flip Z)
                points_cam[:, 2] = points[:, 0]    # forward

                # Discard points behind the camera plane.
                points_cam = points_cam[points_cam[:, 2] > 0.1]

                if points_cam.size > 0:
                    # Perspective projection: divide by depth (Z) to get pixel coords.
                    points_2d = np.dot(K, points_cam.T).T
                    u = (points_2d[:, 0] / points_2d[:, 2]).astype(np.int32)
                    v_coords = (points_2d[:, 1] / points_2d[:, 2]).astype(np.int32)

                    # Keep only points that fall within the image bounds.
                    valid_mask = (u >= 0) & (u < 320) & (v_coords >= 0) & (v_coords < 240)
                    u, v_coords = u[valid_mask], v_coords[valid_mask]
                    
                    # Encode distance as inverted log-normalised brightness
                    # (bright = close, dark = far).
                    dist = points_cam[valid_mask, 2]
                    max_dist = 100.0 
                    ratio_log = np.log1p(dist) / np.log1p(max_dist)
                        
                    intensity = (255 - (ratio_log * 255)).astype(np.uint8)
                    point_colors = np.stack([intensity, intensity, intensity], axis=-1)
                    lidar_img[i, v_coords, u] = point_colors

            # Concatenate the three per-angle LiDAR images side-by-side.
            output = np.concatenate([lidar_img[0], lidar_img[1], lidar_img[2]], axis=1)
            return output
        if type == 'semantic':
            # CARLA stores semantic labels as colour-coded BGRA; reorder to BGR for OpenCV.
            img = np.array(data.raw_data).reshape((240, 320, 4))[:, :, [2, 1, 0]]
            return img  
        if type == 'depth':
            # Apply CARLA's built-in log-depth colour converter before extracting RGB.
            data.convert(carla.ColorConverter.LogarithmicDepth)
            img = np.array(data.raw_data).reshape((240, 320, 4))[:, :, [0, 1, 2]]
            return img
        if type == 'rgb':
            # The RGB camera was set to 4× resolution; downsample with area interpolation
            # to suppress aliasing before writing to the output grid.
            img = np.array(data.raw_data).reshape((240*4, 320*4, 4))[:, :, [2, 1, 0]]
            img = cv2.resize(img, (320, 240), interpolation=cv2.INTER_AREA) 
            return img

    def save_sensor_grid(self, save_file_path, sensors = ['rgb', 'depth', 'semantic', 'lidar']):
        """
        Drain the sensor queue and save a composite grid image to disk.

        Grid layout (rows × columns)
        ----------------------------
        ::

            Row 0 (RGB)      | left  | front | right |
            Row 1 (Depth)    | left  | front | right |
            Row 2 (Semantic) | left  | front | right |
            Row 3 (LiDAR)    |  left view | front | right view  |

        Each cell is 240×320 pixels; the full grid is 960×960 pixels.

        Parameters
        ----------
        save_file_path : str
            Destination file path (PNG recommended).
        sensors : list of str, optional
            Ordered list of sensor types to include.  The last entry is
            expected to be ``'lidar'``, which spans the full row width.
        """
        # Pre-allocate a blank canvas: 4 sensor rows × 3 camera columns.
        sensor_array = np.zeros((240*len(sensors), 320*len(self.view_angles), 3), dtype=np.uint8) 
        self.sensor_responses = {}
        # Drain every item currently in the queue into a lookup dict.
        for _ in range(self.sensor_queue.qsize()):
            data, sensor, angle = self.sensor_queue.get()
            self.sensor_responses[(sensor, angle)] = data
        # Fill rows 0–2 with the three camera sensor types (one column per angle).
        for i,sensor in enumerate(sensors[:-1]):
            for j, angle in enumerate(self.view_angles):
                sensor_data = self.sensor_responses[(sensor, str(angle))]
                sensor_array[i*240:(i+1)*240, j*320:(j+1)*320] = self.process_frame(sensor_data, type=sensor)
        # Fill row 3 with the LiDAR panoramic strip (spans all three columns = 960 px wide).
        sensor_array[3*240:4*240, :, :] = self.process_frame(self.sensor_responses[('lidar', '0')], type='lidar')
        skimage.io.imsave(save_file_path, sensor_array)

class NPCWalker:
    """
    Non-Player Character (NPC) pedestrian wrapper.

    Encapsulates a CARLA walker actor and its AI controller.  Walkers are
    assigned randomised routes and speeds and re-routed whenever they reach
    their destination.

    Parameters
    ----------
    walker_bp : carla.ActorBlueprint
        Blueprint of the pedestrian model to use.
    """

    def __init__(self, walker_bp):
        self.walker_bp = walker_bp
        self.source = None        # Current spawn / last-known location.
        self.destination = None   # Current navigation target.
        self.mode = 'walking'     # 'walking' or 'running'.
        self.speed = 1.4          # Default walking speed in m/s.
        self.actor = None         # CARLA actor handle.
        self.controller = None    # Attached AI controller actor.

    def spawn_at_random_location(self, simulation):
        """
        Try up to 10 times to spawn the walker at a random navigation point.

        Returns
        -------
        bool
            ``True`` if spawning succeeded, ``False`` otherwise.
        """
        for _ in range(10):
            spawn_point = simulation.world.get_random_location_from_navigation()
            transform = carla.Transform(spawn_point, carla.Rotation())
            self.actor = simulation.world.try_spawn_actor(self.walker_bp, transform)
            if self.actor is not None:
                self.source = spawn_point
                return True
        return False
        
    def attach_controller(self, simulation):
        """
        Spawn and attach a ``controller.ai.walker`` to this pedestrian.

        Returns
        -------
        bool
            ``True`` if the controller was successfully attached.
        """
        controller_bp = simulation.world.get_blueprint_library().find('controller.ai.walker')
        self.controller = simulation.world.try_spawn_actor(
            controller_bp, 
            self.actor.get_transform(), 
            self.actor
        )
        if self.controller is not None:
            return True
        return False
    
    def assign_new_route(self, simulation):
        """
        Pick a new random navigation destination and update the AI controller.

        Also randomises the walker's speed via :meth:`set_random_speed`.

        Returns
        -------
        bool
            ``True`` if a new route was successfully assigned.
        """
        dest = simulation.world.get_random_location_from_navigation()
        if dest is None:
            print("NAV: no nav location available for new route")
            return False
        
        self.destination = dest
        self.set_random_speed()

        if self.controller is not None:
            try:
                self.controller.go_to_location(self.destination)
                self.controller.set_max_speed(self.speed)
                return True
            except Exception as e:
                print(f"Error updating existing route for walker: {e}")
                return False
                
        return True
        
    def set_random_speed(self):
        """
        Randomly assign a walking or running speed.

        There is a 10 % chance the pedestrian will run (3–5 m/s);
        otherwise a normal walking pace of 1.2–1.6 m/s is chosen.
        """
        if random.random() < 0.1:
            self.mode = 'running'
            self.speed = random.uniform(3.0, 5.0)
        else:
            self.mode = 'walking'
            self.speed = random.uniform(1.2, 1.6)

class Simulation:
    """
    Top-level simulation manager.

    Owns the CARLA client / world connection and orchestrates the lifecycle
    of all actors: the ego vehicle, NPC vehicles, and pedestrian walkers.

    NPC vehicle category mix
    ------------------------
    ===== ============= =============
    Code  Description   Spawn ratio
    ===== ============= =============
    2W    Two-wheelers  30 %
    4WP   Passenger     50 %
    4WU   Utility       12 %
    4WS   Sports        8 %
    ===== ============= =============

    Parameters
    ----------
    client : carla.Client
        A connected CARLA client instance.
    """

    def __init__(self, client):
        self.client = client
        self.world = self.client.get_world()
        # Desired proportion of each vehicle category in the NPC traffic mix.
        self.npc_category_ratios = {'2W': 0.30, '4WP': 0.50, '4WU': 0.12, '4WS': 0.08}
        self.npc_vehicles = []  # List of CARLA vehicle actor handles (not the EV).
        self.npc_walkers = []   # List of NPCWalker objects.
        self.ev = None          # EV instance; set by deploy_ev().
        self.synchronize(True)
        self.get_spawn_points_and_drive_indices()
        
    def reset_simulation(self):
        """
        Destroy all spawned actors and reset internal actor lists.

        Called at the beginning of each weather iteration to give the
        simulation a clean slate before re-populating the world.
        """
        self.destroy_all_actors()
        self.npc_vehicles = []
        self.npc_walkers = []
        self.ev = None

    def destroy_all_actors(self):
        """
        Stop all sensor streams and AI controllers, then batch-destroy every
        actor in the world in dependency order: sensors → controllers →
        walkers → vehicles.

        After destruction the world is briefly toggled out of synchronous mode
        to flush the CARLA network registry before re-enabling it, preventing
        stale actor references across simulation runs.
        """
        print("Stopping sensor streams and AI controllers...")
        sensors = list(self.world.get_actors().filter('sensor.*'))
        for s in sensors:
            try:
                s.stop()
            except Exception:
                pass

        controllers = list(self.world.get_actors().filter('controller.ai.walker'))
        for c in controllers:
            try:
                c.stop()
            except Exception:
                pass

        print("Destroying all components sequentially...")
        if sensors:
            try:
                self.client.apply_batch_sync([carla.command.DestroyActor(s) for s in sensors], True)
            except Exception:
                pass
        if controllers:
            try:
                self.client.apply_batch_sync([carla.command.DestroyActor(c) for c in controllers], True)
            except Exception:
                pass

        walkers = list(self.world.get_actors().filter('walker*'))
        if walkers:
            try:
                self.client.apply_batch_sync([carla.command.DestroyActor(w) for w in walkers], True)
            except Exception:
                pass

        vehicles = list(self.world.get_actors().filter('vehicle.*'))
        if vehicles:
            try:
                self.client.apply_batch_sync([carla.command.DestroyActor(v) for v in vehicles], True)
            except Exception:
                pass

        print("Flushing simulator network registry caches...")
        settings = self.world.get_settings()
        settings.synchronous_mode = False
        self.world.apply_settings(settings)
        
        for _ in range(50):
            self.world.wait_for_tick()
            
        settings.synchronous_mode = True
        settings.fixed_delta_seconds = 0.1
        self.world.apply_settings(settings)
        self.tick(10)
        print("Simulation cleanup completed and verified.")

    def get_spawn_points_and_drive_indices(self):
        """
        Compute the EV drive route and NPC spawn point pool.

        ``drive_indices`` is an ordered list of map spawn-point indices that
        defines the EV's path.  The first index is reserved as the EV's
        starting position and is therefore removed from the NPC pool to avoid
        overlap.
        """
        # Ordered sequence of map spawn-point indices forming the EV's route.
        self.drive_indices = [1, 55, 36, 23, 129, 30, 97, 59, 38, 34, 115, 60, 45, 77, 4, 138, 26, 106, 1]
        all_spawn_points = self.world.get_map().get_spawn_points()
        self.npc_spawn_points = all_spawn_points.copy()
        # Remove the EV's starting spawn point so no NPC overlaps with it.
        self.npc_spawn_points.pop(self.drive_indices[0])
        self.ev_spawn_point = all_spawn_points[self.drive_indices[0]]

    def synchronize(self, flag = True):
        """
        Toggle synchronous simulation mode on the world and Traffic Manager.

        In synchronous mode the simulation only advances when the client
        explicitly calls ``world.tick()``, ensuring deterministic data
        collection.  The fixed delta-time is set to 0.1 s (10 Hz).

        Parameters
        ----------
        flag : bool
            ``True`` to enable synchronous mode, ``False`` to disable it.
        """
        print(f"Setting synchronous mode to {flag}...")
        settings = self.world.get_settings()
        settings.synchronous_mode = flag
        settings.fixed_delta_seconds = 0.1 if flag else None
        self.world.apply_settings(settings)
        tm = self.client.get_trafficmanager(8000)
        tm.set_synchronous_mode(flag)
    
    def generate_vehicle_bp_list(self):
        """
        Build a flat list of vehicle blueprint IDs weighted by category and model.

        The total number of vehicles is bounded by the available NPC spawn
        points.  Each blueprint ID is repeated proportionally to:

            ``count = round(category_ratio × vehicle_probability × total_vehicles)``

        Returns
        -------
        list of str
            Blueprint IDs to spawn, with duplicates encoding relative frequency.
        """
        print("Generating NPC blueprints...")
        bp_list = []
        total_vehicles = len(self.npc_spawn_points)
        vcounts = {}
        with open('VEHICLE_PROBABILITIES.csv') as csvfile:
            vehicle_probs = list(csv.DictReader(csvfile))    
        for v in vehicle_probs:
            category_ratio = float(self.npc_category_ratios[v['category']])
            vehicle_probability = float(v['category_probability'])
            # Weight each model by its share within the category and the category's global ratio.
            vcounts[v['blueprint_id']] = round(category_ratio * vehicle_probability * total_vehicles)
        # Expand the count dict into a flat list for easy random sampling.
        for bp_id, count in vcounts.items():
            for _ in range(count):
                bp_list.append(bp_id)
        return bp_list
        
    def spawn_npc_vehicles(self, blueprints):
        """
        Spawn NPC vehicles using a batch command for efficiency.

        Blueprints and spawn points are shuffled to introduce variety across
        runs.  If the batch command fails, the method falls back to
        single-actor spawning.  After spawning, the world is ticked 10 times
        to let the physics engine settle before the actor list is queried.

        Parameters
        ----------
        blueprints : list of str
            Blueprint IDs as returned by :meth:`generate_vehicle_bp_list`.
        """
        print("Spawning NPCs...")
        self.get_spawn_points_and_drive_indices()
        random.shuffle(blueprints)
        random.shuffle(self.npc_spawn_points)
        num_vehicles = min(len(blueprints), len(self.npc_spawn_points))
        vspawn_batch = [carla.command.SpawnActor(self.world.get_blueprint_library().find(blueprints[i]), self.npc_spawn_points[i]) for i in range(num_vehicles)]
        try:
            self.client.apply_batch_sync(vspawn_batch, True)
        except Exception:
            # Fall back to sequential spawning if the batch command fails.
            for i in range(num_vehicles):
                try:
                    self.world.try_spawn_actor(self.world.get_blueprint_library().find(blueprints[i]), self.npc_spawn_points[i])
                except Exception:
                    pass
        self.tick(10)
        # Collect all vehicle actors, excluding the EV so it is not tracked as an NPC.
        v_actors = list(self.world.get_actors().filter('vehicle*'))
        for actor in v_actors:
            if self.ev and actor.id == self.ev.actor.id:
                continue
            self.npc_vehicles.append(actor)

    def init_npc_AI(self):
        """
        Configure Traffic Manager parameters for all spawned NPC vehicles.

        Each NPC receives slightly randomised lane offsets, speed differences,
        and lane-change probabilities to produce varied, realistic traffic
        behaviour.  Vehicles will not ignore other vehicles or walkers.
        """
        print("Initializing NPC AI...")
        tm = self.client.get_trafficmanager(8000)
        for npc in self.npc_vehicles:
            tm.auto_lane_change(npc, True)
            tm.distance_to_leading_vehicle(npc, 2.0)
            # Randomise lane-change rates to simulate human driving variance.
            tm.random_left_lanechange_percentage(npc, random.uniform(0.0, 2.0))
            tm.random_right_lanechange_percentage(npc, random.uniform(0.0, 2.0)) 
            tm.vehicle_lane_offset(npc, random.uniform(-0.5, 0.5))
            tm.vehicle_percentage_speed_difference(npc, random.uniform(-20, 20))
            tm.ignore_vehicles_percentage(npc, 0)
            tm.ignore_walkers_percentage(npc, 0)
            tm.keep_slow_lane_rule_percentage(npc, 0)

    def set_npc_autopilot(self, enabled=True):
        """
        Enable or disable Traffic Manager autopilot for all NPC vehicles.

        Parameters
        ----------
        enabled : bool
            ``True`` to activate autopilot, ``False`` to deactivate.
        """
        autopilot_batch = [carla.command.SetAutopilot(npc, enabled) for npc in self.npc_vehicles]
        try:
            self.client.apply_batch_sync(autopilot_batch, True)
        except Exception:
            pass
    
    def spawn_npc_walkers(self, num_walkers):
        """
        Spawn pedestrians using a two-phase batch approach.

        Phase 1 spawns all walker actors simultaneously.  Phase 2 attaches
        an AI controller to each successfully spawned walker and starts it
        walking towards a random navigation destination.

        Parameters
        ----------
        num_walkers : int
            Target number of pedestrians to add to the simulation.
        """
        print(f"Spawning {num_walkers} walkers...")
        walker_bps = list(self.world.get_blueprint_library().filter('walker*'))
        controller_bp = self.world.get_blueprint_library().find('controller.ai.walker')
        
        spawn_commands = []
        for _ in range(num_walkers):
            spawn_point = self.world.get_random_location_from_navigation()
            if spawn_point is None:
                continue
            walker_bp = random.choice(walker_bps)
            transform = carla.Transform(spawn_point, carla.Rotation())
            spawn_commands.append(carla.command.SpawnActor(walker_bp, transform))

        walker_results = self.client.apply_batch_sync(spawn_commands, True)
        
        controller_commands = []
        valid_walkers = []
        
        for i, result in enumerate(walker_results):
            if result.error:
                continue
            walker_id = result.actor_id
            walker_actor = self.world.get_actor(walker_id)
            
            walker_obj = NPCWalker(walker_bps[0])
            walker_obj.actor = walker_actor
            walker_obj.source = walker_actor.get_location()
            
            dest = self.world.get_random_location_from_navigation()
            if dest is not None:
                walker_obj.destination = dest
                walker_obj.set_random_speed()
                controller_commands.append(
                    carla.command.SpawnActor(controller_bp, carla.Transform(), walker_id)
                )
                valid_walkers.append(walker_obj)

        controller_results = self.client.apply_batch_sync(controller_commands, True)
        self.tick(5) 

        for i, result in enumerate(controller_results):
            if result.error:
                continue
            controller_id = result.actor_id
            controller_actor = self.world.get_actor(controller_id)
            
            walker_obj = valid_walkers[i]
            walker_obj.controller = controller_actor
            try:
                walker_obj.controller.start()
                walker_obj.controller.go_to_location(walker_obj.destination)
                walker_obj.controller.set_max_speed(walker_obj.speed)
                self.npc_walkers.append(walker_obj)
            except RuntimeError as e:
                print(f"Skipping unstable walker {walker_id}: {e}")

    def tick(self, num_ticks, check_walkers = False):
        """
        Advance the simulation by a fixed number of ticks.

        When ``check_walkers`` is ``True``, every 10 ticks the method:

        - Re-routes walkers that have reached their destination.
        - Replaces walkers that are no longer alive with a fresh pedestrian.

        Parameters
        ----------
        num_ticks : int
            Number of simulation steps to execute.
        check_walkers : bool, optional
            Whether to maintain the pedestrian population each tick (default False).
        """
        for _ in range(num_ticks):
            tick_no = self.world.tick()
            if check_walkers and tick_no % 10 == 0:
                dead_walkers = []
                for walker in self.npc_walkers:
                    if walker.actor.is_alive:
                        # Re-route walkers that have arrived at their destination.
                        if walker.actor.get_location().distance(walker.destination) < 2.0:
                            walker.assign_new_route(self)
                    else:
                        dead_walkers.append(walker)
                # Replace dead walkers one-for-one to maintain population size.
                for walker in dead_walkers:
                    self.npc_walkers.remove(walker)
                    self.spawn_npc_walkers(1)

    def update_weather(self, weather=None):
        """
        Apply a weather parameter dictionary to the CARLA world.

        Only keys that correspond to attributes of ``carla.WeatherParameters``
        are applied; unknown keys are silently ignored.

        Parameters
        ----------
        weather : dict or None, optional
            Mapping of weather parameter names to values.  If ``None``, a
            clear midday sky (sun altitude 90°, no precipitation or fog) is
            applied as a safe default.
        """
        if weather is None:
            # Default: clear day with neutral atmospheric scattering values.
            weather = { 'cloudiness': 0, 'fog_density': 0, 'fog_distance': 0, 'fog_falloff': 0, 'wetness': 0, 'precipitation_deposits': 0.0, 'precipitation': 0.0, 'wind_intensity': 0.0, 'sun_altitude_angle': 90.0, 'sun_azimuth_angle': 0.0, 'dust_storm': 0.0, 'rayleigh_scattering_intensity':0.033, 'mie_scattering_intensity': 0.001}
        current_weather = self.world.get_weather()
        for key, value in weather.items():
            if hasattr(current_weather, key):
                setattr(current_weather, key, value)
        self.world.set_weather(current_weather)

    def deploy_ev(self):
        """
        Instantiate the ego vehicle (Dodge Charger 2020) and spawn it in the world.

        The EV is always a Dodge Charger 2020 to maintain a consistent sensor
        mount height across all data-collection runs.
        """
        ev_bp = self.world.get_blueprint_library().filter('vehicle.dodge.charger_2020')[0]
        self.ev = EV(ev_bp, self.ev_spawn_point)
        self.ev.spawn(self)

def run_simulation(sim, weather=None, max_images = 5, interval=20, save_path_prefix='sensor_data'):
    """
    Execute a complete simulation run for a single weather condition.

    Orchestration order
    -------------------
    1. Reset all actors from the previous run.
    2. Apply the requested weather.
    3. Deploy and configure the EV (spawn + sensors).
    4. Generate, spawn, and configure NPC vehicles.
    5. Spawn 200 pedestrians.
    6. Warm-up the simulation (20 ticks) before enabling autopilots.
    7. Delegate data collection to :func:`collect_data`.

    Parameters
    ----------
    sim : Simulation
        Active simulation manager.
    weather : dict or None, optional
        Weather parameter dict (see :meth:`Simulation.update_weather`).
    max_images : int, optional
        Maximum number of sensor grid images to capture (default 5).
    interval : int, optional
        Number of simulation ticks between consecutive captures (default 20).
    save_path_prefix : str, optional
        File path prefix for output images, e.g. ``'dataset/clearday/frame'``.
    """
    sim.reset_simulation()
    sim.update_weather(weather)
    sim.deploy_ev()
    sim.ev.setup_sensors(sim)
    bps = sim.generate_vehicle_bp_list()
    sim.spawn_npc_vehicles(bps)
    sim.init_npc_AI()
    sim.spawn_npc_walkers(200)
    # Warm-up ticks allow physics and AI to stabilise before data collection.
    sim.tick(20)
    sim.ev.initialize_autopilot(sim)
    sim.set_npc_autopilot(True)
    collect_data(sim, max_images=max_images, interval=interval, save_path_prefix=save_path_prefix)

def collect_data(sim, max_images, interval, save_path_prefix):
    """
    Drive the EV along its route and capture sensor grid images at regular intervals.

    The sensor queue is cleared before each capture tick to ensure only the
    freshest sensor frame is saved.  Collection terminates early if the EV
    reaches the penultimate waypoint of its route (within 5 m).

    Parameters
    ----------
    sim : Simulation
        Active simulation manager.
    max_images : int
        Upper limit on the number of frames to capture.
    interval : int
        Ticks to advance between each capture.
    save_path_prefix : str
        File path prefix; images are saved as ``<prefix>_0.png``,
        ``<prefix>_1.png``, …
    """
    # Discard any stale frames accumulated during the warm-up phase.
    sim.ev.sensor_queue.queue.clear()
    for i in range(max_images):
        sim.tick(interval, check_walkers=True)
        # Clear buffered frames, then tick once to get a fresh synchronised snapshot.
        sim.ev.sensor_queue.queue.clear()  
        sim.tick(1, check_walkers=True)  
        sim.ev.save_sensor_grid(f'{save_path_prefix}_{i}.png')
        ev_location = sim.ev.actor.get_location()
        # Stop early if the EV has nearly completed the route.
        if ev_location.distance(sim.ev.drive_coordinates[-2]) < 5.0:
            break

def generate_dataset(max_images_per_weather=10, interval=10, root_dir='dataset'):
    """
    Entry point for full dataset generation across multiple weather conditions.

    Connects to a running CARLA server on ``localhost:2000``, iterates over
    the first six weather presets in WEATHER_PRESETS.csv, and saves sensor
    grid images for each preset under ``dataset/<preset_name>/``.

    Parameters
    ----------
    max_images_per_weather : int, optional
        Maximum frames to collect per weather condition (default 10).
    interval : int, optional
        Simulation ticks between consecutive frame captures (default 10).
    """
    client = carla.Client('localhost', 2000)
    client.set_timeout(30.0)
    sim = Simulation(client)
    weather_iterator = WeatherIterator('WEATHER_PRESETS.csv')
    for weather in weather_iterator:
        directory_name = f'{root_dir}/{weather["name"]}'
        os.makedirs(directory_name, exist_ok=True)
        run_simulation(sim=sim, weather=weather, max_images = max_images_per_weather, interval=interval, save_path_prefix=f'{directory_name}/frame')

if __name__ == "__main__":
    # Default run: 2 frames per weather, 20 ticks apart (~2 s at 10 Hz).
    generate_dataset(max_images_per_weather=2, interval=20, root_dir='sample_dataset')