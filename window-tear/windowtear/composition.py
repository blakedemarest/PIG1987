"""CompositionEngine: source-pixel rects -> desktop-pixel client rects.

    desktop_x = origin_x + x * scale        (scale = display_scale * global_scale)

framing = "frame": the whole source is centered (or placed at origin_x/origin_y).
framing = "subject": the person's bounding box is zoomed to fill `subject_fill` of
the screen height and centered. The anchor only moves when the person leaves a
dead zone for more than a second, so normal movement still moves the windows
instead of being cancelled out by the camera following the subject.
"""
from __future__ import annotations

import time


class Composition:
    def __init__(self):
        self.origin = (0.0, 0.0)
        self.scale = 1.0
        self.src_size = (1, 1)
        self.anchor = None  # (cx, cy, zoom) in source px for subject framing
        self._off_since = None

    def reset_anchor(self) -> None:
        self.anchor = None

    def _subject_anchor(self, subject: tuple, p, work_h: float) -> tuple:
        x, y, w, h = subject
        zoom = float(p.subject_fill) * work_h / max(40.0, h)
        zoom = min(3.0, max(0.35, zoom))
        return x + w / 2, y + h / 2, zoom

    def update(self, p, src_w: int, src_h: int, work_area: tuple, title_h: int = 31,
               subject: tuple | None = None, now: float | None = None) -> None:
        ax, ay, aw, ah = work_area
        aw = max(200, aw - int(p.panel_reserve))
        gs = float(p.global_scale)
        if p.framing == "subject" and (subject is not None or self.anchor is not None):
            now = time.perf_counter() if now is None else now
            if subject is not None:
                want = self._subject_anchor(subject, p, ah - title_h)
                if self.anchor is None:
                    self.anchor = want
                else:
                    cx, cy, z = self.anchor
                    x, y, w, h = subject
                    off = (abs(want[0] - cx) > 0.35 * w or abs(want[1] - cy) > 0.35 * h
                           or not (0.72 < want[2] / z < 1.38))
                    if off:
                        self._off_since = self._off_since or now
                        if now - self._off_since > 1.2:
                            self.anchor = want
                            self._off_since = None
                    else:
                        self._off_since = None
            cx, cy, z = self.anchor
            s = z * gs
            sx = ax + aw / 2
            sy = ay + (ah + title_h) / 2
            self.origin = (sx - cx * s, sy - cy * s)
            self.scale = s
            self.src_size = (src_w, src_h)
            return
        ds = float(p.display_scale)
        s = ds * gs
        if p.auto_center:
            cx = ax + aw / 2
            cy = ay + (ah + title_h) / 2
        else:
            # origin_x/origin_y is where source (0, 0) lands at global_scale 1
            cx = p.origin_x + src_w * ds / 2
            cy = p.origin_y + src_h * ds / 2
        self.origin = (cx - src_w * s / 2, cy - src_h * s / 2)
        self.scale = s
        self.src_size = (src_w, src_h)

    def map_point(self, x: float, y: float) -> tuple:
        return self.origin[0] + x * self.scale, self.origin[1] + y * self.scale

    def map_rect(self, rect: tuple, offset: tuple = (0.0, 0.0), scale_mul: float = 1.0) -> tuple:
        x, y, w, h = rect
        s = self.scale
        cx = self.origin[0] + (x + w / 2) * s + offset[0]
        cy = self.origin[1] + (y + h / 2) * s + offset[1]
        ww = max(1.0, w * s * scale_mul)
        hh = max(1.0, h * s * scale_mul)
        return int(round(cx - ww / 2)), int(round(cy - hh / 2)), int(round(ww)), int(round(hh))
