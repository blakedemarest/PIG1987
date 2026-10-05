"""Phase 1/2 probe: live webcam crops in real native windows, no Qt involved.

    python tools/phase_probe.py --seconds 4 --shots OUTDIR [--video PATH]

Phase 1 shows one window with a live crop. Phase 2 tiles the whole frame into a
grid of windows positioned so they rebuild the source image. Screenshots and
timings are written to OUTDIR.
"""
from __future__ import annotations

import argparse
import os
import sys
import time

import cv2
import mss
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from windowtear import win32  # noqa: E402
from windowtear.windows import WindowManager, WindowSpec  # noqa: E402


def open_source(video: str | None):
    if video:
        return cv2.VideoCapture(video)
    cap = cv2.VideoCapture(0, cv2.CAP_DSHOW)
    cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
    return cap


def read_bgra(cap, mirror=True):
    ok, f = cap.read()
    if not ok:
        cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
        ok, f = cap.read()
    if mirror:
        f = cv2.flip(f, 1)
    return cv2.cvtColor(f, cv2.COLOR_BGR2BGRA)


def shot(path):
    with mss.mss() as sct:
        img = np.array(sct.grab(sct.monitors[1]))
    cv2.imwrite(path, img)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=float, default=4)
    ap.add_argument("--shots", default=".")
    ap.add_argument("--video")
    ap.add_argument("--cols", type=int, default=5)
    ap.add_argument("--rows", type=int, default=4)
    ap.add_argument("--no-titles", action="store_true")
    a = ap.parse_args()
    os.makedirs(a.shots, exist_ok=True)
    win32.set_dpi_aware()
    cap = open_source(a.video)
    frame = read_bgra(cap)
    H, W = frame.shape[:2]
    wx, wy, ww, wh = win32.work_area()
    ox, oy = wx + (ww - W) // 2, wy + (wh - H) // 2 + 20

    killed = []
    wm = WindowManager(hard_max=64, on_emergency=lambda: killed.append(1))
    wm.configure(title_bars=not a.no_titles)
    print("hotkeys:", wm.register_hotkeys())
    print("insets:", wm.insets())

    # phase 1: one live crop
    t0 = time.perf_counter()
    while time.perf_counter() - t0 < a.seconds and not killed:
        frame = read_bgra(cap)
        cx, cy = W // 2 - 160, H // 2 - 200
        spec = WindowSpec(key=1, x=ox + cx, y=oy + cy, w=320, h=300, z=1, alpha=255,
                          title="motion#59611", live=True, sx=cx, sy=cy, sw=320, sh=300)
        wm.sync([spec], frame, True)
        win32.pump_messages()
    shot(os.path.join(a.shots, "phase1.png"))

    # phase 2: grid reconstruction
    times = []
    t0 = time.perf_counter()
    n = 0
    while time.perf_counter() - t0 < a.seconds and not killed:
        frame = read_bgra(cap)
        specs = []
        tw, th = W // a.cols, H // a.rows
        for r in range(a.rows):
            for c in range(a.cols):
                sx, sy = c * tw, r * th
                specs.append(WindowSpec(key=100 + r * a.cols + c, x=ox + sx, y=oy + sy, w=tw, h=th,
                                        z=r * a.cols + c, alpha=255, title=f"motion#{59611 + n + r * 7 + c}",
                                        live=True, sx=sx, sy=sy, sw=tw, sh=th))
        t = time.perf_counter()
        wm.sync(specs, frame, True)
        times.append((time.perf_counter() - t) * 1000)
        win32.pump_messages()
        n += 1
    shot(os.path.join(a.shots, "phase2.png"))
    print(f"phase2 frames={n} sync_ms mean={np.mean(times):.2f} p95={np.percentile(times, 95):.2f} "
          f"windows={wm.visible_count} created={wm.created_total}")
    destroyed = wm.destroy_all()
    print("destroyed", destroyed, "killed_by_hotkey", bool(killed))
    wm.shutdown()
    cap.release()


if __name__ == "__main__":
    main()
