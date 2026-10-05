"""Native fragment windows.

WindowManager owns a pool of real Win32 top-level windows and turns a list of
WindowSpec (the desired state for this frame) into Win32 calls.

Measured on the target machine, every window-manager operation is expensive and
serialized system wide: a move costs ~0.4 ms, show/hide ~1 ms, an opacity change
~0.3 ms, a z-order raise ~0.5 ms, while a StretchDIBits blit is ~0.05 ms. So sync()
is a prioritized scheduler with a time budget: kills and spawns first, then the
live tracked windows, then drift moves, opacity steps and titles. Anything that
does not fit in the budget is retried on the next pass. Pixels are always pushed.

WindowThread runs a WindowManager on its own thread with its own message loop so
the GUI and the engine never wait on the window manager, and so the emergency
hotkey destroys every fragment even if the main thread is stuck.
"""
from __future__ import annotations

import ctypes
import logging
import threading
import time
from ctypes import wintypes as wt
from dataclasses import dataclass, field
from typing import Callable, Optional

import numpy as np

from . import win32 as w

log = logging.getLogger(__name__)

FRAG_CLASS = "WindowTearFragment"
OWNER_CLASS = "WindowTearOwner"

SC_MASK = 0xFFF0
BLOCKED_SYSCOMMANDS = {0xF060, 0xF020, 0xF030, 0xF010, 0xF000}  # close, min, max, move, size
OFFSCREEN = -32000


@dataclass(slots=True)
class WindowSpec:
    """Desired state of one fragment window for the current frame."""

    key: int
    x: int  # client-area rect in desktop pixels
    y: int
    w: int
    h: int
    zseq: int  # raise order: a larger value than last applied means "bring to front"
    alpha: int  # 0..255
    title: str
    live: bool
    sx: int = 0  # live source rect inside the frame buffer
    sy: int = 0
    sw: int = 1
    sh: int = 1
    crop: Optional[np.ndarray] = None  # frozen BGRA pixels
    priority: float = 0.0  # >= 1 for tracked live windows (moves are applied first)
    bottom: bool = False  # stack below the other fragments (coverage tiles)


@dataclass
class StyleOptions:
    title_bars: bool = True
    chrome: str = "drawn"  # drawn | native | native_buttons
    bar_px: int = 22
    topmost: bool = True
    dark: bool = True
    corners: str = "round"  # round | small | square
    click_through: bool = True
    taskbar: bool = False
    smooth: bool = False
    outline: bool = False


class NativeWindow:
    __slots__ = (
        "hwnd", "hdc", "key", "visible", "pos", "size", "client", "alpha", "title",
        "zseq", "content", "fresh", "crop_id", "pending_hide", "bar_title",
    )

    def __init__(self, hwnd: int, hdc: int):
        self.hwnd = hwnd
        self.hdc = hdc
        self.key = None
        self.visible = False
        self.pos = None
        self.size = None
        self.client = (0, 0)
        self.alpha = 255
        self.title = ""
        self.zseq = -1
        self.content = None  # (buf, sx, sy, sw, sh)
        self.fresh = False
        self.crop_id = 0
        self.pending_hide = False
        self.bar_title = None  # title last drawn into the custom bar


# One wndproc per process; it dispatches to whichever manager owns the hwnd.
_REGISTRY: dict[int, "WindowManager"] = {}
_CLASSES_REGISTERED = False


def _frag_wndproc(hwnd, msg, wparam, lparam):
    try:
        if msg == w.WM_NCHITTEST:
            return w.HTCLIENT
        if msg == w.WM_NCCALCSIZE and wparam:
            mgr = _REGISTRY.get(hwnd)
            if mgr is not None and mgr.drawn:
                return 0  # client area = whole window; we draw our own title bar
        if msg == w.WM_MOUSEACTIVATE:
            return w.MA_NOACTIVATE
        if msg == w.WM_ERASEBKGND:
            return 1
        if msg == w.WM_CLOSE:
            return 0
        if msg == w.WM_SYSCOMMAND and (wparam & SC_MASK) in BLOCKED_SYSCOMMANDS:
            return 0
        if msg == w.WM_GETMINMAXINFO:
            mmi = ctypes.cast(lparam, ctypes.POINTER(w.MINMAXINFO)).contents
            mmi.ptMinTrackSize.x = 1
            mmi.ptMinTrackSize.y = 1
            return 0
        if msg == w.WM_PAINT:
            ps = w.PAINTSTRUCT()
            w.BeginPaint(hwnd, ctypes.byref(ps))
            mgr = _REGISTRY.get(hwnd)
            if mgr is not None:
                mgr._repaint(hwnd)
            w.EndPaint(hwnd, ctypes.byref(ps))
            return 0
        if msg == w.WM_KEYDOWN and wparam == w.VK_ESCAPE:
            mgr = _REGISTRY.get(hwnd)
            if mgr is not None:
                mgr.emergency()
            return 0
    except Exception:  # never let an exception escape into user32
        log.exception("fragment wndproc error")
    return w.DefWindowProcW(hwnd, msg, wparam, lparam)


def _owner_wndproc(hwnd, msg, wparam, lparam):
    try:
        if msg == w.WM_HOTKEY:
            mgr = _REGISTRY.get(hwnd)
            if mgr is not None:
                mgr.emergency()
            return 0
    except Exception:
        log.exception("owner wndproc error")
    return w.DefWindowProcW(hwnd, msg, wparam, lparam)


_FRAG_PROC = w.WNDPROC(_frag_wndproc)
_OWNER_PROC = w.WNDPROC(_owner_wndproc)


def _register_classes() -> None:
    global _CLASSES_REGISTERED
    if _CLASSES_REGISTERED:
        return
    hinst = w.GetModuleHandleW(None)
    cursor = w.LoadCursorW(None, ctypes.c_void_p(w.IDC_ARROW))
    for name, proc, style in ((FRAG_CLASS, _FRAG_PROC, w.CS_OWNDC), (OWNER_CLASS, _OWNER_PROC, 0)):
        wc = w.WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(w.WNDCLASSEXW)
        wc.style = style
        wc.lpfnWndProc = proc
        wc.hInstance = hinst
        wc.hCursor = cursor
        wc.hbrBackground = None
        wc.lpszClassName = name
        if not w.RegisterClassExW(ctypes.byref(wc)):
            err = ctypes.get_last_error()
            if err != 1410:  # ERROR_CLASS_ALREADY_EXISTS
                raise ctypes.WinError(err)
    _CLASSES_REGISTERED = True


def _h(v) -> ctypes.c_void_p:
    return ctypes.c_void_p(v)


SWP_BASE = w.SWP_NOACTIVATE | w.SWP_NOOWNERZORDER | w.SWP_NOSENDCHANGING


class WindowManager:
    """Pool of native fragment windows. Single-threaded: use from the creating thread."""

    def __init__(self, hard_max: int = 200, on_emergency: Optional[Callable[[], None]] = None):
        _register_classes()
        self.hard_max = int(hard_max)
        self.on_emergency = on_emergency
        self.style = StyleOptions()
        self.anchor_hwnd: Optional[int] = None  # keep fragments directly below this window
        self.move_eps = 1
        self.size_eps = 2
        self.alpha_step = 10
        self.hinst = w.GetModuleHandleW(None)
        self.pool: list[NativeWindow] = []
        self.free: list[NativeWindow] = []  # hidden and idle
        self.by_key: dict[int, NativeWindow] = {}
        self.by_hwnd: dict[int, NativeWindow] = {}
        self.stack: list[int] = []  # our windows, top to bottom, as last applied
        self.bmi = w.make_bitmapinfo()
        self._insets = None
        self._outline_brush = w.CreateSolidBrush(0x00FFFFFF)
        self._font = None
        self._font_px = 0
        self._bar_brushes = {}
        self.created_total = 0
        self.killed = False
        self.stats = {"ops": 0, "op_ms": 0.0, "blits": 0, "deferred": 0, "shown": 0, "hidden": 0}
        self.owner = w.CreateWindowExW(
            w.WS_EX_TOOLWINDOW, OWNER_CLASS, "WindowTearOwner", w.WS_POPUP,
            0, 0, 1, 1, None, None, self.hinst, None,
        )
        if not self.owner:
            raise ctypes.WinError(ctypes.get_last_error())
        _REGISTRY[self.owner] = self
        self._hotkeys: list[int] = []

    # ---- emergency -----------------------------------------------------
    def emergency(self) -> None:
        """Destroy every fragment right now, then tell the owner."""
        self.destroy_all()
        self.killed = True
        if self.on_emergency:
            self.on_emergency()

    # ---- styles --------------------------------------------------------
    def _styles(self) -> tuple[int, int]:
        s = self.style
        style = w.WS_POPUP | w.WS_CLIPSIBLINGS
        if s.title_bars:
            style |= w.WS_CAPTION  # drawn: caption style only for the DWM shadow; NCCALCSIZE removes it
            if s.chrome == "native_buttons":
                style |= w.WS_SYSMENU | w.WS_MINIMIZEBOX | w.WS_MAXIMIZEBOX
        ex = w.WS_EX_LAYERED | w.WS_EX_NOACTIVATE
        if s.topmost:
            ex |= w.WS_EX_TOPMOST
        if s.click_through:
            ex |= w.WS_EX_TRANSPARENT
        if s.taskbar:
            ex |= w.WS_EX_APPWINDOW
        elif not s.title_bars:
            ex |= w.WS_EX_TOOLWINDOW
        return style, ex

    def _apply_dwm(self, hwnd: int) -> None:
        s = self.style
        w.dwm_set_int(hwnd, w.DWMWA_TRANSITIONS_FORCEDISABLED, 1)
        w.dwm_set_int(hwnd, w.DWMWA_USE_IMMERSIVE_DARK_MODE, 1 if s.dark else 0)
        corner = {"round": w.DWMWCP_ROUND, "small": w.DWMWCP_ROUNDSMALL, "square": w.DWMWCP_DONOTROUND}
        w.dwm_set_int(hwnd, w.DWMWA_WINDOW_CORNER_PREFERENCE, corner.get(s.corners, w.DWMWCP_ROUND))

    def configure(self, **kw) -> None:
        """Change window styling. Existing windows are restyled in place."""
        changed = {k: v for k, v in kw.items() if hasattr(self.style, k) and getattr(self.style, k) != v}
        if not changed:
            return
        for k, v in changed.items():
            setattr(self.style, k, v)
        if "taskbar" in changed:
            self.destroy_all()  # ownership cannot be changed safely in place
            return
        style, ex = self._styles()
        self._insets = None
        for win in self.pool:
            w.SetWindowLongPtrW(win.hwnd, w.GWL_STYLE, style | (0x10000000 if win.visible else 0))
            w.SetWindowLongPtrW(win.hwnd, w.GWL_EXSTYLE, ex)
            self._apply_dwm(win.hwnd)
            after = w.HWND_TOPMOST if self.style.topmost else w.HWND_NOTOPMOST
            w.SetWindowPos(win.hwnd, _h(after), 0, 0, 0, 0,
                           w.SWP_NOMOVE | w.SWP_NOSIZE | w.SWP_NOACTIVATE | w.SWP_FRAMECHANGED)
            win.pos = None
            win.size = None
            win.bar_title = None
            if win.content is not None:
                self._paint(win)
        if "smooth" in changed:
            mode = w.HALFTONE if self.style.smooth else w.COLORONCOLOR
            for win in self.pool:
                w.SetStretchBltMode(win.hdc, mode)
                w.SetBrushOrgEx(win.hdc, 0, 0, None)

    @property
    def drawn(self) -> bool:
        return self.style.title_bars and self.style.chrome == "drawn"

    def insets(self) -> tuple[int, int, int, int]:
        """(left, top, right, bottom) chrome thickness around the content for the current style."""
        if self.drawn:
            return (0, int(self.style.bar_px), 0, 0)
        if self._insets is None:
            tmp = None
            if self.pool:
                hwnd = self.pool[0].hwnd
            else:
                tmp = hwnd = self._create_raw()
            wx, wy, ww, wh = w.window_rect(hwnd)
            cx, cy, cw, ch = w.client_rect_screen(hwnd)
            self._insets = (cx - wx, cy - wy, (wx + ww) - (cx + cw), (wy + wh) - (cy + ch))
            if tmp is not None:
                _REGISTRY.pop(tmp, None)
                w.DestroyWindow(tmp)
        return self._insets

    # ---- pool ----------------------------------------------------------
    def _create_raw(self) -> int:
        style, ex = self._styles()
        owner = None if self.style.taskbar else self.owner
        hwnd = w.CreateWindowExW(
            ex, FRAG_CLASS, "", style, OFFSCREEN, OFFSCREEN, 160, 120, owner, None, self.hinst, None
        )
        if not hwnd:
            raise ctypes.WinError(ctypes.get_last_error())
        _REGISTRY[hwnd] = self
        self._apply_dwm(hwnd)
        w.SetLayeredWindowAttributes(hwnd, 0, 255, w.LWA_ALPHA)
        return hwnd

    def _create_window(self) -> Optional[NativeWindow]:
        if len(self.pool) >= self.hard_max:
            return None
        hwnd = self._create_raw()
        hdc = w.GetDC(hwnd)  # CS_OWNDC: this DC belongs to the window for its lifetime
        w.SetStretchBltMode(hdc, w.HALFTONE if self.style.smooth else w.COLORONCOLOR)
        w.SetBrushOrgEx(hdc, 0, 0, None)
        win = NativeWindow(hwnd, hdc)
        self.pool.append(win)
        self.by_hwnd[hwnd] = win
        self.created_total += 1
        return win

    def prewarm(self, n: int) -> int:
        n = min(n, self.hard_max)
        while len(self.pool) < n:
            win = self._create_window()
            if win is None:
                break
            self.free.append(win)
        return len(self.pool)

    # ---- per-frame sync ------------------------------------------------
    def sync(self, specs: list[WindowSpec], frame: Optional[np.ndarray], frame_new: bool,
             budget_ms: float = 12.0) -> None:
        """Move the pool toward `specs`, spending at most ~budget_ms on window-manager calls."""
        self.killed = False
        t_start = time.perf_counter()
        deadline = t_start + budget_ms / 1000.0
        wanted = {s.key for s in specs}

        # release windows whose fragment is gone; they stay visible until hidden or reused
        for key, win in list(self.by_key.items()):
            if key not in wanted:
                del self.by_key[key]
                win.key = None
                win.content = None
                win.pending_hide = win.visible
                if not win.visible:
                    self.free.append(win)

        reusable = [win for win in self.pool if win.pending_hide and win.key is None]
        active: list[tuple[WindowSpec, NativeWindow]] = []
        unassigned: list[WindowSpec] = []
        for s in specs:
            win = self.by_key.get(s.key)
            if win is None:
                unassigned.append(s)
            else:
                active.append((s, win))
        # spawn order: oldest request first so raises keep the right stacking
        unassigned.sort(key=lambda s: s.zseq)
        for s in unassigned:
            if reusable:
                win = reusable.pop()  # visible and released: a move is cheaper than hide + show
                win.pending_hide = False
            elif self.free:
                win = self.free.pop()
            else:
                win = self._create_window()
                if win is None:
                    continue
            win.key = s.key
            win.fresh = True
            win.crop_id = 0
            self.by_key[s.key] = win
            active.append((s, win))

        L, T, R, B = self.insets()
        ops: list[tuple[float, int, Callable[[], None]]] = []  # (priority, tiebreak, fn)

        for win in reusable:  # released and not reused: hide
            ops.append((0.0, 0, lambda win=win: self._hide(win)))

        for s, win in active:
            cw, ch = max(1, s.w), max(1, s.h)
            pos = (s.x - L, s.y - T)
            size = (cw + L + R, ch + T + B)
            a = max(0, min(255, int(s.alpha)))
            new = not win.visible
            need_alpha = a != win.alpha and (new or abs(a - win.alpha) >= self.alpha_step or a in (0, 255))
            if new:
                # alpha first so a recycled window never flashes at its old opacity
                ops.append((1.0, s.zseq, lambda s=s, win=win, pos=pos, size=size, a=a, na=need_alpha:
                            self._show(s, win, pos, size, a if na else None)))
                continue
            move = win.pos is None or abs(pos[0] - win.pos[0]) > self.move_eps or abs(pos[1] - win.pos[1]) > self.move_eps
            resize = win.size is None or abs(size[0] - win.size[0]) > self.size_eps or abs(size[1] - win.size[1]) > self.size_eps
            raise_ = s.zseq > win.zseq
            if move or resize or raise_:
                err = 0.0
                if win.pos is not None:
                    err = abs(pos[0] - win.pos[0]) + abs(pos[1] - win.pos[1])
                if s.priority >= 1:
                    prio = 2.0
                elif raise_:
                    prio = 3.0
                else:
                    prio = 4.0 + 1.0 / (1.0 + err)
                ops.append((prio, s.zseq, lambda s=s, win=win, pos=pos, size=size, mv=move or resize, rz=raise_:
                            self._geometry(s, win, pos, size, mv, rz)))
            if need_alpha:
                ops.append((5.0 + 1.0 / (1.0 + abs(a - win.alpha)), 0, lambda win=win, a=a: self._alpha(win, a)))
            if self.style.title_bars and not self.drawn and s.title != win.title:
                ops.append((6.0, 0, lambda win=win, t=s.title: self._title(win, t)))

        ops.sort(key=lambda o: (o[0], o[1]))
        done = 0
        for prio, _, fn in ops:
            if done and time.perf_counter() > deadline and prio >= 1.0:
                break
            fn()
            done += 1
        self.stats["deferred"] = len(ops) - done
        self.stats["ops"] += done
        self.stats["op_ms"] = (time.perf_counter() - t_start) * 1000.0

        # pixels: always, they are cheap
        drawn = self.drawn
        for s, win in active:
            if not win.visible:
                continue
            if drawn and (win.fresh or win.bar_title != s.title):
                win.title = s.title
                self._draw_bar(win)
            cw, ch = win.client
            if s.live:
                if frame is None:
                    continue
                c = win.content
                if frame_new or win.fresh or c is None or c[0] is not frame or c[1:] != (s.sx, s.sy, s.sw, s.sh):
                    win.content = (frame, s.sx, s.sy, s.sw, s.sh)
                    self._paint(win)
            elif s.crop is not None:
                cid = id(s.crop)
                if win.fresh or win.crop_id != cid:
                    win.crop_id = cid
                    win.content = (s.crop, 0, 0, s.crop.shape[1], s.crop.shape[0])
                    self._paint(win)
            win.fresh = False

    # ---- ops -----------------------------------------------------------
    def _insert_after(self, s: WindowSpec, win: NativeWindow) -> int:
        if s.bottom and self.stack:
            below = [h for h in self.stack if h != win.hwnd]
            if below:
                return below[-1]
        if self.anchor_hwnd:
            return self.anchor_hwnd
        return w.HWND_TOPMOST if self.style.topmost else w.HWND_TOP

    def _restack(self, s: WindowSpec, win: NativeWindow) -> None:
        if win.hwnd in self.stack:
            self.stack.remove(win.hwnd)
        if s.bottom:
            self.stack.append(win.hwnd)
        else:
            self.stack.insert(0, win.hwnd)
        win.zseq = s.zseq

    def _show(self, s: WindowSpec, win: NativeWindow, pos, size, alpha) -> None:
        if alpha is not None:
            self._alpha(win, alpha)
        after = self._insert_after(s, win)
        w.SetWindowPos(win.hwnd, _h(after), pos[0], pos[1], size[0], size[1], SWP_BASE | w.SWP_SHOWWINDOW)
        win.pos, win.size = pos, size
        L, T, R, B = self.insets()
        win.client = (size[0] - L - R, size[1] - T - B)
        win.visible = True
        win.fresh = True
        self._restack(s, win)
        if self.style.title_bars and not self.drawn and s.title != win.title:
            self._title(win, s.title)
        self.stats["shown"] += 1

    def _geometry(self, s: WindowSpec, win: NativeWindow, pos, size, mv: bool, rz: bool) -> None:
        flags = SWP_BASE
        if not mv:
            flags |= w.SWP_NOMOVE | w.SWP_NOSIZE
        after = 0
        if rz:
            after = self._insert_after(s, win)
        else:
            flags |= w.SWP_NOZORDER
        w.SetWindowPos(win.hwnd, _h(after), pos[0], pos[1], size[0], size[1], flags)
        if mv:
            if size != win.size:
                L, T, R, B = self.insets()
                win.client = (size[0] - L - R, size[1] - T - B)
                win.fresh = True  # repaint at the new size
            win.pos, win.size = pos, size
        if rz:
            self._restack(s, win)

    def _alpha(self, win: NativeWindow, a: int) -> None:
        w.SetLayeredWindowAttributes(win.hwnd, 0, a, w.LWA_ALPHA)
        win.alpha = a

    def _title(self, win: NativeWindow, title: str) -> None:
        w.SetWindowTextW(win.hwnd, title)
        win.title = title

    def _hide(self, win: NativeWindow) -> None:
        if win.key is not None or not win.pending_hide:
            return
        w.SetWindowPos(win.hwnd, None, 0, 0, 0, 0,
                       SWP_BASE | w.SWP_HIDEWINDOW | w.SWP_NOMOVE | w.SWP_NOSIZE | w.SWP_NOZORDER)
        win.visible = False
        win.pending_hide = False
        if win.hwnd in self.stack:
            self.stack.remove(win.hwnd)
        self.free.append(win)
        self.stats["hidden"] += 1

    def _paint(self, win: NativeWindow) -> None:
        buf, sx, sy, sw, sh = win.content
        H, W = buf.shape[0], buf.shape[1]
        sx = max(0, min(W - 1, int(sx)))
        sy = max(0, min(H - 1, int(sy)))
        sw = max(1, min(W - sx, int(sw)))
        sh = max(1, min(H - sy, int(sh)))
        cw, ch = win.client
        top = int(self.style.bar_px) if self.drawn else 0
        hdr = self.bmi.bmiHeader
        hdr.biWidth = W
        hdr.biHeight = -sh  # top-down bitmap that starts at row sy (pointer offset below)
        ptr = buf.ctypes.data + sy * buf.strides[0]
        w.StretchDIBits(win.hdc, 0, top, cw, ch, sx, 0, sw, sh, ptr, ctypes.byref(self.bmi),
                        w.DIB_RGB_COLORS, w.SRCCOPY)
        if self.style.outline:
            r = wt.RECT(0, top, cw, top + ch)
            w.FrameRect(win.hdc, ctypes.byref(r), self._outline_brush)
        self.stats["blits"] += 1

    def _brush(self, color: int):
        b = self._bar_brushes.get(color)
        if b is None:
            b = self._bar_brushes[color] = w.CreateSolidBrush(color)
        return b

    def _draw_bar(self, win: NativeWindow) -> None:
        """Compact title bar in the style of the reference: dark strip, three dots, centered title."""
        bh = int(self.style.bar_px)
        cw = max(1, win.client[0])
        dark = self.style.dark
        bar, line, dot, text = ((0x002E2B2B, 0x00161414, 0x00625F5F, 0x00BEBABA) if dark else
                                (0x00EAE8E8, 0x00C8C6C6, 0x00C2BFBF, 0x00505050))
        hdc = win.hdc
        r = wt.RECT(0, 0, cw, bh - 1)
        w.FillRect(hdc, ctypes.byref(r), self._brush(bar))
        r = wt.RECT(0, bh - 1, cw, bh)
        w.FillRect(hdc, ctypes.byref(r), self._brush(line))
        d = max(5, int(bh * 0.38))
        gap = d + max(3, int(bh * 0.2))
        y0 = (bh - d) // 2
        w.SelectObject(hdc, w.GetStockObject(w.NULL_PEN))
        w.SelectObject(hdc, self._brush(dot))
        x = max(6, int(bh * 0.4))
        for i in range(3):
            if x + i * gap + d < cw - 2:
                w.Ellipse(hdc, x + i * gap, y0, x + i * gap + d + 1, y0 + d + 1)
        fpx = max(8, int(bh * 0.52))
        if self._font is None or self._font_px != fpx:
            self._font = w.CreateFontW(-fpx, 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 5, 0, "Segoe UI")
            self._font_px = fpx
        w.SelectObject(hdc, self._font)
        w.SetBkMode(hdc, w.TRANSPARENT)
        w.SetTextColor(hdc, text)
        left = x + 3 * gap + 2
        tr = wt.RECT(left, 0, max(left + 1, cw - 6), bh - 1)
        if tr.right - tr.left > fpx * 1.5:
            w.DrawTextW(hdc, win.title or "", -1, ctypes.byref(tr),
                        w.DT_CENTER | w.DT_VCENTER | w.DT_SINGLELINE | w.DT_END_ELLIPSIS | w.DT_NOPREFIX)
        win.bar_title = win.title

    def _repaint(self, hwnd: int) -> None:
        win = self.by_hwnd.get(hwnd)
        if win is None:
            return
        if self.drawn and win.title is not None:
            self._draw_bar(win)
        if win.content is not None:
            self._paint(win)

    # ---- teardown ------------------------------------------------------
    def destroy_all(self) -> int:
        """Destroy every fragment window. Returns how many were destroyed."""
        n = 0
        for win in self.pool:
            _REGISTRY.pop(win.hwnd, None)
            if w.IsWindow(win.hwnd):
                w.DestroyWindow(win.hwnd)
                n += 1
        self.pool.clear()
        self.free.clear()
        self.by_key.clear()
        self.by_hwnd.clear()
        self.stack.clear()
        self._insets = None
        return n

    def register_hotkeys(self, esc: bool = True, pause: bool = True) -> list[str]:
        """Global emergency hotkeys. Returns the names that registered successfully."""
        self.unregister_hotkeys()
        ok = []
        for hid, enabled, vk, name in ((1, esc, w.VK_ESCAPE, "ESC"), (2, pause, w.VK_PAUSE, "PAUSE")):
            if enabled and w.RegisterHotKey(self.owner, hid, w.MOD_NOREPEAT, vk):
                self._hotkeys.append(hid)
                ok.append(name)
        return ok

    def unregister_hotkeys(self) -> None:
        for hid in self._hotkeys:
            w.UnregisterHotKey(self.owner, hid)
        self._hotkeys.clear()

    def shutdown(self) -> None:
        self.unregister_hotkeys()
        self.destroy_all()
        if self.owner:
            _REGISTRY.pop(self.owner, None)
            w.DestroyWindow(self.owner)
            self.owner = 0
        if self._outline_brush:
            w.DeleteObject(self._outline_brush)
            self._outline_brush = None
        for b in self._bar_brushes.values():
            w.DeleteObject(b)
        self._bar_brushes.clear()
        if self._font:
            w.DeleteObject(self._font)
            self._font = None

    # ---- introspection -------------------------------------------------
    @property
    def visible_count(self) -> int:
        return sum(1 for win in self.pool if win.visible)

    def hwnd_for(self, key: int) -> Optional[int]:
        win = self.by_key.get(key)
        return win.hwnd if win else None


# ---------------------------------------------------------------------------
QS_ALLINPUT = 0x04FF
WAIT_TIMEOUT = 0x102
_MsgWait = w.user32.MsgWaitForMultipleObjectsEx
_MsgWait.restype = wt.DWORD
_MsgWait.argtypes = [wt.DWORD, ctypes.POINTER(wt.HANDLE), wt.DWORD, wt.DWORD, wt.DWORD]
_CreateEvent = w.kernel32.CreateEventW
_CreateEvent.restype = wt.HANDLE
_CreateEvent.argtypes = [wt.LPVOID, wt.BOOL, wt.BOOL, wt.LPCWSTR]
_SetEvent = w.kernel32.SetEvent
_SetEvent.argtypes = [wt.HANDLE]
_CloseHandle = w.kernel32.CloseHandle
_CloseHandle.argtypes = [wt.HANDLE]
MWMO_INPUTAVAILABLE = 0x0004


@dataclass
class WindowStats:
    visible: int = 0
    pool: int = 0
    pass_ms: float = 0.0
    op_ms: float = 0.0
    deferred: int = 0
    passes_per_s: float = 0.0
    ops_per_s: float = 0.0
    blits_per_s: float = 0.0
    hotkeys: list = field(default_factory=list)


class WindowThread(threading.Thread):
    """Runs a WindowManager on a dedicated thread with its own message loop."""

    def __init__(self, hard_max: int = 200, budget_ms: float = 12.0, deadman_s: float = 8.0):
        super().__init__(name="WindowThread", daemon=True)
        self.hard_max = hard_max
        self.budget_ms = budget_ms
        self.deadman_s = deadman_s
        self._lock = threading.Lock()
        self._state = None  # (specs, frame)
        self._cmds: list[tuple[str, dict]] = []
        self._event = _CreateEvent(None, False, False, None)
        self._running = True
        self._ready = threading.Event()
        self.killed = threading.Event()  # set when the emergency kill fired on this thread
        self._armed = True
        self.stats = WindowStats()
        self.error: Optional[BaseException] = None
        self.last_submit = time.perf_counter()

    # ---- main-thread API ----------------------------------------------
    def submit(self, specs: list[WindowSpec], frame: Optional[np.ndarray]) -> None:
        with self._lock:
            self._state = (specs, frame)
            self.last_submit = time.perf_counter()
        _SetEvent(self._event)

    def command(self, name: str, **kw) -> None:
        with self._lock:
            self._cmds.append((name, kw))
        _SetEvent(self._event)

    def kill(self) -> None:
        """Emergency: destroy every fragment window as soon as the window thread wakes."""
        self.command("kill")

    def rearm(self) -> None:
        self.killed.clear()
        self.command("rearm")

    def stop(self, timeout: float = 3.0) -> None:
        self._running = False
        _SetEvent(self._event)
        self.join(timeout)

    def wait_ready(self, timeout: float = 5.0) -> bool:
        return self._ready.wait(timeout)

    # ---- thread body ---------------------------------------------------
    def _on_emergency(self) -> None:
        self._armed = False
        with self._lock:
            self._state = None
        self.killed.set()

    def run(self) -> None:
        try:
            w.set_dpi_aware()
        except Exception:
            pass
        try:
            self.wm = WindowManager(self.hard_max, on_emergency=self._on_emergency)
        except BaseException as e:  # pragma: no cover
            self.error = e
            self._ready.set()
            return
        self._ready.set()
        handles = (wt.HANDLE * 1)(self._event)
        last_frame = None
        last_specs: list[WindowSpec] = []
        t_rate = time.perf_counter()
        passes = ops0 = blits0 = 0
        wm = self.wm
        try:
            while self._running:
                _MsgWait(1, handles, 5, QS_ALLINPUT, MWMO_INPUTAVAILABLE)
                w.pump_messages()
                with self._lock:
                    cmds, self._cmds = self._cmds, []
                    state, self._state = self._state, None
                for name, kw in cmds:
                    self._run_command(name, kw)
                if not self._armed:
                    continue
                if state is not None:
                    last_specs, frame = state
                    frame_new = frame is not None and frame is not last_frame
                    last_frame = frame
                elif wm.stats["deferred"] > 0:
                    frame_new = False  # finish deferred work from the previous pass
                else:
                    if wm.visible_count and time.perf_counter() - self.last_submit > self.deadman_s:
                        log.error("no updates from the engine for %.1fs: destroying fragments", self.deadman_s)
                        wm.emergency()
                    continue
                t = time.perf_counter()
                wm.sync(last_specs, last_frame, frame_new, self.budget_ms)
                w.pump_messages()
                passes += 1
                now = time.perf_counter()
                st = self.stats
                st.pass_ms = (now - t) * 1000
                st.op_ms = wm.stats["op_ms"]
                st.deferred = wm.stats["deferred"]
                st.visible = wm.visible_count
                st.pool = len(wm.pool)
                if now - t_rate >= 1.0:
                    dt = now - t_rate
                    st.passes_per_s = passes / dt
                    st.ops_per_s = (wm.stats["ops"] - ops0) / dt
                    st.blits_per_s = (wm.stats["blits"] - blits0) / dt
                    passes, ops0, blits0, t_rate = 0, wm.stats["ops"], wm.stats["blits"], now
        except BaseException as e:
            self.error = e
            log.exception("window thread crashed; destroying fragments")
        finally:
            try:
                wm.shutdown()
            except Exception:
                log.exception("window shutdown failed")
            _CloseHandle(self._event)

    def _run_command(self, name: str, kw: dict) -> None:
        wm = self.wm
        if name == "kill":
            wm.emergency()
        elif name == "rearm":
            self._armed = True
            wm.killed = False
        elif name == "configure":
            anchor = kw.pop("anchor_hwnd", "keep")
            if anchor != "keep":
                wm.anchor_hwnd = anchor
            for k in ("move_eps", "size_eps", "alpha_step"):
                if k in kw:
                    setattr(wm, k, kw.pop(k))
            if "budget_ms" in kw:
                self.budget_ms = kw.pop("budget_ms")
            wm.configure(**kw)
        elif name == "hotkeys":
            self.stats.hotkeys = wm.register_hotkeys(**kw)
        elif name == "prewarm":
            wm.prewarm(kw.get("n", 0))
        elif name == "destroy":
            wm.destroy_all()
