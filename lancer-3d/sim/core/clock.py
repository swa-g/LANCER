"""Global simulation timing constants and a fixed-step accumulator clock.

Frozen project-wide (PLAN.md, cross-cutting convention #3): every phase of
the pipeline speaks the same tick rate, so control contracts, feedback
channels, and physics all line up.
"""

from __future__ import annotations

SIM_DT = 1.0 / 60.0        # one simulation tick, seconds
SUBSTEP_DT = 1.0 / 240.0   # fixed Bullet substep (stability budget for suspensions/constraints)
N_SUBSTEPS = 4             # substeps per tick at 1x time-scale (raise for faster time-scales)
CONTROL_PERIOD = 3         # ticks between decisions -> 20 Hz control/sensor/agent rate


class FixedStepClock:
    """Real-time accumulator: feed it wall-clock dt, get back a whole number
    of fixed-SIM_DT ticks to run this frame. Not wired into the GUI viewport
    binding yet (Phase 0 keeps that at a simple one-tick-per-frame to match
    the pre-split app's behavior) — this is infrastructure for the training
    loop and Demonstration playback, which do need real catch-up stepping.
    """

    def __init__(self, max_steps_per_frame: int = 8):
        self._acc = 0.0
        self._max_steps = max_steps_per_frame

    def consume(self, wall_dt: float) -> int:
        self._acc += max(wall_dt, 0.0)
        steps = min(int(self._acc / SIM_DT), self._max_steps)
        self._acc -= steps * SIM_DT
        if steps == self._max_steps:
            self._acc = 0.0   # drop the backlog rather than spiral into catch-up
        return steps
