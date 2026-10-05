"""Micro-benchmark for the native window layer: blit cost, move cost, title cost."""
import os, sys, time
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from windowtear import win32
from windowtear.windows import WindowManager, WindowSpec

win32.set_dpi_aware()
N = int(sys.argv[1]) if len(sys.argv) > 1 else 60
frame = np.random.randint(0, 255, (720, 1280, 4), np.uint8)
wm = WindowManager(hard_max=N + 4)
wm.configure(title_bars=True)
def specs(dx=0, title_n=0, sz=160):
    out = []
    for i in range(N):
        x, y = (i % 10) * 120, (i // 10) * 110
        out.append(WindowSpec(key=i, x=200 + x + dx, y=150 + y, w=sz, h=int(sz*0.75), z=i, alpha=255,
                              title=f"motion#{59611 + i + title_n}", live=True, sx=x, sy=y, sw=sz, sh=int(sz*0.75)))
    return out
wm.sync(specs(), frame, True); win32.pump_messages()
def bench(name, fn, reps=60):
    ts = []
    for k in range(reps):
        t = time.perf_counter(); fn(k); ts.append((time.perf_counter() - t) * 1000); win32.pump_messages()
    print(f"{name:28s} mean {np.mean(ts):6.2f} ms  p95 {np.percentile(ts,95):6.2f} ms  per-window {np.mean(ts)/N*1000:6.1f} us")
bench("static, live blit only", lambda k: wm.sync(specs(), frame, True))
bench("static, no new frame", lambda k: wm.sync(specs(), frame, False))
bench("move all + blit", lambda k: wm.sync(specs(dx=k % 7), frame, True))
bench("titles change + blit", lambda k: wm.sync(specs(title_n=k), frame, True))
bench("resize all + blit", lambda k: wm.sync(specs(sz=150 + k % 20), frame, True))
wm.configure(smooth=True)
bench("static, HALFTONE blit", lambda k: wm.sync(specs(), frame, True))
wm.shutdown()
