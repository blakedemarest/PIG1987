"""PerformanceMonitor: rolling timings for the panel, the perf log and autotest reports."""
from __future__ import annotations

import csv
import os
import time
from collections import defaultdict, deque


class PerformanceMonitor:
    def __init__(self, window: int = 120):
        self.window = window
        self.samples: dict[str, deque] = defaultdict(lambda: deque(maxlen=window))
        self.ticks: deque = deque(maxlen=window)
        self.all: dict[str, list] = defaultdict(list)  # full history for reports
        self._log = None
        self._log_writer = None
        self._last_log = 0.0

    def tick(self, t: float) -> None:
        self.ticks.append(t)

    def add(self, name: str, value: float) -> None:
        self.samples[name].append(value)
        self.all[name].append(value)

    def mean(self, name: str) -> float:
        d = self.samples.get(name)
        return sum(d) / len(d) if d else 0.0

    @property
    def fps(self) -> float:
        if len(self.ticks) < 2:
            return 0.0
        span = self.ticks[-1] - self.ticks[0]
        return (len(self.ticks) - 1) / span if span > 0 else 0.0

    def summary(self) -> dict:
        out = {}
        for k, v in self.all.items():
            if not v:
                continue
            s = sorted(v)
            out[k] = {
                "mean": round(sum(v) / len(v), 3),
                "p50": round(s[len(s) // 2], 3),
                "p95": round(s[min(len(s) - 1, int(len(s) * 0.95))], 3),
                "max": round(s[-1], 3),
                "n": len(v),
            }
        return out

    # ---- CSV log -------------------------------------------------------
    def log_row(self, path_dir: str, row: dict) -> None:
        now = time.time()
        if now - self._last_log < 1.0:
            return
        self._last_log = now
        if self._log is None:
            os.makedirs(path_dir, exist_ok=True)
            path = os.path.join(path_dir, time.strftime("perf_%Y%m%d_%H%M%S.csv"))
            self._log = open(path, "w", newline="", encoding="utf-8")
            self._log_writer = csv.DictWriter(self._log, fieldnames=["time"] + list(row.keys()))
            self._log_writer.writeheader()
        self._log_writer.writerow({"time": time.strftime("%H:%M:%S"), **row})
        self._log.flush()

    def close(self) -> None:
        if self._log is not None:
            self._log.close()
            self._log = None
