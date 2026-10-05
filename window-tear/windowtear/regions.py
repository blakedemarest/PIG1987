"""RegionGenerator: semantic, motion and exploratory crop rectangles (source pixels).

Pure functions on numpy data so they can be unit tested without a camera.
Rects are (x, y, w, h) floats.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional

import cv2
import numpy as np

# MediaPipe face mesh indices
FACE_OVAL = [10, 338, 297, 332, 284, 251, 389, 356, 454, 323, 361, 288, 397, 365, 379, 378, 400, 377,
             152, 148, 176, 149, 150, 136, 172, 58, 132, 93, 234, 127, 162, 21, 54, 103, 67, 109]
EYE_A = [33, 7, 163, 144, 145, 153, 154, 155, 133, 173, 157, 158, 159, 160, 161, 246]
EYE_B = [263, 249, 390, 373, 374, 380, 381, 382, 362, 398, 384, 385, 386, 387, 388, 466]
BROWS = [70, 63, 105, 66, 107, 55, 65, 52, 53, 46, 300, 293, 334, 296, 336, 285, 295, 282, 283, 276]
LIPS = [61, 146, 91, 181, 84, 17, 314, 405, 321, 375, 291, 409, 270, 269, 267, 0, 37, 39, 40, 185]
NOSE = [168, 6, 197, 195, 5, 4, 1, 19, 94, 2, 98, 327, 129, 358, 49, 279]

# pose indices
L_SHOULDER, R_SHOULDER, L_HIP, R_HIP = 11, 12, 23, 24


@dataclass(slots=True)
class Region:
    key: str  # stable identity, e.g. "eye_a", "hand_0"
    kind: str  # face | feature | hand | body
    label: str  # used in window titles
    rect: tuple


def bbox(pts: np.ndarray) -> tuple:
    x0, y0 = pts.min(axis=0)
    x1, y1 = pts.max(axis=0)
    return float(x0), float(y0), float(x1 - x0), float(y1 - y0)


def clamp_rect(r: tuple, W: int, H: int, min_size: float = 8.0) -> tuple:
    """Keep the rect inside the frame; shift first, shrink only if larger than the frame."""
    x, y, w, h = r
    w = min(max(w, min_size), W)
    h = min(max(h, min_size), H)
    x = min(max(x, 0.0), W - w)
    y = min(max(y, 0.0), H - h)
    return x, y, w, h


def center_rect(cx: float, cy: float, w: float, h: float) -> tuple:
    return cx - w / 2, cy - h / 2, w, h


def union(rects: list) -> Optional[tuple]:
    if not rects:
        return None
    x0 = min(r[0] for r in rects)
    y0 = min(r[1] for r in rects)
    x1 = max(r[0] + r[2] for r in rects)
    y1 = max(r[1] + r[3] for r in rects)
    return x0, y0, x1 - x0, y1 - y0


def expand(r: tuple, fx: float, fy: Optional[float] = None) -> tuple:
    fy = fx if fy is None else fy
    x, y, w, h = r
    return x - w * fx / 2, y - h * fy / 2, w * (1 + fx), h * (1 + fy)


def semantic_regions(track, p) -> dict[str, Region]:
    """Named crops from the latest tracking result, honoring the panel toggles."""
    out: dict[str, Region] = {}
    if track is None or not p.semantic_crops:
        return out
    W, H = track.w, track.h
    fp = float(p.feature_padding)
    f = track.face
    if f is not None and len(f) >= 468:
        fx, fy, fw, fh = bbox(f[FACE_OVAL])
        pad = float(p.face_padding)
        if p.face_window:
            r = (fx - fw * pad * 0.5, fy - fh * pad * 0.65, fw * (1 + pad), fh * (1 + pad * 0.95))
            out["face"] = Region("face", "face", "face", clamp_rect(r, W, H))
        if p.eye_windows:
            for key, idx in (("eye_a", EYE_A), ("eye_b", EYE_B)):
                ex, ey, ew, eh = bbox(f[idx])
                w = ew * (1 + 2 * fp)
                h = max(eh * (1 + 4 * fp), w * 0.42)
                out[key] = Region(key, "feature", "eye", clamp_rect(center_rect(ex + ew / 2, ey + eh / 2, w, h), W, H))
        if p.mouth_window:
            mx, my, mw, mh = bbox(f[LIPS])
            w = mw * (1 + 1.2 * fp)
            h = max(mh * (1 + 3 * fp), w * 0.5)
            out["mouth"] = Region("mouth", "feature", "mouth", clamp_rect(center_rect(mx + mw / 2, my + mh / 2, w, h), W, H))
        if p.brow_window:
            bx, by, bw, bh = bbox(f[BROWS])
            top = float(f[10][1])
            r = (bx - bw * 0.08, top - fh * 0.05, bw * 1.16, (by + bh) - top + fh * 0.07)
            out["brow"] = Region("brow", "feature", "brow", clamp_rect(r, W, H))
        if p.nose_window:
            nx, ny, nw, nh = bbox(f[NOSE])
            out["nose"] = Region("nose", "feature", "nose", clamp_rect(expand((nx, ny, nw, nh), fp, fp * 0.4), W, H))
    if p.hand_windows:
        for i, hand in enumerate(track.hands[:2]):
            hx, hy, hw, hh = bbox(hand)
            s = max(hw, hh, 48.0) * 1.35
            out[f"hand_{i}"] = Region(f"hand_{i}", "hand", "hand",
                                      clamp_rect(center_rect(hx + hw / 2, hy + hh / 2, s, s * 0.95), W, H))
    pose = track.pose
    if p.body_windows and pose is not None and len(pose) > R_HIP:
        vis = pose[:, 2]
        if vis[L_SHOULDER] > 0.5 and vis[R_SHOULDER] > 0.5:
            sh = pose[[L_SHOULDER, R_SHOULDER], :2]
            sw = float(abs(sh[0, 0] - sh[1, 0]))
            pts = [sh]
            if vis[L_HIP] > 0.4 and vis[R_HIP] > 0.4:
                pts.append(pose[[L_HIP, R_HIP], :2])
            tx, ty, tw, th = bbox(np.vstack(pts))
            th = max(th, sw * 0.9)
            out["torso"] = Region("torso", "body", "torso", clamp_rect((tx, ty, tw, th), W, H))
            for key, idx in (("shoulder_a", L_SHOULDER), ("shoulder_b", R_SHOULDER)):
                cx, cy = pose[idx, :2]
                s = max(40.0, sw * 0.42)
                out[key] = Region(key, "body", "shoulder", clamp_rect(center_rect(float(cx), float(cy), s, s), W, H))
    return out


def subject_rect(regions: dict, track, motion, W: int, H: int) -> Optional[tuple]:
    rects = []
    if track is not None:
        if track.face is not None and len(track.face):
            fx, fy, fw, fh = bbox(track.face[FACE_OVAL] if len(track.face) >= 468 else track.face)
            rects.append(expand((fx, fy, fw, fh), 1.0, 1.4))
        if track.pose is not None:
            vis = track.pose[:, 2] > 0.5
            if vis.sum() >= 4:
                rects.append(expand(bbox(track.pose[vis, :2]), 0.15))
        for hnd in track.hands:
            rects.append(expand(bbox(hnd), 0.4))
    rects += [r.rect for r in regions.values()]
    if not rects and motion is not None and motion.blobs:
        rects = [b.rect for b in motion.blobs[:4]]
    u = union(rects)
    return clamp_rect(u, W, H) if u else None


def person_points(person: Optional[np.ndarray], W: int, H: int, grid: tuple = (64, 36)) -> Optional[np.ndarray]:
    """Centers (source px) of coarse grid cells covered by the person mask."""
    if person is None:
        return None
    small = cv2.resize(person, grid, interpolation=cv2.INTER_AREA) > 127
    ys, xs = np.nonzero(small)
    if len(xs) < 6:
        return None
    return np.stack([(xs + 0.5) * W / grid[0], (ys + 0.5) * H / grid[1]], axis=1).astype(np.float32)


def points_bbox(pts: np.ndarray, W: int, H: int) -> tuple:
    x0, y0 = pts.min(axis=0)
    x1, y1 = pts.max(axis=0)
    cw, ch = W / 64.0, H / 36.0
    return clamp_rect((float(x0 - cw), float(y0 - ch), float(x1 - x0 + 2 * cw), float(y1 - y0 + 2 * ch)), W, H)


def log_uniform(rng: np.random.Generator, lo: float, hi: float) -> float:
    lo, hi = max(1.0, lo), max(lo + 1.0, hi)
    return float(math.exp(rng.uniform(math.log(lo), math.log(hi))))


def sample_motion_rect(blob, size_lo: float, size_hi: float, W: int, H: int,
                       rng: np.random.Generator, big_chance: float, max_big: float) -> tuple:
    bx, by, bw, bh = blob.rect
    if rng.random() < big_chance and max(bw, bh) > size_lo * 1.5:
        # one window that frames the whole moving region (the large windows in the reference)
        w = min(bw * rng.uniform(1.0, 1.25), max_big)
        h = min(bh * rng.uniform(1.0, 1.25), max_big)
        return clamp_rect(center_rect(bx + bw / 2, by + bh / 2, w, h), W, H)
    s = log_uniform(rng, size_lo, size_hi)
    aspect = rng.uniform(0.62, 1.05)
    w, h = s, s * aspect
    # bias the center toward the leading edge of the motion
    cx = bx + bw * rng.beta(2.0, 2.0)
    cy = by + bh * rng.beta(2.0, 2.0)
    fx, fy = blob.flow
    cx += fx * 2.0
    cy += fy * 2.0
    return clamp_rect(center_rect(cx, cy, w, h), W, H)


def sample_explore_rect(subject: Optional[tuple], size_lo: float, size_hi: float, W: int, H: int,
                        rng: np.random.Generator, person_pts: Optional[np.ndarray] = None) -> tuple:
    if person_pts is not None and len(person_pts):
        s = log_uniform(rng, size_lo, size_hi)
        if rng.random() < 0.35:
            w, h = s * rng.uniform(1.4, 2.6), s * rng.uniform(0.25, 0.5)
        else:
            w, h = s, s * rng.uniform(0.55, 1.1)
        cx, cy = person_pts[int(rng.integers(len(person_pts)))]
        return clamp_rect(center_rect(float(cx), float(cy), w, h), W, H)
    if subject is not None:
        sx, sy, sw, sh = expand(subject, 0.3)
    else:
        sx, sy, sw, sh = W * 0.15, H * 0.1, W * 0.7, H * 0.85
    s = log_uniform(rng, size_lo, size_hi)
    # irregular: long thin strips sometimes
    if rng.random() < 0.35:
        w, h = s * rng.uniform(1.4, 2.6), s * rng.uniform(0.25, 0.5)
    else:
        w, h = s, s * rng.uniform(0.55, 1.1)
    cx = sx + sw * rng.random()
    cy = sy + sh * rng.random()
    return clamp_rect(center_rect(cx, cy, w, h), W, H)


def tile_partition(area: tuple, n: int, rng: np.random.Generator, min_size: float = 40.0) -> list[tuple]:
    """Random binary split of `area` into about n non-overlapping rects that cover it."""
    rects = [tuple(area)]
    n = max(1, int(n))
    guard = 0
    while len(rects) < n and guard < n * 8:
        guard += 1
        rects.sort(key=lambda r: r[2] * r[3], reverse=True)
        x, y, w, h = rects[0]
        vertical = w >= h
        length = w if vertical else h
        if length < 2 * min_size:
            break
        t = rng.uniform(0.35, 0.65)
        cut = max(min_size, min(length - min_size, length * t))
        rects.pop(0)
        if vertical:
            rects += [(x, y, cut, h), (x + cut, y, w - cut, h)]
        else:
            rects += [(x, y, w, cut), (x, y + cut, w, h - cut)]
    return rects
