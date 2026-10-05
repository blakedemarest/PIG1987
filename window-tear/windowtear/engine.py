"""FragmentEngine: decides which fragments exist, where they sit and how they age.

Pure logic (no Win32): it consumes frames, tracking, motion and audio features and
produces WindowSpec lists for the WindowThread.

Fragment kinds
    face, feature, hand, body  live windows that follow a tracked region
    tile                       live coverage tiles that rebuild the subject area
    trail                      frozen snapshots left behind by a moving region
    motion                     spawned where the image changes (live or frozen)
    explore                    irregular crops near the subject (live or frozen)

A single "chaos" value (0..1) follows motion energy (and audio) with a fast
attack and slow release. Fragment size, spawn rate, scatter, and the strength of
the spring that pulls displaced windows home are all functions of chaos, which
gives the reconstruction -> fragmentation -> explosion -> reassembly cycle without
discrete jumps.
"""
from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field
from typing import Optional

import numpy as np

from .history import HistoryManager
from .regions import (Region, clamp_rect, expand, person_points, points_bbox, sample_explore_rect,
                      sample_motion_rect, semantic_regions, subject_rect, tile_partition, union)
from .windows import WindowSpec

KIND_RANK = {"explore": 0, "trail": 1, "motion": 2, "tile": 3, "body": 4, "hand": 5, "feature": 6, "face": 7}
LIVE_KINDS = ("face", "feature", "hand", "body")
MODES = ("RECONSTRUCTION", "FRAGMENTATION", "EXPLOSION", "REASSEMBLY")


@dataclass(slots=True)
class Fragment:
    id: int
    kind: str
    label: str
    title_n: int
    src: tuple  # (x, y, w, h) source px
    live: bool
    born: float
    life: float
    zseq: int
    crop: Optional[np.ndarray] = None
    region_key: Optional[str] = None
    offset: np.ndarray = field(default_factory=lambda: np.zeros(2))
    vel: np.ndarray = field(default_factory=lambda: np.zeros(2))
    jitter: np.ndarray = field(default_factory=lambda: np.zeros(2))
    scale: float = 1.0
    crop_shift: tuple = (0.0, 0.0)
    bottom: bool = False
    alpha: float = 1.0
    dying_since: Optional[float] = None
    lost_since: Optional[float] = None
    last_raise: float = 0.0
    tethered: bool = True  # pulled back toward its source position
    death_alpha: float = 1.0


class FragmentEngine:
    def __init__(self, params, seed: Optional[int] = None):
        self.p = params
        self.rng = np.random.default_rng(seed)
        self.frags: dict[int, Fragment] = {}
        self._next_id = 1
        self._z = 0
        self.chaos = 0.0
        self.peak = 0.0
        self.mode = "RECONSTRUCTION"
        self.frag_level = 0.0
        self.spawn_accum = 0.0
        self._spawn_times: deque = deque()
        self.spawns_total = 0
        self.history = HistoryManager()
        self.regions: dict[str, Region] = {}
        self._smoothed: dict[str, tuple] = {}
        self.subject: Optional[tuple] = None
        self.person_pts: Optional[np.ndarray] = None
        self.person_box: Optional[tuple] = None
        self.title_counter = int(params.title_number_start)
        self.face_counter = 100
        self._tiles_t = -1e9
        self._tiles_area = None
        self._last_track_index = -1
        self._last_jitter_t = 0.0
        self.frame_size = (0, 0)
        self.armed = True
        self.motion_energy = 0.0
        self.audio_level = 0.0

    # ---- helpers -------------------------------------------------------
    def _new_z(self) -> int:
        self._z += 1
        return self._z

    def _title_n(self, bump: int = 1) -> int:
        self.title_counter += bump
        return self.title_counter

    def kill_all(self) -> None:
        self.frags.clear()
        self.history.reset()
        self._smoothed.clear()
        self.regions = {}
        self.spawn_accum = 0.0

    def counts(self) -> dict:
        c: dict = {}
        for f in self.frags.values():
            c[f.kind] = c.get(f.kind, 0) + 1
        return c

    def spawn_rate(self, now: float) -> float:
        while self._spawn_times and now - self._spawn_times[0] > 1.0:
            self._spawn_times.popleft()
        return float(len(self._spawn_times))

    def capacity(self) -> int:
        return max(0, min(int(self.p.max_windows), int(self.p.hard_max_windows)))

    # ---- spawning ------------------------------------------------------
    def _can_spawn(self, now: float, rank: int) -> bool:
        if self.spawn_rate(now) >= int(self.p.max_spawns_per_second):
            return False
        cap = self.capacity()
        if len(self.frags) < cap:
            return True
        # evict the oldest fragment of the lowest rank that is not more important than the newcomer
        victims = [f for f in self.frags.values() if KIND_RANK[f.kind] <= rank and f.kind not in LIVE_KINDS]
        if not victims:
            return False
        victims.sort(key=lambda f: (KIND_RANK[f.kind], f.dying_since is None, f.born))
        del self.frags[victims[0].id]
        return True

    def _add(self, now: float, kind: str, label: str, rect: tuple, frame, live: bool, life: float,
             region_key: Optional[str] = None, bottom: bool = False, title_n: Optional[int] = None,
             counted: bool = True) -> Optional[Fragment]:
        if not self._can_spawn(now, KIND_RANK[kind]):
            return None
        W, H = self.frame_size
        rect = clamp_rect(rect, W, H)
        crop = None
        if not live:
            if frame is None:
                return None
            x, y, w, h = (int(round(v)) for v in rect)
            crop = np.ascontiguousarray(frame.bgra[y:y + max(1, h), x:x + max(1, w)])
            if crop.size == 0:
                return None
        f = Fragment(self._next_id, kind, label, title_n if title_n is not None else self._title_n(),
                     rect, live, now, life, self._new_z(), crop=crop, region_key=region_key, bottom=bottom)
        f.last_raise = now
        self._next_id += 1
        self.frags[f.id] = f
        if counted:
            self._spawn_times.append(now)
            self.spawns_total += 1
        return f

    def _size_range(self, small_bias: float = 0.0) -> tuple:
        p = self.p
        lo = float(p.min_fragment_size)
        hi = max(lo + 4.0, float(p.max_fragment_size))
        hi_eff = hi - (hi - lo * 1.6) * min(1.0, self.frag_level * 0.9 + small_bias)
        return lo, max(lo + 4.0, hi_eff)

    def _scatter_kick(self, f: Fragment, direction: tuple, strength: float) -> None:
        """Give a newly spawned fragment its share of the explosion."""
        p = self.p
        rng = self.rng
        ang = rng.uniform(0, 2 * math.pi)
        rnd = np.array([math.cos(ang), math.sin(ang)])
        d = np.array(direction, float)
        n = float(np.hypot(*d))
        d = d / n if n > 1e-6 else rnd
        mix = 0.55 * d + 0.45 * rnd
        mix /= max(1e-6, float(np.hypot(*mix)))
        dist = float(p.explosion_scatter) * strength * rng.uniform(0.3, 1.0)
        f.offset = mix * dist * 0.6  # spawn already displaced: costs no extra window moves
        f.vel = mix * dist * 1.2

    # ---- main step -----------------------------------------------------
    def step(self, now: float, dt: float, frame, track, motion, audio=None, frame_new: bool = True) -> None:
        p = self.p
        if not self.armed:
            self.frags.clear()
            return
        if frame is not None:
            self.frame_size = (frame.w, frame.h)
        W, H = self.frame_size
        if W == 0:
            return
        dt = min(max(dt, 0.0), 0.1)
        rng = self.rng

        # ---- chaos ------------------------------------------------------
        energy = motion.energy if motion is not None else self.motion_energy
        self.motion_energy = energy
        target = energy
        rms = low = high = 0.0
        kick = onset = flux_event = False
        if audio is not None:
            rms, low, high = audio.rms, audio.low, audio.high
            kick, onset, flux_event = audio.kick, audio.onset, audio.flux_event
            target += float(p.map_rms_fragmentation) * rms * 0.6
            target -= float(p.map_quiet_reconstruct) * max(0.0, 0.25 - rms) * 1.2
            if flux_event:
                target = max(target, float(p.map_flux_explosion) * 1.1)
            self.audio_level = rms
        target = min(1.0, max(0.0, target + float(p.chaos_bias)))
        mode = p.mode
        if mode == "reconstruction":
            target = 0.0
        elif mode == "fragmentation":
            target = 0.45
        elif mode == "explosion":
            target = 1.0
        elif mode == "reassembly":
            target = 0.0
        rate = float(p.chaos_attack) if target > self.chaos else float(p.chaos_release)
        if mode == "reassembly":
            rate = min(rate, 0.6)
        if audio is not None and flux_event and float(p.map_flux_explosion) > 0:
            self.chaos = max(self.chaos, target)
        self.chaos += (target - self.chaos) * min(1.0, rate * dt)
        c = self.chaos
        thr = float(p.explosion_threshold)
        if c < 0.1:
            self.mode, self.peak = "RECONSTRUCTION", c
        else:
            self.peak = max(self.peak, c)
            if c >= thr:
                self.mode = "EXPLOSION"
            elif self.peak >= thr * 0.85 and c < self.peak - 0.08:
                self.mode = "REASSEMBLY"
            else:
                self.mode = "FRAGMENTATION"
        self.frag_level = min(1.0, max(0.0, float(p.fragmentation) + c * float(p.fragmentation_strength)
                                       + float(p.map_high_density) * high * 0.4))

        # ---- semantic regions + trails -----------------------------------
        if track is not None and track.frame_index != self._last_track_index:
            self._last_track_index = track.frame_index
            raw = semantic_regions(track, p)
            a = float(p.tracking_smoothing)
            sm = {}
            for key, reg in raw.items():
                prev = self._smoothed.get(key)
                r = reg.rect
                if prev is not None:
                    # smooth harder for small jitter, follow big jumps quickly
                    jump = abs(r[0] - prev[0]) + abs(r[1] - prev[1])
                    k = a if jump < 0.25 * (r[2] + r[3]) else a * 0.3
                    r = tuple(pv * k + rv * (1 - k) for pv, rv in zip(prev, r))
                sm[key] = r
                reg.rect = r
            self._smoothed = sm
            self.regions = raw
            if track.face is not None:
                self.face_counter += 1
            allowed = set()
            if p.trail_from_face:
                allowed.add("face")
            if p.trail_from_features:
                allowed.add("feature")
            if p.trail_from_hands:
                allowed.add("hand")
            if p.trail_from_body:
                allowed.add("body")
            trail_len = int(round(int(p.trail_length) * (1 + float(p.map_trail_length) * rms * 2)))
            if trail_len > 0 and frame is not None:
                for ev in self.history.update(raw, track.frame_index, now, int(p.history_interval),
                                              float(p.trail_min_move), allowed):
                    self._spawn_trail(now, ev, frame, trail_len)
            self.subject = subject_rect(self.regions, track, motion, W, H)
            pts = person_points(track.person, W, H) if p.person_segmentation else None
            if pts is not None:
                self.person_box = points_bbox(pts, W, H)
                self.subject = clamp_rect(union([self.person_box] + ([self.subject] if self.subject else [])), W, H)
            elif track.face is None:
                self.person_box = None
            self.person_pts = pts if p.subject_only else None
        elif track is None and motion is not None and motion.blobs and self.subject is None:
            self.subject = subject_rect({}, None, motion, W, H)

        self._sync_live(now, frame)
        if float(p.coverage) > 0:
            self._sync_tiles(now)
        else:
            for f in [f for f in self.frags.values() if f.kind == "tile"]:
                del self.frags[f.id]

        # ---- spawns -----------------------------------------------------
        rate = float(p.base_spawn_rate) * (0.5 + self.frag_level)
        rate += float(p.motion_spawn_rate) * float(p.motion_spawn_influence) * energy
        rate += float(p.map_high_density) * high * 25.0
        self.spawn_accum = min(12.0, self.spawn_accum + rate * dt)
        if frame_new and frame is not None:
            self._spawn_dynamic(now, frame, motion, high)
            if kick and int(p.kick_burst_count) > 0 and float(p.map_kick_burst) > 0:
                self._kick_burst(now, frame)

        if onset and float(p.map_onset_impulse) > 0:
            amp = 420.0 * float(p.map_onset_impulse) * (0.35 + c)
            for f in self.frags.values():
                ang = rng.uniform(0, 2 * math.pi)
                f.vel += np.array([math.cos(ang), math.sin(ang)]) * amp * rng.uniform(0.3, 1.0)

        self._physics(now, dt)
        self._age(now)
        self._enforce_cap()

    # ---- live tracked windows -----------------------------------------
    def _sync_live(self, now: float, frame) -> None:
        p = self.p
        by_region = {f.region_key: f for f in self.frags.values() if f.kind in LIVE_KINDS}
        for key, reg in self.regions.items():
            f = by_region.get(key)
            if f is None:
                if reg.kind == "face":
                    n = self.face_counter
                else:
                    n = None
                f = self._add(now, reg.kind, reg.label, reg.rect, frame, True, math.inf,
                              region_key=key, title_n=n, counted=False)
                if f is None:
                    continue
            f.src = reg.rect
            f.lost_since = None
            if f.dying_since is not None:
                f.dying_since = None
                f.alpha = 1.0
            if f.kind == "face":
                f.title_n = self.face_counter
            # keep tracked windows above their own trails, but do not thrash the z-order
            if now - f.last_raise > 0.35:
                newest = max((g.zseq for g in self.frags.values()), default=0)
                if newest > f.zseq:
                    f.zseq = self._new_z()
                    f.last_raise = now
        grace = float(p.region_lost_grace)
        for key, f in by_region.items():
            if key not in self.regions:
                if f.lost_since is None:
                    f.lost_since = now
                if now - f.lost_since > grace and f.dying_since is None:
                    f.dying_since = now
        # the face window is drawn above the feature windows' trails, features above the face
        face = next((f for f in self.frags.values() if f.kind == "face"), None)
        if face is not None:
            for f in self.frags.values():
                if f.kind == "feature" and f.zseq < face.zseq:
                    f.zseq = self._new_z()

    def _spawn_trail(self, now: float, ev, frame, trail_len: int) -> None:
        p = self.p
        life = float(p.trail_lifetime) * (1.0 + 0.5 * self.chaos)
        f = self._add(now, "trail", ev.label, ev.rect, frame, False, life, region_key=ev.key)
        if f is None:
            return
        hd = float(p.history_displacement)
        if hd > 0:
            v = np.array(ev.velocity, float) * self.p.display_scale
            # trails stream backward from the direction of travel
            f.vel = -v * 0.15 * hd
            f.tethered = False
        mine = sorted((g for g in self.frags.values() if g.kind == "trail" and g.region_key == ev.key),
                      key=lambda g: g.born)
        for g in mine[: max(0, len(mine) - trail_len)]:
            del self.frags[g.id]

    def _sync_tiles(self, now: float) -> None:
        p = self.p
        W, H = self.frame_size
        if p.coverage_area == "frame" or self.subject is None:
            area = (0.0, 0.0, float(W), float(H))
        else:
            area = clamp_rect(expand(self.subject, 0.25), W, H)
        stale = now - self._tiles_t > float(p.tile_refresh)
        moved = self._tiles_area is None or any(abs(a - b) > 0.2 * max(area[2], area[3])
                                                 for a, b in zip(area, self._tiles_area))
        if not (stale or moved):
            return
        self._tiles_t = now
        self._tiles_area = area
        n = int(round(float(p.coverage) * (3 + 22 * self.frag_level)))
        for f in [f for f in self.frags.values() if f.kind == "tile"]:
            del self.frags[f.id]
        for r in tile_partition(area, n, self.rng, min_size=float(p.min_fragment_size) * 0.8):
            f = self._add(now, "tile", "motion", r, None, True, math.inf, bottom=True, counted=False)
            if f is None:
                break

    def _spawn_dynamic(self, now: float, frame, motion, high: float) -> None:
        p = self.p
        rng = self.rng
        W, H = self.frame_size
        n = int(self.spawn_accum)
        if n <= 0:
            return
        self.spawn_accum -= n
        lo, hi = self._size_range(float(p.map_high_density) * high * 0.5)
        blobs = motion.blobs if (motion is not None and p.motion_crops) else []
        weights = np.array([b.area ** 0.5 * (0.3 + b.strength) for b in blobs]) if blobs else None
        scatter = max(0.0, (self.chaos - 0.35) / 0.65)
        for _ in range(n):
            if blobs and rng.random() >= float(p.explore_ratio):
                b = blobs[int(rng.choice(len(blobs), p=weights / weights.sum()))]
                r = sample_motion_rect(b, lo, hi, W, H, rng, float(p.big_window_chance),
                                       float(p.max_fragment_size) * 1.8)
                live = rng.random() < float(p.motion_live_ratio)
                life = float(p.motion_window_life) * rng.uniform(0.7, 1.3)
                f = self._add(now, "motion", "motion", r, frame, live, life)
                if f is None:
                    break
                self.title_counter += int(rng.integers(0, 6))  # irregular numbering, like the reference
                push = float(p.motion_displacement_influence)
                if scatter > 0 or push > 0:
                    fl = np.array(b.flow) * self.p.display_scale
                    self._scatter_kick(f, tuple(fl), scatter)
                    f.vel += fl * push * 6.0
            else:
                if self.subject is None and not blobs:
                    continue
                r = sample_explore_rect(self.subject, lo, hi, W, H, rng, self.person_pts)
                live = rng.random() < 0.35
                f = self._add(now, "explore", "motion", r, frame, live,
                              float(p.explore_life) * rng.uniform(0.7, 1.3))
                if f is None:
                    break
                if scatter > 0:
                    self._scatter_kick(f, (0.0, 0.0), scatter)
            self._jitter_on_spawn(f)

    def _jitter_on_spawn(self, f: Fragment) -> None:
        p = self.p
        rng = self.rng
        c = self.chaos
        sj = float(p.scale_jitter)
        if sj > 0:
            f.scale = max(0.3, 1.0 + sj * rng.uniform(-0.45, 0.8) * (0.4 + c))
        cj = float(p.crop_jitter)
        if cj > 0 and f.live:  # frozen crops are cut at spawn, so the shift only applies to live ones
            x, y, w, h = f.src
            k = cj * (0.15 + 0.6 * c)
            f.crop_shift = (rng.normal() * w * k, rng.normal() * h * k)

    def _kick_burst(self, now: float, frame) -> None:
        p = self.p
        rng = self.rng
        W, H = self.frame_size
        n = int(round(int(p.kick_burst_count) * float(p.map_kick_burst)))
        area = self.subject or (W * 0.2, H * 0.1, W * 0.6, H * 0.8)
        hi = float(p.max_fragment_size)
        for _ in range(n):
            s = hi * rng.uniform(0.7, 1.0)
            r = sample_explore_rect(area, s * 0.9, s, W, H, rng, self.person_pts)
            f = self._add(now, "motion", "motion", r, frame, rng.random() < 0.5,
                          float(p.motion_window_life) * 0.8)
            if f is None:
                break

    # ---- physics / lifetime -------------------------------------------
    def _physics(self, now: float, dt: float) -> None:
        p = self.p
        c = self.chaos
        k = 3.0 + 40.0 * float(p.reconstruction_strength)
        k *= 1.0 - 0.9 * c * float(p.fragmentation_strength)
        k = max(0.0, k)
        damp = 2.0 * math.sqrt(max(k, 1.0)) * (0.3 + float(p.drift_damping))
        free_damp = 1.5 + 6.0 * float(p.drift_damping)
        jit = float(p.position_jitter)
        refresh_jitter = jit > 0 and now - self._last_jitter_t > 0.12
        if refresh_jitter:
            self._last_jitter_t = now
        amp = jit * (6.0 + 60.0 * c)
        for f in self.frags.values():
            if f.tethered:
                acc = -k * f.offset - damp * f.vel
            else:
                acc = -free_damp * f.vel
            f.vel += acc * dt
            f.offset += f.vel * dt
            if f.tethered and abs(f.offset[0]) + abs(f.offset[1]) < 0.75 and abs(f.vel[0]) + abs(f.vel[1]) < 2.0:
                f.offset[:] = 0.0
                f.vel[:] = 0.0
            elif not f.tethered and abs(f.vel[0]) + abs(f.vel[1]) < 1.0:
                f.vel[:] = 0.0
            if refresh_jitter:
                f.jitter = self.rng.normal(size=2) * amp if f.kind not in ("face",) else f.jitter * 0.0
            elif jit <= 0 and (f.jitter[0] or f.jitter[1]):
                f.jitter[:] = 0.0

    def _age(self, now: float) -> None:
        p = self.p
        fade = float(p.fade_out)
        mode = p.opacity_mode
        min_op = float(p.min_opacity)
        dead = []
        for f in self.frags.values():
            age = now - f.born
            a = 1.0
            if math.isfinite(f.life):
                frac = min(1.0, age / max(1e-3, f.life))
                if mode == "fade":
                    d = float(p.history_opacity_decay) if f.kind == "trail" else 0.6
                    a = max(min_op, 1.0 - d * frac * (1.0 - min_op))
                elif mode == "flicker":
                    a = 1.0 if self.rng.random() > 0.15 * (0.3 + self.chaos) else self.rng.uniform(min_op, 0.85)
                if age >= f.life and f.dying_since is None:
                    f.dying_since = now
                    f.death_alpha = f.alpha
            elif f.dying_since is not None and f.dying_since == now:
                f.death_alpha = f.alpha
            if f.dying_since is not None:
                if mode == "solid" or fade <= 0:
                    dead.append(f.id)
                    continue
                t = (now - f.dying_since) / fade
                if t >= 1.0:
                    dead.append(f.id)
                    continue
                a = f.death_alpha * (1.0 - t)
            f.alpha = a
        for i in dead:
            self.frags.pop(i, None)

    def _enforce_cap(self) -> None:
        cap = self.capacity()
        if len(self.frags) <= cap:
            return
        order = sorted(self.frags.values(), key=lambda f: (KIND_RANK[f.kind], f.dying_since is None, f.born))
        for f in order[: len(self.frags) - cap]:
            del self.frags[f.id]

    # ---- output --------------------------------------------------------
    def specs(self, comp, title_format: str) -> list[WindowSpec]:
        W, H = self.frame_size
        out = []
        for f in self.frags.values():
            if f.alpha <= 0.01:
                continue
            off = (f.offset[0] + f.jitter[0], f.offset[1] + f.jitter[1])
            x, y, w, h = comp.map_rect(f.src, off, f.scale)
            try:
                title = title_format.format(kind=f.label, n=f.title_n)
            except (KeyError, IndexError, ValueError):
                title = f"{f.label}#{f.title_n}"
            s = WindowSpec(key=f.id, x=x, y=y, w=w, h=h, zseq=f.zseq, alpha=int(f.alpha * 255),
                           title=title, live=f.live, priority=1.0 if f.kind in LIVE_KINDS else 0.0,
                           bottom=f.bottom)
            if f.live:
                sx, sy, sw, sh = clamp_rect((f.src[0] + f.crop_shift[0], f.src[1] + f.crop_shift[1],
                                             f.src[2], f.src[3]), W, H)
                s.sx, s.sy, s.sw, s.sh = int(sx), int(sy), int(round(sw)), int(round(sh))
            else:
                s.crop = f.crop
            out.append(s)
        return out
