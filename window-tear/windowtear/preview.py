"""DebugPreview: the source frame with tracking, motion and crop overlays."""
from __future__ import annotations

import cv2
import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets

from .regions import FACE_OVAL

KIND_COLORS = {  # BGR
    "face": (60, 220, 60), "feature": (60, 255, 255), "hand": (255, 160, 40), "body": (255, 80, 200),
    "tile": (120, 120, 120), "trail": (200, 200, 255), "motion": (60, 60, 255), "explore": (255, 255, 255),
}


class DebugPreview(QtWidgets.QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.setWindowTitle("WINDOW TEAR debug")
        self.setStyleSheet("background:#000")
        self.label = QtWidgets.QLabel()
        self.label.setAlignment(QtCore.Qt.AlignCenter)
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.label)
        self.resize(560, 340)
        self._img = None

    def closeEvent(self, e) -> None:
        self.app.params.set("show_preview", False)
        super().closeEvent(e)

    def update_view(self, frame, track, motion, engine) -> None:
        if frame is None or not self.isVisible():
            return
        p = self.app.params
        W, H = frame.w, frame.h
        tw = max(160, self.label.width())
        s = tw / W
        th = int(H * s)
        img = cv2.resize(frame.bgra, (tw, th), interpolation=cv2.INTER_AREA)

        def R(r, color, thick=1):
            x, y, w, h = r
            cv2.rectangle(img, (int(x * s), int(y * s)), (int((x + w) * s), int((y + h) * s)), color, thick)

        if p.show_crops:
            for f in engine.frags.values():
                R(f.src, KIND_COLORS.get(f.kind, (255, 255, 255)) + (255,), 1)
        if p.show_motion and motion is not None:
            if motion.mask is not None:
                m = cv2.resize(motion.mask * 255, (tw, th), interpolation=cv2.INTER_NEAREST)
                img[..., 2] = np.maximum(img[..., 2], (m * 0.5).astype(np.uint8))
            for b in motion.blobs:
                R(b.rect, (0, 0, 255, 255), 2)
                x, y, w, h = b.rect
                c = (int((x + w / 2) * s), int((y + h / 2) * s))
                cv2.arrowedLine(img, c, (int(c[0] + b.flow[0] * s * 6), int(c[1] + b.flow[1] * s * 6)),
                                (0, 255, 255, 255), 1)
        if p.show_landmarks and track is not None:
            if track.face is not None:
                for x, y in track.face[::3]:
                    cv2.circle(img, (int(x * s), int(y * s)), 1, (60, 255, 60, 255), -1)
                pts = (track.face[FACE_OVAL] * s).astype(np.int32)
                cv2.polylines(img, [pts], True, (60, 255, 60, 255), 1)
            if track.pose is not None:
                for x, y, v in track.pose:
                    if v > 0.5:
                        cv2.circle(img, (int(x * s), int(y * s)), 3, (255, 80, 200, 255), -1)
            for hand in track.hands:
                for x, y in hand:
                    cv2.circle(img, (int(x * s), int(y * s)), 2, (255, 160, 40, 255), -1)
        cv2.putText(img, f"{engine.mode}  chaos {engine.chaos:.2f}  energy {engine.motion_energy:.2f}",
                    (6, 16), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 255, 255, 255), 1, cv2.LINE_AA)
        self._img = np.ascontiguousarray(img)
        q = QtGui.QImage(self._img.data, tw, th, tw * 4, QtGui.QImage.Format_ARGB32)
        self.label.setPixmap(QtGui.QPixmap.fromImage(q))
