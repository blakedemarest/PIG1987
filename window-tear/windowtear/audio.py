"""AudioAnalyzer: system-audio (WASAPI loopback) or microphone features.

Features per ~21 ms block: RMS, low/mid/high band energy, spectral flux, plus
latched events (onset, kick, strong-flux "explosion"). Every value is normalized
by a slowly decaying peak follower so the mappings behave the same at any
playback volume. Events stay latched until the engine reads them.
"""
from __future__ import annotations

import logging
import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Optional

import numpy as np

log = logging.getLogger(__name__)

SR = 48000
BLOCK = 1024


@dataclass
class AudioFeatures:
    rms: float = 0.0
    low: float = 0.0
    mid: float = 0.0
    high: float = 0.0
    flux: float = 0.0
    onset: bool = False
    kick: bool = False
    flux_event: bool = False


class _Peak:
    """Peak follower used for normalization."""

    def __init__(self, floor: float, decay: float = 0.9985):
        self.v = floor
        self.floor = floor
        self.decay = decay

    def norm(self, x: float) -> float:
        self.v = max(self.floor, x, self.v * self.decay)
        return min(1.0, x / self.v)


class FeatureExtractor:
    """Pure DSP, separated from the device thread so it can be unit tested."""

    def __init__(self, sr: int = SR, block: int = BLOCK):
        self.sr = sr
        self.block = block
        self.win = np.hanning(block).astype(np.float32)
        freqs = np.fft.rfftfreq(block, 1.0 / sr)
        self.b_low = (freqs >= 20) & (freqs < 150)
        self.b_mid = (freqs >= 150) & (freqs < 2000)
        self.b_high = (freqs >= 2000) & (freqs < 12000)
        self.prev = None
        self.p_rms = _Peak(1e-3)
        self.p_low = _Peak(1e-4)
        self.p_mid = _Peak(1e-4)
        self.p_high = _Peak(1e-5)
        self.p_flux = _Peak(1e-3)
        self.flux_hist: deque = deque(maxlen=48)  # ~1 s
        self.low_hist: deque = deque(maxlen=48)
        self.smooth = AudioFeatures()
        self.t = 0.0
        self.last_onset = self.last_kick = self.last_flux = -1.0

    def process(self, x: np.ndarray) -> AudioFeatures:
        """x: mono float32 block. Returns smoothed features with this block's events."""
        dt = len(x) / self.sr
        self.t += dt
        rms = float(np.sqrt(np.mean(x * x) + 1e-12))
        n = min(len(x), self.block)
        spec = np.abs(np.fft.rfft(x[:n] * self.win[:n], n=self.block)).astype(np.float32)
        low = float(np.mean(spec[self.b_low] ** 2))
        mid = float(np.mean(spec[self.b_mid] ** 2))
        high = float(np.mean(spec[self.b_high] ** 2))
        if self.prev is None:
            self.prev = spec
        diff = spec - self.prev
        flux = float(np.sum(np.maximum(diff, 0.0)))
        low_flux = float(np.sum(np.maximum(diff[self.b_low], 0.0)))
        self.prev = spec

        out = AudioFeatures(
            rms=self.p_rms.norm(rms),
            low=self.p_low.norm(low) ** 0.5,
            mid=self.p_mid.norm(mid) ** 0.5,
            high=self.p_high.norm(high) ** 0.5,
            flux=self.p_flux.norm(flux),
        )
        if rms < 2e-4:  # silence: no events, let everything decay
            out.rms = out.low = out.mid = out.high = out.flux = 0.0
        # adaptive onset threshold
        fh = np.array(self.flux_hist) if self.flux_hist else np.zeros(1)
        thr = fh.mean() + 1.6 * fh.std()
        if out.flux > max(0.25, thr) and self.t - self.last_onset > 0.09:
            out.onset = True
            self.last_onset = self.t
        lh = np.array(self.low_hist) if self.low_hist else np.zeros(1)
        lf = low_flux / (np.sum(spec[self.b_low]) + 1e-6)
        if lf > max(0.35, lh.mean() + 2.0 * lh.std()) and out.low > 0.45 and self.t - self.last_kick > 0.14:
            out.kick = True
            self.last_kick = self.t
        if out.flux > 0.88 and self.t - self.last_flux > 0.4:
            out.flux_event = True
            self.last_flux = self.t
        self.flux_hist.append(out.flux)
        self.low_hist.append(lf)

        s = self.smooth
        for k in ("rms", "low", "mid", "high", "flux"):
            v, cur = getattr(out, k), getattr(s, k)
            a = 0.6 if v > cur else 0.12  # fast attack, slower release
            setattr(s, k, cur + (v - cur) * a)
        return AudioFeatures(s.rms, s.low, s.mid, s.high, s.flux, out.onset, out.kick, out.flux_event)


class AudioAnalyzer:
    def __init__(self, params):
        self.params = params
        self._lock = threading.Lock()
        self._feat = AudioFeatures()
        self._events = {"onset": False, "kick": False, "flux_event": False}
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self.status = "off"
        self.device_name = ""

    @staticmethod
    def device_names() -> list[str]:
        try:
            import soundcard as sc

            names = ["loopback", "default"]
            names += [m.name + (" [loopback]" if m.isloopback else "") for m in sc.all_microphones(include_loopback=True)]
            return names
        except Exception:
            return ["loopback", "default"]

    def start(self) -> None:
        self.stop()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, args=(self._stop,), name="Audio", daemon=True)
        self.status = "opening"
        self._thread.start()

    def stop(self) -> None:
        if self._thread is not None:
            self._stop.set()
            self._thread.join(timeout=2.0)
            self._thread = None
        self.status = "off"
        with self._lock:
            self._feat = AudioFeatures()

    def features(self) -> Optional[AudioFeatures]:
        if self._thread is None:
            return None
        with self._lock:
            f = AudioFeatures(self._feat.rms, self._feat.low, self._feat.mid, self._feat.high, self._feat.flux,
                              self._events["onset"], self._events["kick"], self._events["flux_event"])
            for k in self._events:
                self._events[k] = False
        return f

    def _open(self):
        import soundcard as sc

        want = (self.params.audio_device or "loopback").strip()
        if want == "loopback":
            return sc.get_microphone(id=str(sc.default_speaker().name), include_loopback=True)
        if want == "default":
            return sc.default_microphone()
        name = want.replace(" [loopback]", "")
        for m in sc.all_microphones(include_loopback=True):
            if m.name == name and (m.isloopback == want.endswith("[loopback]")):
                return m
        for m in sc.all_microphones(include_loopback=True):
            if name.lower() in m.name.lower():
                return m
        raise RuntimeError(f"audio device not found: {want}")

    def _run(self, stop: threading.Event) -> None:
        try:
            dev = self._open()
        except Exception as e:
            self.status = f"error: {e}"
            log.error("audio open failed: %s", e)
            return
        self.device_name = dev.name
        fx = FeatureExtractor()
        try:
            with dev.recorder(samplerate=SR, blocksize=BLOCK) as rec:
                self.status = "running"
                while not stop.is_set():
                    data = rec.record(numframes=BLOCK)
                    if data.ndim == 2:
                        data = data.mean(axis=1)
                    x = data.astype(np.float32) * float(self.params.audio_gain)
                    f = fx.process(x)
                    with self._lock:
                        self._feat = f
                        for k in self._events:
                            self._events[k] = self._events[k] or getattr(f, k)
        except Exception as e:
            self.status = f"error: {e}"
            log.exception("audio stream failed")
