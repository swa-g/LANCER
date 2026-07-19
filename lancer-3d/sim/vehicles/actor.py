"""The canonical actor control contract every vehicle/pedestrian class speaks
(PLAN.md's "Actor control contract"): `ControlState` in, `state()` out, the
same shape whether driven by a human (Test Drive), a policy (Agent), or
recorded playback (Demonstration).
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class ControlState:
    steer: float = 0.0       # -1..1
    throttle: float = 0.0    # 0..1
    brake: float = 0.0       # 0..1
    handbrake: bool = False
    gear: int = 1            # D/N/R selector: +1 Drive, 0 Neutral (decoupled), -1 Reverse


class Actor:
    """Base contract. Concrete classes (WheeledActor, ...) implement all of
    these; see sim/vehicles/wheeled.py for the first one."""

    def apply_control(self, control: ControlState) -> None:
        raise NotImplementedError

    def pre_step(self, dt: float) -> None:
        raise NotImplementedError

    def state(self) -> dict:
        raise NotImplementedError

    def mount_node(self, name: str):
        raise NotImplementedError

    def set_pose(self, pos, heading: float) -> None:
        raise NotImplementedError

    def reset_dynamics(self) -> None:
        raise NotImplementedError

    def remove(self) -> None:
        raise NotImplementedError
