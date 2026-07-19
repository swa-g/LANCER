"""Feedback-channel bus: the transport for per-tick, per-actor structured
signals that reward assembly (Phase 5) and telemetry (Phase 4) both read.

Phase 0 ships the transport plus one real producer — SimWorld's demo-object
collision events (see sim/world/sim_world.py). The full FeedbackFrame schema
(lane position, signals, comfort, ...) is built out in Phase 2; the channel
names used here are illustrative, not yet the frozen registry.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import Callable


@dataclass(frozen=True)
class FeedbackEvent:
    tick: int
    actor_id: str
    channel: str
    value: float
    data: dict = field(default_factory=dict)


class FeedbackBus:
    """In-process pub/sub plus a bounded tail, so telemetry can show "the
    last N events" without holding a whole episode in memory."""

    def __init__(self, tail_len: int = 200):
        self._subscribers: list[Callable[[FeedbackEvent], None]] = []
        self._tail: deque[FeedbackEvent] = deque(maxlen=tail_len)

    def subscribe(self, fn: Callable[[FeedbackEvent], None]) -> None:
        self._subscribers.append(fn)

    def emit(self, event: FeedbackEvent) -> None:
        self._tail.append(event)
        for fn in self._subscribers:
            fn(event)

    def drain_actor(self, actor_id: str) -> list[FeedbackEvent]:
        return [e for e in self._tail if e.actor_id == actor_id]

    def tail(self, n: int | None = None) -> list[FeedbackEvent]:
        items = list(self._tail)
        return items if n is None else items[-n:]
