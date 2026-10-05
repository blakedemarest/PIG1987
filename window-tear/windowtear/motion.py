"""MotionAnalyzer: frame differencing + optional DIS optical flow at low resolution.

Works on a ~192 px wide grayscale copy, so a full analysis costs about 1 ms.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

import cv2
import numpy as np


@dataclass(slots=True)
class MotionBlob:
    rect: tuple  # (x, y, w, h) in source pixels
    strength: float  # 0..1
    flow: tuple  # (dx, dy) source pixels per frame
    area: float  # fraction of the frame


@dataclass(slots=True)
class MotionResult:
    energy: float = 0.0  # smoothed, gain-scaled, 0..1
    raw: float = 0.0  # fraction of moving pixels
    blobs: list = field(default_factory=list)
    mask: Optional[np.ndarray] = None
    flow_mean: tuple = (0.0, 0.0)
    ms: float = 0.0


class MotionAnalyzer:
    def __init__(self, work_w: int = 192):
        self.work_w = work_w
        self.prev: Optional[np.ndarray] = None
        self.energy = 0.0
        self._dis = None
        try:
            self._dis = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_ULTRAFAST)
        except Exception:  # pragma: no cover - very old OpenCV
            self._dis = None
        self._kernel = np.ones((3, 3), np.uint8)

    def reset(self) -> None:
        self.prev = None
        self.energy = 0.0

    def process(self, bgra: np.ndarray, p, person: Optional[np.ndarray] = None) -> MotionResult:
        """person: optional uint8 person mask (any size). When given, only motion on or right
        next to the person counts, so a lighting change or the background never spawns crops."""
        import time

        t0 = time.perf_counter()
        H, W = bgra.shape[:2]
        ww = self.work_w
        wh = max(8, int(round(H * ww / W)))
        gray = cv2.cvtColor(cv2.resize(bgra, (ww, wh), interpolation=cv2.INTER_AREA), cv2.COLOR_BGRA2GRAY)
        gray = cv2.GaussianBlur(gray, (3, 3), 0)
        res = MotionResult()
        if self.prev is None or self.prev.shape != gray.shape:
            self.prev = gray
            res.energy = self.energy
            return res
        diff = cv2.absdiff(gray, self.prev)
        sens = max(0.05, float(p.motion_sensitivity))
        thr = max(1.0, float(p.motion_threshold) / sens)
        mask = (diff > thr).astype(np.uint8)
        if person is not None:
            pm = cv2.resize(person, (ww, wh), interpolation=cv2.INTER_LINEAR) > 110
            if pm.mean() > 0.01:
                pm = cv2.dilate(pm.astype(np.uint8), self._kernel, iterations=4)
                mask &= pm
        raw = float(mask.mean())
        res.raw = raw
        target = min(1.0, raw * float(p.motion_energy_gain) * sens)
        s = float(p.motion_smoothing)
        # fast attack, smoothed release
        self.energy = target if target > self.energy else self.energy * s + target * (1 - s)
        res.energy = self.energy

        flow = None
        if p.optical_flow and self._dis is not None and raw > 0.001:
            flow = self._dis.calc(self.prev, gray, None)
        self.prev = gray

        mask = cv2.dilate(mask, self._kernel, iterations=2)
        res.mask = mask
        n, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
        sx, sy = W / ww, H / wh
        min_px = float(p.motion_min_area) * ww * wh
        blobs = []
        for i in range(1, n):
            x, y, bw, bh, area = stats[i]
            if area < min_px:
                continue
            region = diff[y:y + bh, x:x + bw]
            strength = float(min(1.0, region.mean() / 64.0))
            fx = fy = 0.0
            if flow is not None:
                m = labels[y:y + bh, x:x + bw] == i
                f = flow[y:y + bh, x:x + bw][m]
                if len(f):
                    fx, fy = float(f[:, 0].mean() * sx), float(f[:, 1].mean() * sy)
            blobs.append(MotionBlob((x * sx, y * sy, bw * sx, bh * sy), strength, (fx, fy), area / (ww * wh)))
        blobs.sort(key=lambda b: b.area * (0.5 + b.strength), reverse=True)
        res.blobs = blobs[: int(p.motion_max_regions)]
        if flow is not None:
            m = mask > 0
            if m.any():
                res.flow_mean = (float(flow[..., 0][m].mean() * sx), float(flow[..., 1][m].mean() * sy))
        res.ms = (time.perf_counter() - t0) * 1000
        return res
