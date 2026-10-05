"""Parameter schema and live parameter store.

Every tunable lives in SCHEMA. The control panel is generated from it, config and
preset files are validated against it, and the engine reads values every frame,
so any change applies live.
"""
from __future__ import annotations

import json
import os
import sys
import threading
from dataclasses import dataclass
from typing import Any, Callable, Iterable


@dataclass(frozen=True)
class P:
    key: str
    group: str
    label: str
    kind: str  # float | int | bool | choice | str
    default: Any
    min: float = 0.0
    max: float = 1.0
    step: float = 0.01
    choices: tuple = ()
    help: str = ""
    panel: bool = True  # show in the control panel


def F(key, group, label, default, lo, hi, step=0.01, help="", panel=True):
    return P(key, group, label, "float", float(default), lo, hi, step, (), help, panel)


def I(key, group, label, default, lo, hi, help="", panel=True):
    return P(key, group, label, "int", int(default), lo, hi, 1, (), help, panel)


def B(key, group, label, default, help="", panel=True):
    return P(key, group, label, "bool", bool(default), help=help, panel=panel)


def C(key, group, label, default, choices, help="", panel=True):
    return P(key, group, label, "choice", default, choices=tuple(choices), help=help, panel=panel)


def S(key, group, label, default, help="", panel=True):
    return P(key, group, label, "str", default, help=help, panel=panel)


GROUPS = ["SOURCE", "TRACKING", "MOTION", "WINDOWS", "TRAILS", "COMPOSITION", "MODES", "AUDIO", "DEBUG", "SAFETY"]

SCHEMA: list[P] = [
    # SOURCE
    C("source_type", "SOURCE", "Source", "webcam", ["webcam", "file", "spout"]),
    I("camera_index", "SOURCE", "Camera", 0, 0, 9, "DirectShow device index"),
    S("video_path", "SOURCE", "Video file", ""),
    S("spout_sender", "SOURCE", "Spout sender", "", "empty = first active sender"),
    B("mirror", "SOURCE", "Mirror source", True),
    C("resolution", "SOURCE", "Resolution", "1280x720", ["640x360", "960x540", "1280x720", "1920x1080"]),
    I("target_fps", "SOURCE", "Target FPS", 60, 15, 144, "engine update rate"),
    B("loop_video", "SOURCE", "Loop video file", True),
    F("video_speed", "SOURCE", "Video speed", 1.0, 0.1, 4.0, 0.05),

    # TRACKING
    B("face_tracking", "TRACKING", "Face tracking", True),
    B("body_tracking", "TRACKING", "Body tracking", True),
    B("hand_tracking", "TRACKING", "Hand tracking", True),
    B("person_segmentation", "TRACKING", "Person segmentation", True),
    B("subject_only", "TRACKING", "Crop only from the person", True,
      "motion and exploratory crops must land on the segmented person"),
    B("semantic_crops", "TRACKING", "Semantic crops", True),
    B("motion_crops", "TRACKING", "Motion crops", True),
    B("face_window", "TRACKING", "Face window", True, "one live window that follows the whole face"),
    B("eye_windows", "TRACKING", "Persistent eye windows", False),
    B("mouth_window", "TRACKING", "Persistent mouth window", False),
    B("brow_window", "TRACKING", "Forehead / brow window", False),
    B("nose_window", "TRACKING", "Nose window", False),
    B("hand_windows", "TRACKING", "Hand windows", True),
    B("body_windows", "TRACKING", "Torso / shoulder windows", False),
    I("track_width", "TRACKING", "Tracking input width", 640, 256, 1280, "smaller = faster tracking"),
    F("tracking_smoothing", "TRACKING", "Region smoothing", 0.55, 0.0, 0.95),
    F("face_padding", "TRACKING", "Face window padding", 0.35, 0.0, 1.5),
    F("feature_padding", "TRACKING", "Feature padding", 0.45, 0.0, 2.0),
    F("region_lost_grace", "TRACKING", "Lost-region grace (s)", 0.35, 0.0, 3.0),

    # MOTION
    F("motion_sensitivity", "MOTION", "Sensitivity", 1.0, 0.1, 5.0, 0.05),
    F("motion_threshold", "MOTION", "Threshold", 22.0, 2.0, 120.0, 1.0, "pixel difference that counts as motion"),
    F("motion_smoothing", "MOTION", "Smoothing", 0.6, 0.0, 0.98),
    F("motion_min_area", "MOTION", "Minimum region size", 0.0015, 0.0001, 0.05, 0.0001, "fraction of frame area"),
    I("motion_max_regions", "MOTION", "Max regions per frame", 10, 1, 40),
    F("motion_spawn_influence", "MOTION", "Influence on spawn rate", 1.0, 0.0, 5.0, 0.05),
    F("motion_displacement_influence", "MOTION", "Influence on displacement", 0.5, 0.0, 5.0, 0.05),
    B("optical_flow", "MOTION", "Optical flow direction", True),
    F("motion_energy_gain", "MOTION", "Energy gain", 6.0, 0.5, 40.0, 0.5, "how fast motion pushes toward chaos"),

    # WINDOWS
    I("max_windows", "WINDOWS", "Max active windows", 60, 1, 200),
    F("base_spawn_rate", "WINDOWS", "Base spawn rate (/s)", 4.0, 0.0, 60.0, 0.5),
    F("motion_spawn_rate", "WINDOWS", "Motion spawn rate (/s)", 30.0, 0.0, 150.0, 1.0, "extra spawns at full motion"),
    I("min_fragment_size", "WINDOWS", "Min fragment size", 70, 16, 600),
    I("max_fragment_size", "WINDOWS", "Max fragment size", 300, 32, 1400),
    F("fragmentation", "WINDOWS", "Fragmentation amount", 0.35, 0.0, 1.0),
    F("position_jitter", "WINDOWS", "Position jitter", 0.0, 0.0, 1.0),
    F("scale_jitter", "WINDOWS", "Scale jitter", 0.0, 0.0, 1.0),
    F("crop_jitter", "WINDOWS", "Crop jitter", 0.0, 0.0, 1.0),
    F("big_window_chance", "WINDOWS", "Large-motion window chance", 0.1, 0.0, 1.0, help="motion spawns that cover the whole moving region"),
    F("motion_window_life", "WINDOWS", "Motion window life (s)", 1.6, 0.1, 10.0, 0.05),
    F("explore_life", "WINDOWS", "Exploratory window life (s)", 1.4, 0.1, 10.0, 0.05),
    F("explore_ratio", "WINDOWS", "Exploratory share", 0.12, 0.0, 1.0),
    F("motion_live_ratio", "WINDOWS", "Motion windows live share", 0.25, 0.0, 1.0, help="rest are frozen snapshots"),
    C("opacity_mode", "WINDOWS", "Opacity behavior", "fade", ["solid", "fade", "flicker"]),
    F("min_opacity", "WINDOWS", "Minimum opacity", 0.35, 0.0, 1.0),
    F("fade_out", "WINDOWS", "Fade-out time (s)", 0.3, 0.0, 2.0),
    B("title_bars", "WINDOWS", "Title bars", True),
    C("chrome_style", "WINDOWS", "Title bar style", "drawn", ["drawn", "native", "native_buttons"],
      "drawn = compact bar like the reference; native = Windows caption, title only; native_buttons = full caption"),
    I("chrome_bar_px", "WINDOWS", "Drawn bar height", 22, 10, 40),
    B("always_on_top", "WINDOWS", "Always on top", True),
    B("dark_chrome", "WINDOWS", "Dark title bars", True),
    C("corner_style", "WINDOWS", "Corners", "round", ["round", "small", "square"]),
    B("click_through", "WINDOWS", "Click-through fragments", True),
    B("outline", "WINDOWS", "Outline content", False),
    B("smooth_scaling", "WINDOWS", "Smooth scaling", False),
    S("title_format", "WINDOWS", "Title format", "{kind}#{n}", "{kind} and {n} are replaced"),
    I("title_number_start", "WINDOWS", "Title number start", 59600, 0, 9999999),
    B("show_in_taskbar", "WINDOWS", "Show in taskbar", False),
    F("window_budget_ms", "WINDOWS", "Window-op budget (ms/pass)", 12.0, 2.0, 40.0, 0.5,
      "time per pass the window thread may spend on moves/shows; the OS cost is ~0.4-1 ms per op"),

    # TRAILS
    I("trail_length", "TRAILS", "Trail length", 5, 0, 40, "max trail windows per tracked region"),
    F("trail_lifetime", "TRAILS", "Trail lifetime (s)", 1.2, 0.1, 10.0, 0.05),
    I("history_interval", "TRAILS", "History sampling interval (frames)", 3, 1, 30),
    F("trail_min_move", "TRAILS", "Min movement for a trail (px)", 10.0, 0.0, 200.0, 1.0),
    F("history_displacement", "TRAILS", "History displacement", 0.0, 0.0, 3.0),
    F("history_opacity_decay", "TRAILS", "Historical opacity decay", 1.0, 0.0, 4.0, 0.05),
    B("trail_from_face", "TRAILS", "Face leaves trails", True),
    B("trail_from_features", "TRAILS", "Eyes / mouth leave trails", True),
    B("trail_from_hands", "TRAILS", "Hands leave trails", True),
    B("trail_from_body", "TRAILS", "Body leaves trails", False),

    # COMPOSITION
    F("display_scale", "COMPOSITION", "Source-to-desktop scale", 1.0, 0.25, 3.0, 0.01),
    C("framing", "COMPOSITION", "Framing", "subject", ["subject", "frame"],
      "subject = zoom so the person fills the screen; frame = fit the whole source"),
    F("subject_fill", "COMPOSITION", "Subject fill (screen height)", 0.85, 0.2, 2.0),
    B("auto_center", "COMPOSITION", "Auto-center on screen", True),
    I("origin_x", "COMPOSITION", "Reconstruction origin X", 120, -8000, 8000),
    I("origin_y", "COMPOSITION", "Reconstruction origin Y", 120, -8000, 8000),
    F("global_scale", "COMPOSITION", "Global scale", 1.0, 0.25, 3.0, 0.01),
    F("reconstruction_strength", "COMPOSITION", "Reconstruction strength", 0.8, 0.0, 1.0),
    F("fragmentation_strength", "COMPOSITION", "Fragmentation strength", 0.6, 0.0, 1.0),
    F("coverage", "COMPOSITION", "Coverage tiles", 0.0, 0.0, 1.0, help="live tiles that rebuild the subject area"),
    C("coverage_area", "COMPOSITION", "Coverage area", "subject", ["subject", "frame"]),
    F("tile_refresh", "COMPOSITION", "Tile re-cut interval (s)", 2.5, 0.2, 20.0, 0.1),
    I("panel_reserve", "COMPOSITION", "Space reserved for panel (px)", 400, 0, 1200),

    # MODES
    C("mode", "MODES", "Mode", "auto", ["auto", "reconstruction", "fragmentation", "explosion", "reassembly"]),
    F("chaos_attack", "MODES", "Chaos attack (/s)", 6.0, 0.1, 30.0, 0.1),
    F("chaos_release", "MODES", "Chaos release (/s)", 0.9, 0.05, 10.0, 0.05),
    F("chaos_bias", "MODES", "Chaos bias", 0.0, -1.0, 1.0),
    F("explosion_threshold", "MODES", "Explosion threshold", 0.6, 0.05, 1.0),
    F("explosion_scatter", "MODES", "Explosion scatter (px)", 160.0, 0.0, 1500.0, 5.0),
    F("drift_damping", "MODES", "Drift damping", 0.85, 0.0, 1.0, help="how quickly scattered windows stop"),

    # AUDIO
    B("audio_enabled", "AUDIO", "Audio reactive", False),
    S("audio_device", "AUDIO", "Audio device", "loopback", "'loopback' = system output, 'default' = mic, or a device name"),
    F("audio_gain", "AUDIO", "Input gain", 1.0, 0.0, 10.0, 0.05),
    F("map_kick_burst", "AUDIO", "Kick -> large fragments", 0.6, 0.0, 1.0),
    I("kick_burst_count", "AUDIO", "Kick burst size", 3, 0, 12),
    F("map_onset_impulse", "AUDIO", "Onset -> displacement impulse", 0.4, 0.0, 1.0),
    F("map_high_density", "AUDIO", "Highs -> small fragments", 0.4, 0.0, 1.0),
    F("map_rms_fragmentation", "AUDIO", "RMS -> fragmentation", 0.5, 0.0, 1.0),
    F("map_flux_explosion", "AUDIO", "Spectral flux -> explosion", 0.4, 0.0, 1.0),
    F("map_quiet_reconstruct", "AUDIO", "Low energy -> reconstruction", 0.5, 0.0, 1.0),
    F("map_trail_length", "AUDIO", "RMS -> trail length", 0.0, 0.0, 1.0),
    F("map_scale_pulse", "AUDIO", "Lows -> window scale pulse", 0.0, 0.0, 1.0),

    # DEBUG
    B("show_preview", "DEBUG", "Show debug preview", False),
    B("show_landmarks", "DEBUG", "Tracking landmarks", True),
    B("show_motion", "DEBUG", "Motion regions", True),
    B("show_crops", "DEBUG", "Source crop rectangles", True),
    B("perf_log", "DEBUG", "Write perf log (CSV)", False),

    # SAFETY (config file only)
    I("hard_max_windows", "SAFETY", "Hard max windows", 200, 1, 400, panel=False),
    I("max_spawns_per_second", "SAFETY", "Max spawns per second", 90, 1, 600, panel=False),
    B("global_esc", "SAFETY", "Global ESC kill", True, panel=False),
    F("watchdog_seconds", "SAFETY", "Watchdog timeout (s)", 6.0, 1.0, 60.0, panel=False),
    B("panel_on_top", "SAFETY", "Keep panel above fragments", True, panel=False),
]

BY_KEY = {p.key: p for p in SCHEMA}


def app_root() -> str:
    """Folder holding config/, presets/ and models/ (works frozen and from source)."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def coerce(p: P, value: Any) -> Any:
    if p.kind == "float":
        v = float(value)
        return min(p.max, max(p.min, v))
    if p.kind == "int":
        v = int(round(float(value)))
        return int(min(p.max, max(p.min, v)))
    if p.kind == "bool":
        if isinstance(value, str):
            return value.strip().lower() in ("1", "true", "yes", "on")
        return bool(value)
    if p.kind == "choice":
        v = str(value)
        if v not in p.choices:
            raise ValueError(f"{p.key}: {v!r} not in {p.choices}")
        return v
    return str(value)


class Params:
    """Thread-safe live parameter store with change listeners."""

    def __init__(self, values: dict | None = None):
        self._lock = threading.RLock()
        self._v = {p.key: p.default for p in SCHEMA}
        self._listeners: list[Callable[[str, Any], None]] = []
        if values:
            self.update(values)

    def __getattr__(self, key: str) -> Any:
        try:
            return self.__dict__["_v"][key]
        except KeyError:
            raise AttributeError(key) from None

    def get(self, key: str) -> Any:
        return self._v[key]

    def set(self, key: str, value: Any, notify: bool = True) -> Any:
        p = BY_KEY.get(key)
        if p is None:
            raise KeyError(f"unknown parameter {key!r}")
        v = coerce(p, value)
        with self._lock:
            old = self._v.get(key)
            self._v[key] = v
        if notify and old != v:
            for fn in list(self._listeners):
                fn(key, v)
        return v

    def update(self, values: dict, notify: bool = True) -> list[str]:
        """Apply many values. Unknown keys are reported, not applied."""
        unknown = []
        for k, v in values.items():
            if k.startswith("_"):
                continue
            if k not in BY_KEY:
                unknown.append(k)
                continue
            self.set(k, v, notify)
        return unknown

    def on_change(self, fn: Callable[[str, Any], None]) -> None:
        self._listeners.append(fn)

    def as_dict(self) -> dict:
        with self._lock:
            return dict(self._v)

    def diff_from_defaults(self) -> dict:
        return {k: v for k, v in self.as_dict().items() if BY_KEY[k].default != v}

    # ---- files ---------------------------------------------------------
    @staticmethod
    def read_json(path: str) -> dict:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            raise ValueError(f"{path}: expected a JSON object")
        return data

    def load(self, path: str, notify: bool = True) -> list[str]:
        return self.update(self.read_json(path), notify)

    def save(self, path: str, only_changed: bool = False, keys: Iterable[str] | None = None) -> None:
        data = self.diff_from_defaults() if only_changed else self.as_dict()
        if keys is not None:
            data = {k: v for k, v in data.items() if k in set(keys)}
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)


def presets_dir() -> str:
    return os.path.join(app_root(), "presets")


def list_presets() -> list[str]:
    d = presets_dir()
    if not os.path.isdir(d):
        return []
    return sorted(os.path.splitext(n)[0] for n in os.listdir(d) if n.endswith(".json"))


def load_params(config_path: str | None = None, preset: str | None = None) -> Params:
    """Schema defaults <- config/default.json <- optional preset."""
    params = Params()
    cfg = config_path or os.path.join(app_root(), "config", "default.json")
    if os.path.isfile(cfg):
        params.load(cfg, notify=False)
    if preset:
        path = preset if preset.endswith(".json") else os.path.join(presets_dir(), preset + ".json")
        params.load(path, notify=False)
    return params
