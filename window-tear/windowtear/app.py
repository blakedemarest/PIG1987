"""App: wires capture, tracking, motion, engine, windows, audio and the panel.

Threads
    main (Qt)      panel, engine step, spec building          ~1-3 ms per tick
    Capture        camera / file decode, mirror, BGRA         paced by the source
    Tracking       MediaPipe face/pose/hands on newest frame  ~20 ms per frame
    WindowThread   all Win32 window calls + its message loop  budgeted per pass
    Audio          WASAPI capture + features                  ~21 ms blocks
    Watchdog       kills fragments if the main thread stalls
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
from typing import Optional

from PySide6 import QtCore, QtWidgets

from . import win32
from .audio import AudioAnalyzer
from .capture import CaptureManager
from .composition import Composition
from .engine import FragmentEngine
from .motion import MotionAnalyzer
from .panel import SOURCE_RESTART, ControlPanel
from .params import Params, app_root, presets_dir
from .perf import PerformanceMonitor
from .tracking import TrackingManager
from .windows import WindowThread

log = logging.getLogger(__name__)

STYLE_KEYS = {
    "title_bars": "title_bars", "always_on_top": "topmost", "dark_chrome": "dark", "corner_style": "corners",
    "click_through": "click_through", "show_in_taskbar": "taskbar", "smooth_scaling": "smooth", "outline": "outline",
    "chrome_style": "chrome", "chrome_bar_px": "bar_px",
}


class App(QtCore.QObject):
    def __init__(self, params: Params, autotest: Optional[dict] = None):
        super().__init__()
        self.params = params
        self.autotest = autotest
        root = app_root()
        self.capture = CaptureManager(params)
        self.tracking = TrackingManager(params, os.path.join(root, "models"))
        self.motion = MotionAnalyzer()
        self.engine = FragmentEngine(params)
        self.comp = Composition()
        self.audio = AudioAnalyzer(params)
        self.perf = PerformanceMonitor()
        self.wt = WindowThread(hard_max=int(params.hard_max_windows), budget_ms=float(params.window_budget_ms),
                               deadman_s=float(params.watchdog_seconds))
        self.frame = None
        self.last_motion = None
        self.work_area = win32.work_area()
        self._work_t = 0.0
        self.last_tick = time.perf_counter()
        self.heartbeat = time.perf_counter()
        self._errors = 0
        self._status_t = 0.0
        self._preview_t = 0.0
        self.preview = None
        self.panel: Optional[ControlPanel] = None
        self._source_timer = QtCore.QTimer(self)
        self._source_timer.setSingleShot(True)
        self._source_timer.timeout.connect(self.restart_source)
        self.timer = QtCore.QTimer(self)
        self.timer.setTimerType(QtCore.Qt.PreciseTimer)
        self.timer.timeout.connect(self.tick)
        self._stopping = False
        self._timeline: list = []
        params.on_change(self._on_param)

    # ---- lifecycle -----------------------------------------------------
    def start(self, show_panel: bool = True) -> None:
        p = self.params
        self.wt.start()
        if not self.wt.wait_ready(5.0) or self.wt.error:
            raise RuntimeError(f"window thread failed: {self.wt.error}")
        self.panel = ControlPanel(self)
        self.panel.place(self.work_area)
        if show_panel:
            self.panel.show()
        self._apply_window_style(initial=True)
        if p.global_esc:
            self.wt.command("hotkeys", esc=True, pause=True)
        self.wt.command("prewarm", n=min(int(p.max_windows), int(p.hard_max_windows)))
        self.capture.start()
        self.tracking.start()
        if p.audio_enabled:
            self.audio.start()
        if p.show_preview:
            self._toggle_preview(True)
        self._set_interval()
        self.timer.start()
        threading.Thread(target=self._watchdog, name="Watchdog", daemon=True).start()
        log.info("started")

    def shutdown(self) -> None:
        if self._stopping:
            return
        self._stopping = True
        self.timer.stop()
        self.engine.armed = False
        self.wt.kill()
        self.wt.stop()
        self.capture.stop()
        self.tracking.stop()
        self.audio.stop()
        self.perf.close()
        log.info("shutdown complete")

    def _watchdog(self) -> None:
        last_passes = None
        stuck_since = None
        while not self._stopping:
            time.sleep(0.5)
            limit = float(self.params.watchdog_seconds)
            now = time.perf_counter()
            if now - self.heartbeat > limit and self.engine.armed:
                log.error("main thread stalled for %.1fs: killing fragments", now - self.heartbeat)
                self.wt.kill()
            # window thread health: if it stops completing passes while fragments are up, end the process
            st = self.wt.stats
            sig = (st.passes_per_s, st.pass_ms, st.visible)
            if st.visible > 0 and sig == last_passes and self.wt.last_submit > now - 1.0:
                stuck_since = stuck_since or now
                if now - stuck_since > limit * 2:
                    log.critical("window thread unresponsive: exiting so Windows removes every fragment")
                    os._exit(3)
            else:
                stuck_since = None
            last_passes = sig
            if not self.wt.is_alive() and not self._stopping:
                log.critical("window thread died: %s", self.wt.error)
                return

    # ---- controls ------------------------------------------------------
    def emergency_kill(self) -> None:
        self.wt.kill()
        self.engine.armed = False
        self.engine.kill_all()
        log.warning("emergency kill")

    def resume(self) -> None:
        self.engine.kill_all()
        self.engine.armed = True
        self.wt.rearm()
        self.wt.command("prewarm", n=min(int(self.params.max_windows), int(self.params.hard_max_windows)))

    def clear_fragments(self) -> None:
        self.engine.kill_all()

    def restart_source(self) -> None:
        self.comp.reset_anchor()
        self.motion.reset()
        self.engine.kill_all()
        self.capture.start()

    def load_preset(self, name: str) -> None:
        if not name:
            return
        path = os.path.join(presets_dir(), name + ".json")
        try:
            unknown = self.params.load(path)
            msg = f"loaded {name}" + (f" (ignored: {', '.join(unknown)})" if unknown else "")
        except Exception as e:
            msg = f"preset error: {e}"
        if self.panel:
            self.panel.refresh_all()
            self.panel.flash(msg)

    def _title_h(self) -> int:
        if not self.params.title_bars:
            return 0
        if self.params.chrome_style == "drawn":
            return int(self.params.chrome_bar_px)
        return 31

    def _set_interval(self) -> None:
        self.timer.setInterval(max(1, int(1000 / max(1, int(self.params.target_fps)))))

    def _apply_window_style(self, initial: bool = False) -> None:
        p = self.params
        kw = {v: p.get(k) for k, v in STYLE_KEYS.items()}
        kw["budget_ms"] = float(p.window_budget_ms)
        anchor = None
        if self.panel is not None and p.panel_on_top and self.panel.isVisible():
            anchor = int(self.panel.winId())
        kw["anchor_hwnd"] = anchor
        self.wt.command("configure", **kw)

    def _toggle_preview(self, on: bool) -> None:
        if on:
            if self.preview is None:
                from .preview import DebugPreview

                self.preview = DebugPreview(self)
            self.preview.show()
        elif self.preview is not None:
            self.preview.hide()

    def _on_param(self, key: str, value) -> None:
        if key in SOURCE_RESTART:
            self._source_timer.start(400)  # debounce typing / slider drags
        elif key in STYLE_KEYS or key == "window_budget_ms":
            self._apply_window_style()
        elif key == "target_fps":
            self._set_interval()
        elif key in ("audio_enabled", "audio_device"):
            if self.params.audio_enabled:
                self.audio.start()
            else:
                self.audio.stop()
        elif key == "show_preview":
            self._toggle_preview(bool(value))
        elif key in ("framing", "subject_fill"):
            self.comp.reset_anchor()
        elif key == "global_esc":
            self.wt.command("hotkeys", esc=bool(value), pause=True)

    # ---- frame loop ----------------------------------------------------
    def tick(self) -> None:
        try:
            self._tick()
            self._errors = 0
        except Exception:
            self._errors += 1
            log.exception("tick failed")
            if self._errors > 20:
                log.critical("repeated tick failures: killing fragments")
                self.emergency_kill()
                self._errors = 0

    def _tick(self) -> None:
        p = self.params
        now = time.perf_counter()
        dt = now - self.last_tick
        self.last_tick = now
        self.heartbeat = now
        self.perf.tick(now)
        if self.wt.killed.is_set() and self.engine.armed:
            self.engine.armed = False
            self.engine.kill_all()
            log.warning("fragments killed from the window thread (hotkey or watchdog)")
        if now - self._work_t > 2.0:
            self.work_area = win32.work_area()
            self._work_t = now

        frame = self.capture.latest()
        new = frame is not None and (self.frame is None or frame.index != self.frame.index)
        motion = None
        if new:
            self.frame = frame
            if p.face_tracking or p.body_tracking or p.hand_tracking:
                self.tracking.submit(frame)
            tr = self.tracking.result()
            person = tr.person if (tr is not None and p.subject_only and p.person_segmentation) else None
            motion = self.motion.process(frame.bgra, p, person)
            self.last_motion = motion
            self.perf.add("motion_ms", motion.ms)
            self.perf.add("latency_capture_ms", (now - frame.t) * 1000)
        track = self.tracking.result()
        if track is not None and not (p.face_tracking or p.body_tracking or p.hand_tracking):
            track = None
        audio = self.audio.features() if p.audio_enabled else None

        t0 = time.perf_counter()
        self.engine.step(now, dt, self.frame, track, motion, audio, new)
        t1 = time.perf_counter()
        specs = []
        if self.frame is not None:
            self.comp.update(p, self.frame.w, self.frame.h, self.work_area, self._title_h(),
                             self.engine.person_box or self.engine.subject, now)
            if self.engine.armed:
                specs = self.engine.specs(self.comp, p.title_format)
        self.wt.submit(specs, self.frame.bgra if self.frame is not None else None)
        t2 = time.perf_counter()
        self.perf.add("engine_ms", (t1 - t0) * 1000)
        self.perf.add("specs_ms", (t2 - t1) * 1000)
        self.perf.add("tick_ms", (t2 - now) * 1000)
        st = self.wt.stats
        self.perf.add("windows", st.visible)
        self.perf.add("fragments", len(self.engine.frags))
        self.perf.add("window_pass_ms", st.pass_ms)
        if self.autotest is not None:
            self._timeline.append((round(now, 3), self.engine.mode, round(self.engine.chaos, 3),
                                   len(self.engine.frags), st.visible))

        if self.preview is not None and self.preview.isVisible() and now - self._preview_t > 1 / 15:
            self._preview_t = now
            self.preview.update_view(self.frame, track, self.last_motion, self.engine)
        if now - self._status_t > 0.25:
            self._status_t = now
            self._update_status(now, track, audio)

    def _update_status(self, now: float, track, audio) -> None:
        p = self.params
        st = self.wt.stats
        e = self.engine
        text = (
            f"tick {self.perf.fps:5.1f} fps   engine {self.perf.mean('engine_ms'):4.1f} ms   motion {self.perf.mean('motion_ms'):3.1f} ms\n"
            f"source {self.capture.fps:4.1f} fps  {self.capture.status}  {self.frame.w if self.frame else 0}x{self.frame.h if self.frame else 0}\n"
            f"tracking {self.tracking.fps:4.1f} fps  {self.tracking.ms:4.1f} ms  {self.tracking.status}\n"
            f"windows {st.visible:3d}/{min(int(p.max_windows), int(p.hard_max_windows))}  fragments {len(e.frags):3d}  "
            f"spawn {e.spawn_rate(now):4.0f}/s\n"
            f"win ops {st.ops_per_s:5.0f}/s  pass {st.pass_ms:4.1f} ms  deferred {st.deferred:3d}  "
            f"hotkeys {'+'.join(st.hotkeys) or 'none'}"
        )
        a = ""
        if p.audio_enabled:
            if audio is not None:
                a = (f"audio {self.audio.status}  rms {audio.rms:.2f}  low {audio.low:.2f}  "
                     f"mid {audio.mid:.2f}  high {audio.high:.2f}  flux {audio.flux:.2f}")
            else:
                a = f"audio {self.audio.status}"
        if self.panel is not None:
            self.panel.set_status(e.mode, e.chaos, text, e.armed, a)
        if p.perf_log:
            self.perf.log_row(os.path.join(app_root(), "logs"), {
                "tick_fps": round(self.perf.fps, 1), "engine_ms": round(self.perf.mean("engine_ms"), 2),
                "motion_ms": round(self.perf.mean("motion_ms"), 2), "tracking_ms": round(self.tracking.ms, 1),
                "tracking_fps": round(self.tracking.fps, 1), "source_fps": round(self.capture.fps, 1),
                "windows": st.visible, "fragments": len(e.frags), "spawn_per_s": e.spawn_rate(now),
                "win_ops_per_s": round(st.ops_per_s), "win_pass_ms": round(st.pass_ms, 2),
                "deferred": st.deferred, "mode": e.mode, "chaos": round(e.chaos, 3),
            })

    # ---- reports -------------------------------------------------------
    def report(self) -> dict:
        st = self.wt.stats
        return {
            "perf": self.perf.summary(),
            "tick_fps": round(self.perf.fps, 2),
            "source_fps": round(self.capture.fps, 2),
            "tracking_fps": round(self.tracking.fps, 2),
            "tracking_ms": round(self.tracking.ms, 2),
            "window_ops_per_s": round(st.ops_per_s, 1),
            "window_passes_per_s": round(st.passes_per_s, 1),
            "blits_per_s": round(st.blits_per_s, 1),
            "spawns_total": self.engine.spawns_total,
            "hotkeys": st.hotkeys,
            "capture_status": self.capture.status,
            "tracking_status": self.tracking.status,
            "timeline": self._timeline[::6],
        }

    def write_report(self, path: str) -> None:
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(self.report(), f, indent=1)
