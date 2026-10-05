"""CaptureManager: webcam, video file or Spout input on a background thread.

Frames are published as new BGRA arrays (never overwritten in place), so any
consumer can keep a reference to an older frame safely.
"""
from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from typing import Optional

import cv2
import numpy as np

log = logging.getLogger(__name__)


@dataclass(slots=True)
class Frame:
    index: int
    t: float  # perf_counter at capture
    bgra: np.ndarray  # H x W x 4 uint8, C-contiguous

    @property
    def w(self) -> int:
        return self.bgra.shape[1]

    @property
    def h(self) -> int:
        return self.bgra.shape[0]


def camera_names() -> list[str]:
    try:
        from pygrabber.dshow_graph import FilterGraph

        return list(FilterGraph().get_input_devices())
    except Exception:  # pragma: no cover - pygrabber missing or COM failure
        return []


def parse_resolution(res: str) -> tuple[int, int]:
    w, h = res.lower().split("x")
    return int(w), int(h)


def fit_box(w: int, h: int, bw: int, bh: int) -> tuple[int, int]:
    """Scale (w, h) down to fit inside (bw, bh); width kept a multiple of 2."""
    s = min(1.0, bw / w, bh / h)
    return max(2, int(w * s) // 2 * 2), max(2, int(h * s) // 2 * 2)


class _Webcam:
    def __init__(self, index: int, res: tuple[int, int], fps: int):
        self.cap = cv2.VideoCapture(index, cv2.CAP_DSHOW)
        if not self.cap.isOpened():
            raise RuntimeError(f"camera {index} could not be opened")
        self.cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
        self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, res[0])
        self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, res[1])
        self.cap.set(cv2.CAP_PROP_FPS, fps)
        self.cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        self.paced = False
        self.fps = self.cap.get(cv2.CAP_PROP_FPS) or 30.0

    def read(self):
        return self.cap.read()

    def release(self):
        self.cap.release()


class _VideoFile:
    def __init__(self, path: str, loop: bool):
        self.cap = cv2.VideoCapture(path)
        if not self.cap.isOpened():
            raise RuntimeError(f"video file could not be opened: {path}")
        self.loop = loop
        self.paced = True
        self.fps = self.cap.get(cv2.CAP_PROP_FPS) or 30.0
        if not (1.0 <= self.fps <= 240.0):
            self.fps = 30.0

    def read(self):
        ok, img = self.cap.read()
        if not ok and self.loop:
            self.cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
            ok, img = self.cap.read()
        return ok, img

    def release(self):
        self.cap.release()


class _Spout:
    """Spout receiver (optional: needs `pip install SpoutGL glfw`)."""

    def __init__(self, sender: str):
        import glfw  # type: ignore
        import SpoutGL  # type: ignore
        from OpenGL import GL  # type: ignore

        self.GL = GL
        if not glfw.init():
            raise RuntimeError("glfw init failed")
        glfw.window_hint(glfw.VISIBLE, glfw.FALSE)
        self.glfw = glfw
        self.win = glfw.create_window(64, 64, "spout", None, None)
        glfw.make_context_current(self.win)
        self.rx = SpoutGL.SpoutReceiver()
        if sender:
            self.rx.setReceiverName(sender)
        self.buf = None
        self.paced = False
        self.fps = 60.0
        self.SpoutGL = SpoutGL

    def read(self):
        self.glfw.make_context_current(self.win)
        result = self.rx.receiveImage(self.buf, self.GL.GL_RGBA, False, 0)
        if self.rx.isUpdated():
            w, h = self.rx.getSenderWidth(), self.rx.getSenderHeight()
            self.buf = np.zeros((h, w, 4), np.uint8)
            return False, None
        if not result or self.buf is None or not self.rx.isFrameNew():
            time.sleep(0.002)
            return False, None
        return True, cv2.cvtColor(self.buf, cv2.COLOR_RGBA2BGR)

    def release(self):
        try:
            self.rx.releaseReceiver()
            self.glfw.destroy_window(self.win)
        except Exception:
            pass


class CaptureManager:
    """Owns the capture thread. Restart it after changing any SOURCE parameter."""

    def __init__(self, params):
        self.params = params
        self._lock = threading.Lock()
        self._latest: Optional[Frame] = None
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self.status = "stopped"
        self.fps = 0.0
        self.source_size = (0, 0)
        self._index = 0

    # ---- control -------------------------------------------------------
    def start(self) -> None:
        self.stop()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, args=(self._stop,), name="Capture", daemon=True)
        self.status = "opening"
        self._thread.start()

    def stop(self) -> None:
        if self._thread is not None:
            self._stop.set()
            self._thread.join(timeout=3.0)
            self._thread = None
        self.status = "stopped"

    def latest(self) -> Optional[Frame]:
        with self._lock:
            return self._latest

    # ---- thread --------------------------------------------------------
    def _open(self):
        p = self.params
        kind = p.source_type
        if kind == "file":
            if not p.video_path:
                raise RuntimeError("no video file selected")
            return _VideoFile(p.video_path, p.loop_video)
        if kind == "spout":
            try:
                return _Spout(p.spout_sender)
            except ImportError as e:
                raise RuntimeError("Spout needs: pip install SpoutGL glfw PyOpenGL") from e
        return _Webcam(p.camera_index, parse_resolution(p.resolution), 60)

    def _run(self, stop: threading.Event) -> None:
        try:
            src = self._open()
        except Exception as e:
            self.status = f"error: {e}"
            log.error("capture open failed: %s", e)
            return
        self.status = "running"
        n = 0
        t_rate = time.perf_counter()
        next_t = time.perf_counter()
        try:
            while not stop.is_set():
                ok, img = src.read()
                if not ok or img is None:
                    if isinstance(src, _VideoFile) and not src.loop:
                        self.status = "ended"
                        time.sleep(0.05)
                        continue
                    time.sleep(0.005)
                    continue
                p = self.params
                bw, bh = parse_resolution(p.resolution)
                h, w = img.shape[:2]
                tw, th = fit_box(w, h, bw, bh)
                if (tw, th) != (w, h):
                    img = cv2.resize(img, (tw, th), interpolation=cv2.INTER_AREA)
                if p.mirror:
                    img = cv2.flip(img, 1)
                bgra = cv2.cvtColor(img, cv2.COLOR_BGR2BGRA)
                if src.paced:
                    period = 1.0 / (src.fps * max(0.05, p.video_speed))
                    next_t += period
                    delay = next_t - time.perf_counter()
                    if delay > 0:
                        stop.wait(delay)
                    elif delay < -0.25:
                        next_t = time.perf_counter()
                self._index += 1
                frame = Frame(self._index, time.perf_counter(), bgra)
                with self._lock:
                    self._latest = frame
                self.source_size = (frame.w, frame.h)
                n += 1
                now = time.perf_counter()
                if now - t_rate >= 1.0:
                    self.fps = n / (now - t_rate)
                    n, t_rate = 0, now
        except Exception as e:
            self.status = f"error: {e}"
            log.exception("capture failed")
        finally:
            src.release()
