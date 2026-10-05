"""Entry point.

    python -m windowtear                         webcam, default config
    python -m windowtear --preset reference      load presets/reference.json
    python -m windowtear --source file:clip.mp4  play a video file
    python -m windowtear --set max_windows=40 --set mode=explosion

Autotest (used for verification and tuning):
    python -m windowtear --source file:clip.mp4 --autotest 20 --shots out/ --shot-interval 1.0
        --script "6:mode=explosion;10:mode=auto"
"""
from __future__ import annotations

import argparse
import atexit
import logging
import os
import signal
import sys
import threading
import time


def _setup_logging(root: str) -> None:
    logdir = os.path.join(root, "logs")
    os.makedirs(logdir, exist_ok=True)
    handlers = [logging.FileHandler(os.path.join(logdir, "windowtear.log"), encoding="utf-8")]
    if sys.stderr is not None:
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s",
                        handlers=handlers)


def _parse_script(text: str) -> list[tuple[float, str, str]]:
    out = []
    for part in filter(None, (s.strip() for s in text.split(";"))):
        t, kv = part.split(":", 1)
        k, v = kv.split("=", 1)
        out.append((float(t), k.strip(), v.strip()))
    return sorted(out)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="windowtear")
    ap.add_argument("--config", help="config JSON (default config/default.json)")
    ap.add_argument("--preset", help="preset name or path")
    ap.add_argument("--source", help="webcam:INDEX | file:PATH | spout[:SENDER]")
    ap.add_argument("--set", action="append", default=[], help="key=value parameter override")
    ap.add_argument("--autotest", type=float, help="run N seconds, then write a report and exit")
    ap.add_argument("--shots", help="screenshot folder for --autotest")
    ap.add_argument("--shot-interval", type=float, default=1.0)
    ap.add_argument("--shot-start", type=float, default=2.0)
    ap.add_argument("--script", default="", help="timed parameter changes 't:key=value;...'")
    ap.add_argument("--hide-panel", action="store_true")
    a = ap.parse_args(argv)

    from .params import app_root, load_params

    root = app_root()
    _setup_logging(root)
    log = logging.getLogger("windowtear")

    params = load_params(a.config, a.preset)
    if a.source:
        kind, _, val = a.source.partition(":")
        if kind == "webcam":
            params.set("source_type", "webcam", notify=False)
            if val:
                params.set("camera_index", int(val), notify=False)
        elif kind == "file":
            params.set("source_type", "file", notify=False)
            params.set("video_path", os.path.abspath(val), notify=False)
        elif kind == "spout":
            params.set("source_type", "spout", notify=False)
            params.set("spout_sender", val, notify=False)
    for kv in a.set:
        k, v = kv.split("=", 1)
        params.set(k.strip(), v.strip(), notify=False)

    from PySide6 import QtCore, QtWidgets

    from .app import App

    qapp = QtWidgets.QApplication(sys.argv[:1])
    qapp.setApplicationName("WINDOW TEAR")
    app = App(params, autotest={} if a.autotest else None)
    qapp.aboutToQuit.connect(app.shutdown)
    atexit.register(app.shutdown)
    signal.signal(signal.SIGINT, lambda *_: qapp.quit())
    app.start(show_panel=not a.hide_panel)

    if a.autotest:
        t0 = time.perf_counter()
        for t, k, v in _parse_script(a.script):
            QtCore.QTimer.singleShot(int(t * 1000), lambda k=k, v=v: params.set(k, v))
        shots_done = threading.Event()
        if a.shots:
            os.makedirs(a.shots, exist_ok=True)

            def shooter():
                import cv2
                import mss
                import numpy as np

                i = 0
                with mss.MSS() as sct:
                    next_t = t0 + a.shot_start
                    while time.perf_counter() - t0 < a.autotest - 0.3:
                        if time.perf_counter() >= next_t:
                            img = np.array(sct.grab(sct.monitors[1]))
                            cv2.imwrite(os.path.join(a.shots, f"shot_{i:03d}_{time.perf_counter() - t0:05.1f}s.png"), img)
                            i += 1
                            next_t += a.shot_interval
                        time.sleep(0.01)
                shots_done.set()

            threading.Thread(target=shooter, daemon=True).start()

        def finish():
            shots_done.wait(3.0)
            out = a.shots or os.path.join(root, "logs")
            app.write_report(os.path.join(out, "report.json"))
            log.info("autotest finished")
            qapp.quit()

        QtCore.QTimer.singleShot(int(a.autotest * 1000), finish)

    code = qapp.exec()
    app.shutdown()
    return code


if __name__ == "__main__":
    sys.exit(main())
