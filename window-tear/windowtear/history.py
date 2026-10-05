"""HistoryManager: per-region motion history that decides when to leave a trail.

Each tracked region (eye, mouth, face, hand ...) keeps a short history of its
centers. When it has moved far enough since its last trail, and enough frames
have passed, a TrailEvent asks the engine to freeze a snapshot window at the
current position. The live window moves on; the snapshots stay behind and fade,
which is what forms the trail of previous positions.
"""
from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field


@dataclass(slots=True)
class TrailEvent:
    key: str
    kind: str
    label: str
    rect: tuple
    velocity: tuple  # source px / s


@dataclass
class _Track:
    samples: deque = field(default_factory=lambda: deque(maxlen=48))  # (t, frame, cx, cy)
    last_emit_frame: int = -10**9
    last_emit_center: tuple = (0.0, 0.0)
    velocity: tuple = (0.0, 0.0)
    last_seen: float = 0.0


class HistoryManager:
    def __init__(self):
        self.tracks: dict[str, _Track] = {}

    def reset(self) -> None:
        self.tracks.clear()

    def positions(self, key: str) -> list[tuple]:
        tr = self.tracks.get(key)
        return [(s[2], s[3]) for s in tr.samples] if tr else []

    def update(self, regions: dict, frame_index: int, t: float, interval: int, min_move: float,
               allowed_kinds: set) -> list[TrailEvent]:
        events: list[TrailEvent] = []
        for key, reg in regions.items():
            x, y, w, h = reg.rect
            cx, cy = x + w / 2, y + h / 2
            tr = self.tracks.get(key)
            if tr is None:
                tr = self.tracks[key] = _Track()
                tr.last_emit_center = (cx, cy)
                tr.last_emit_frame = frame_index
            if tr.samples:
                pt, pf, px, py = tr.samples[-1]
                dt = max(1e-3, t - pt)
                vx, vy = (cx - px) / dt, (cy - py) / dt
                a = 0.5
                tr.velocity = (tr.velocity[0] * a + vx * (1 - a), tr.velocity[1] * a + vy * (1 - a))
            tr.samples.append((t, frame_index, cx, cy))
            tr.last_seen = t
            if reg.kind not in allowed_kinds:
                continue
            moved = math.hypot(cx - tr.last_emit_center[0], cy - tr.last_emit_center[1])
            if frame_index - tr.last_emit_frame >= interval and moved >= min_move:
                events.append(TrailEvent(key, reg.kind, reg.label, reg.rect, tr.velocity))
                tr.last_emit_frame = frame_index
                tr.last_emit_center = (cx, cy)
        for key in [k for k, tr in self.tracks.items() if t - tr.last_seen > 1.5]:
            del self.tracks[key]
        return events
