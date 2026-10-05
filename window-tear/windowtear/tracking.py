"""TrackingManager: MediaPipe face / pose / hand landmarks on a worker thread.

The worker always processes the newest submitted frame and drops the rest, so
tracking never builds latency. Landmarks are returned in source-frame pixels.
MediaPipe's Python GPU delegate is not available on Windows; the XNNPACK CPU path
measured ~5 ms (face) + ~8 ms (pose) + ~7 ms (hands) per 640 px frame here.
"""
from __future__ import annotations

import logging
import os
import threading
import time
from dataclasses import dataclass, field
from typing import Optional

import cv2
import numpy as np

log = logging.getLogger(__name__)


@dataclass(slots=True)
class TrackResult:
    frame_index: int
    t: float
    w: int
    h: int
    face: Optional[np.ndarray] = None  # (478, 2) source px
    pose: Optional[np.ndarray] = None  # (33, 3) x, y, visibility
    hands: list = field(default_factory=list)  # list of (21, 2)
    person: Optional[np.ndarray] = None  # uint8 0..255 person mask at tracking resolution
    ms: float = 0.0


class TrackingManager:
    def __init__(self, params, models_dir: str):
        self.params = params
        self.models_dir = models_dir
        self._cond = threading.Condition()
        self._pending = None
        self._result: Optional[TrackResult] = None
        self._running = False
        self._thread: Optional[threading.Thread] = None
        self.status = "stopped"
        self.fps = 0.0
        self.ms = 0.0
        self._face = self._pose = self._hands = self._seg = None
        self._ts = 0

    def start(self) -> None:
        if self._thread is not None:
            return
        self._running = True
        self._thread = threading.Thread(target=self._run, name="Tracking", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._running = False
        with self._cond:
            self._cond.notify_all()
        if self._thread is not None:
            self._thread.join(timeout=3.0)
            self._thread = None

    def submit(self, frame) -> None:
        with self._cond:
            self._pending = frame
            self._cond.notify()

    def result(self) -> Optional[TrackResult]:
        return self._result

    # ---- models --------------------------------------------------------
    def _make(self, kind: str):
        from mediapipe.tasks.python import BaseOptions
        from mediapipe.tasks.python import vision as v

        path = os.path.join(self.models_dir, {
            "face": "face_landmarker.task",
            "pose": "pose_landmarker_lite.task",
            "hands": "hand_landmarker.task",
            "person": "selfie_segmenter.tflite",
        }[kind])
        if not os.path.isfile(path):
            raise FileNotFoundError(path)
        base = BaseOptions(model_asset_path=path)
        mode = v.RunningMode.VIDEO
        if kind == "face":
            return v.FaceLandmarker.create_from_options(
                v.FaceLandmarkerOptions(base_options=base, running_mode=mode, num_faces=1,
                                        min_face_detection_confidence=0.4, min_tracking_confidence=0.4))
        if kind == "person":
            return v.ImageSegmenter.create_from_options(
                v.ImageSegmenterOptions(base_options=base, running_mode=mode, output_confidence_masks=True,
                                        output_category_mask=False))
        if kind == "pose":
            return v.PoseLandmarker.create_from_options(
                v.PoseLandmarkerOptions(base_options=base, running_mode=mode, num_poses=1))
        return v.HandLandmarker.create_from_options(
            v.HandLandmarkerOptions(base_options=base, running_mode=mode, num_hands=2,
                                    min_hand_detection_confidence=0.4, min_tracking_confidence=0.4))

    def _run(self) -> None:
        import mediapipe as mp

        self.status = "loading models"
        try:
            self._face = self._make("face")
            self._pose = self._make("pose")
            self._hands = self._make("hands")
        except Exception as e:
            self.status = f"error: {e}"
            log.exception("tracking models failed to load")
            return
        try:
            self._seg = self._make("person")
        except Exception:
            log.exception("person segmenter unavailable; crops will not be limited to the person")
        self.status = "running"
        n = 0
        t_rate = time.perf_counter()
        last_index = -1
        while self._running:
            with self._cond:
                while self._running and (self._pending is None or self._pending.index == last_index):
                    self._cond.wait(0.1)
                frame = self._pending
            if not self._running or frame is None:
                break
            last_index = frame.index
            p = self.params
            t0 = time.perf_counter()
            H, W = frame.h, frame.w
            tw = min(W, max(64, int(p.track_width)))
            th = max(2, int(round(H * tw / W)))
            small = cv2.resize(frame.bgra, (tw, th), interpolation=cv2.INTER_AREA)
            rgb = np.ascontiguousarray(cv2.cvtColor(small, cv2.COLOR_BGRA2RGB))
            img = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
            self._ts = max(self._ts + 1, int(frame.t * 1000))
            res = TrackResult(frame.index, frame.t, W, H)
            scale = np.array([W, H], np.float32)
            try:
                if p.face_tracking:
                    r = self._face.detect_for_video(img, self._ts)
                    if r.face_landmarks:
                        res.face = np.array([(l.x, l.y) for l in r.face_landmarks[0]], np.float32) * scale
                if p.body_tracking:
                    r = self._pose.detect_for_video(img, self._ts)
                    if r.pose_landmarks:
                        lm = r.pose_landmarks[0]
                        res.pose = np.array([(l.x * W, l.y * H, l.visibility or 0.0) for l in lm], np.float32)
                if p.hand_tracking:
                    r = self._hands.detect_for_video(img, self._ts)
                    for hl in r.hand_landmarks:
                        res.hands.append(np.array([(l.x, l.y) for l in hl], np.float32) * scale)
                if p.person_segmentation and self._seg is not None:
                    r = self._seg.segment_for_video(img, self._ts)
                    if r.confidence_masks:
                        m = r.confidence_masks[0].numpy_view()
                        res.person = (np.clip(m.reshape(m.shape[0], m.shape[1]), 0, 1) * 255).astype(np.uint8)
            except Exception:
                log.exception("tracking inference failed")
            res.ms = (time.perf_counter() - t0) * 1000
            self.ms = res.ms
            self._result = res
            n += 1
            now = time.perf_counter()
            if now - t_rate >= 1.0:
                self.fps = n / (now - t_rate)
                n, t_rate = 0, now
        for m in (self._face, self._pose, self._hands, self._seg):
            try:
                if m is not None:
                    m.close()
            except Exception:
                pass
