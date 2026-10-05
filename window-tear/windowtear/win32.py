"""Thin ctypes bindings for the Win32 / GDI / DWM calls the fragment windows need.

Everything here is declared with explicit argtypes/restype so 64-bit handles are
never truncated. Only the main (GUI) thread may call into these functions.
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes as wt

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
dwmapi = ctypes.WinDLL("dwmapi")

LRESULT = ctypes.c_ssize_t
WPARAM = ctypes.c_size_t
LPARAM = ctypes.c_ssize_t
LONG_PTR = ctypes.c_ssize_t
HDWP = wt.HANDLE

WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wt.HWND, wt.UINT, WPARAM, LPARAM)

# ---- constants -------------------------------------------------------------
CS_OWNDC = 0x0020

WS_OVERLAPPED = 0x00000000
WS_POPUP = 0x80000000
WS_CAPTION = 0x00C00000
WS_BORDER = 0x00800000
WS_SYSMENU = 0x00080000
WS_MINIMIZEBOX = 0x00020000
WS_MAXIMIZEBOX = 0x00010000
WS_CLIPSIBLINGS = 0x04000000

WS_EX_TOPMOST = 0x00000008
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_APPWINDOW = 0x00040000
WS_EX_LAYERED = 0x00080000
WS_EX_NOACTIVATE = 0x08000000

GWL_STYLE = -16
GWL_EXSTYLE = -20

SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOREDRAW = 0x0008
SWP_NOACTIVATE = 0x0010
SWP_FRAMECHANGED = 0x0020
SWP_SHOWWINDOW = 0x0040
SWP_HIDEWINDOW = 0x0080
SWP_NOCOPYBITS = 0x0100
SWP_NOOWNERZORDER = 0x0200
SWP_NOSENDCHANGING = 0x0400

HWND_TOP = 0
HWND_BOTTOM = 1
HWND_TOPMOST = -1
HWND_NOTOPMOST = -2

SW_HIDE = 0
SW_SHOWNOACTIVATE = 4

WM_DESTROY = 0x0002
WM_PAINT = 0x000F
WM_CLOSE = 0x0010
WM_ERASEBKGND = 0x0014
WM_MOUSEACTIVATE = 0x0021
WM_GETMINMAXINFO = 0x0024
WM_NCHITTEST = 0x0084
WM_NCCALCSIZE = 0x0083
WM_KEYDOWN = 0x0100
WM_SYSCOMMAND = 0x0112
WM_HOTKEY = 0x0312

MA_NOACTIVATE = 3
HTCLIENT = 1

LWA_ALPHA = 0x2

VK_ESCAPE = 0x1B
VK_PAUSE = 0x13
MOD_NOREPEAT = 0x4000

DIB_RGB_COLORS = 0
BI_RGB = 0
SRCCOPY = 0x00CC0020
COLORONCOLOR = 3
HALFTONE = 4

DWMWA_TRANSITIONS_FORCEDISABLED = 3
DWMWA_EXTENDED_FRAME_BOUNDS = 9
DWMWA_USE_IMMERSIVE_DARK_MODE = 20
DWMWA_WINDOW_CORNER_PREFERENCE = 33
DWMWA_BORDER_COLOR = 34
DWMWA_CAPTION_COLOR = 35
DWMWA_TEXT_COLOR = 36

DWMWCP_DEFAULT = 0
DWMWCP_DONOTROUND = 1
DWMWCP_ROUND = 2
DWMWCP_ROUNDSMALL = 3

SPI_GETWORKAREA = 0x0030
SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79

IDC_ARROW = 32512
DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4


# ---- structures ------------------------------------------------------------
class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wt.UINT),
        ("style", wt.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wt.HINSTANCE),
        ("hIcon", wt.HICON),
        ("hCursor", wt.HANDLE),
        ("hbrBackground", wt.HBRUSH),
        ("lpszMenuName", wt.LPCWSTR),
        ("lpszClassName", wt.LPCWSTR),
        ("hIconSm", wt.HICON),
    ]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wt.DWORD),
        ("biWidth", wt.LONG),
        ("biHeight", wt.LONG),
        ("biPlanes", wt.WORD),
        ("biBitCount", wt.WORD),
        ("biCompression", wt.DWORD),
        ("biSizeImage", wt.DWORD),
        ("biXPelsPerMeter", wt.LONG),
        ("biYPelsPerMeter", wt.LONG),
        ("biClrUsed", wt.DWORD),
        ("biClrImportant", wt.DWORD),
    ]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wt.DWORD * 3)]


class PAINTSTRUCT(ctypes.Structure):
    _fields_ = [
        ("hdc", wt.HDC),
        ("fErase", wt.BOOL),
        ("rcPaint", wt.RECT),
        ("fRestore", wt.BOOL),
        ("fIncUpdate", wt.BOOL),
        ("rgbReserved", ctypes.c_byte * 32),
    ]


class MINMAXINFO(ctypes.Structure):
    _fields_ = [
        ("ptReserved", wt.POINT),
        ("ptMaxSize", wt.POINT),
        ("ptMaxPosition", wt.POINT),
        ("ptMinTrackSize", wt.POINT),
        ("ptMaxTrackSize", wt.POINT),
    ]


def _proto(dll, name, restype, *argtypes):
    fn = getattr(dll, name)
    fn.restype = restype
    fn.argtypes = list(argtypes)
    return fn


# ---- user32 ----------------------------------------------------------------
RegisterClassExW = _proto(user32, "RegisterClassExW", wt.ATOM, ctypes.POINTER(WNDCLASSEXW))
UnregisterClassW = _proto(user32, "UnregisterClassW", wt.BOOL, wt.LPCWSTR, wt.HINSTANCE)
CreateWindowExW = _proto(
    user32, "CreateWindowExW", wt.HWND,
    wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID,
)
DestroyWindow = _proto(user32, "DestroyWindow", wt.BOOL, wt.HWND)
DefWindowProcW = _proto(user32, "DefWindowProcW", LRESULT, wt.HWND, wt.UINT, WPARAM, LPARAM)
ShowWindow = _proto(user32, "ShowWindow", wt.BOOL, wt.HWND, ctypes.c_int)
IsWindow = _proto(user32, "IsWindow", wt.BOOL, wt.HWND)
IsWindowVisible = _proto(user32, "IsWindowVisible", wt.BOOL, wt.HWND)
SetWindowPos = _proto(
    user32, "SetWindowPos", wt.BOOL,
    wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.UINT,
)
BeginDeferWindowPos = _proto(user32, "BeginDeferWindowPos", HDWP, ctypes.c_int)
DeferWindowPos = _proto(
    user32, "DeferWindowPos", HDWP,
    HDWP, wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.UINT,
)
EndDeferWindowPos = _proto(user32, "EndDeferWindowPos", wt.BOOL, HDWP)
GetDC = _proto(user32, "GetDC", wt.HDC, wt.HWND)
ReleaseDC = _proto(user32, "ReleaseDC", ctypes.c_int, wt.HWND, wt.HDC)
BeginPaint = _proto(user32, "BeginPaint", wt.HDC, wt.HWND, ctypes.POINTER(PAINTSTRUCT))
EndPaint = _proto(user32, "EndPaint", wt.BOOL, wt.HWND, ctypes.POINTER(PAINTSTRUCT))
SetLayeredWindowAttributes = _proto(
    user32, "SetLayeredWindowAttributes", wt.BOOL, wt.HWND, wt.COLORREF, wt.BYTE, wt.DWORD
)
SetWindowTextW = _proto(user32, "SetWindowTextW", wt.BOOL, wt.HWND, wt.LPCWSTR)
GetWindowRect = _proto(user32, "GetWindowRect", wt.BOOL, wt.HWND, ctypes.POINTER(wt.RECT))
GetClientRect = _proto(user32, "GetClientRect", wt.BOOL, wt.HWND, ctypes.POINTER(wt.RECT))
ClientToScreen = _proto(user32, "ClientToScreen", wt.BOOL, wt.HWND, ctypes.POINTER(wt.POINT))
GetWindowLongPtrW = _proto(user32, "GetWindowLongPtrW", LONG_PTR, wt.HWND, ctypes.c_int)
SetWindowLongPtrW = _proto(user32, "SetWindowLongPtrW", LONG_PTR, wt.HWND, ctypes.c_int, LONG_PTR)
RegisterHotKey = _proto(user32, "RegisterHotKey", wt.BOOL, wt.HWND, ctypes.c_int, wt.UINT, wt.UINT)
UnregisterHotKey = _proto(user32, "UnregisterHotKey", wt.BOOL, wt.HWND, ctypes.c_int)
LoadCursorW = _proto(user32, "LoadCursorW", wt.HANDLE, wt.HINSTANCE, wt.LPVOID)
FillRect = _proto(user32, "FillRect", ctypes.c_int, wt.HDC, ctypes.POINTER(wt.RECT), wt.HBRUSH)
FrameRect = _proto(user32, "FrameRect", ctypes.c_int, wt.HDC, ctypes.POINTER(wt.RECT), wt.HBRUSH)
DrawTextW = _proto(user32, "DrawTextW", ctypes.c_int, wt.HDC, wt.LPCWSTR, ctypes.c_int, ctypes.POINTER(wt.RECT), wt.UINT)
DT_CENTER = 0x1
DT_VCENTER = 0x4
DT_SINGLELINE = 0x20
DT_NOPREFIX = 0x800
DT_END_ELLIPSIS = 0x8000
SystemParametersInfoW = _proto(
    user32, "SystemParametersInfoW", wt.BOOL, wt.UINT, wt.UINT, wt.LPVOID, wt.UINT
)
GetSystemMetrics = _proto(user32, "GetSystemMetrics", ctypes.c_int, ctypes.c_int)
GetForegroundWindow = _proto(user32, "GetForegroundWindow", wt.HWND)
try:
    SetProcessDpiAwarenessContext = _proto(
        user32, "SetProcessDpiAwarenessContext", wt.BOOL, wt.HANDLE
    )
except AttributeError:  # pragma: no cover - pre Windows 10 1703
    SetProcessDpiAwarenessContext = None

# ---- gdi32 -----------------------------------------------------------------
StretchDIBits = _proto(
    gdi32, "StretchDIBits", ctypes.c_int,
    wt.HDC,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    ctypes.c_void_p, ctypes.POINTER(BITMAPINFO), wt.UINT, wt.DWORD,
)
SetStretchBltMode = _proto(gdi32, "SetStretchBltMode", ctypes.c_int, wt.HDC, ctypes.c_int)
CreateFontW = _proto(
    gdi32, "CreateFontW", wt.HFONT,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wt.DWORD, wt.DWORD, wt.DWORD, wt.DWORD, wt.DWORD, wt.DWORD, wt.DWORD, wt.DWORD, wt.LPCWSTR,
)
SetBkMode = _proto(gdi32, "SetBkMode", ctypes.c_int, wt.HDC, ctypes.c_int)
SetTextColor = _proto(gdi32, "SetTextColor", wt.COLORREF, wt.HDC, wt.COLORREF)
Ellipse = _proto(gdi32, "Ellipse", wt.BOOL, wt.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int)
GetStockObject = _proto(gdi32, "GetStockObject", wt.HGDIOBJ, ctypes.c_int)
NULL_PEN = 8
TRANSPARENT = 1
SetBrushOrgEx = _proto(gdi32, "SetBrushOrgEx", wt.BOOL, wt.HDC, ctypes.c_int, ctypes.c_int, wt.LPVOID)
CreateSolidBrush = _proto(gdi32, "CreateSolidBrush", wt.HBRUSH, wt.COLORREF)
DeleteObject = _proto(gdi32, "DeleteObject", wt.BOOL, wt.HGDIOBJ)
CreateCompatibleDC = _proto(gdi32, "CreateCompatibleDC", wt.HDC, wt.HDC)
DeleteDC = _proto(gdi32, "DeleteDC", wt.BOOL, wt.HDC)
CreateDIBSection = _proto(
    gdi32, "CreateDIBSection", wt.HBITMAP,
    wt.HDC, ctypes.POINTER(BITMAPINFO), wt.UINT, ctypes.POINTER(ctypes.c_void_p), wt.HANDLE, wt.DWORD,
)
SelectObject = _proto(gdi32, "SelectObject", wt.HGDIOBJ, wt.HDC, wt.HGDIOBJ)
GdiFlush = _proto(gdi32, "GdiFlush", wt.BOOL)

# ---- kernel32 / dwm --------------------------------------------------------
GetModuleHandleW = _proto(kernel32, "GetModuleHandleW", wt.HMODULE, wt.LPCWSTR)
DwmSetWindowAttribute = _proto(
    dwmapi, "DwmSetWindowAttribute", ctypes.c_long, wt.HWND, wt.DWORD, wt.LPCVOID, wt.DWORD
)
DwmGetWindowAttribute = _proto(
    dwmapi, "DwmGetWindowAttribute", ctypes.c_long, wt.HWND, wt.DWORD, wt.LPVOID, wt.DWORD
)


PeekMessageW = _proto(
    user32, "PeekMessageW", wt.BOOL, ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT, wt.UINT
)
TranslateMessage = _proto(user32, "TranslateMessage", wt.BOOL, ctypes.POINTER(wt.MSG))
DispatchMessageW = _proto(user32, "DispatchMessageW", LRESULT, ctypes.POINTER(wt.MSG))
PM_REMOVE = 0x0001


# ---- helpers ---------------------------------------------------------------
def pump_messages() -> None:
    """Dispatch pending messages for this thread (only needed when Qt is not running)."""
    msg = wt.MSG()
    while PeekMessageW(ctypes.byref(msg), None, 0, 0, PM_REMOVE):
        TranslateMessage(ctypes.byref(msg))
        DispatchMessageW(ctypes.byref(msg))


def set_dpi_aware() -> None:
    """Per-monitor DPI awareness so every coordinate is a physical pixel."""
    if SetProcessDpiAwarenessContext is not None:
        SetProcessDpiAwarenessContext(wt.HANDLE(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2))


def dwm_set_int(hwnd: int, attr: int, value: int) -> None:
    v = ctypes.c_int(value)
    DwmSetWindowAttribute(hwnd, attr, ctypes.byref(v), ctypes.sizeof(v))


def work_area() -> tuple[int, int, int, int]:
    """Primary monitor work area (x, y, w, h) in physical pixels."""
    r = wt.RECT()
    SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(r), 0)
    return r.left, r.top, r.right - r.left, r.bottom - r.top


def virtual_screen() -> tuple[int, int, int, int]:
    return (
        GetSystemMetrics(SM_XVIRTUALSCREEN),
        GetSystemMetrics(SM_YVIRTUALSCREEN),
        GetSystemMetrics(SM_CXVIRTUALSCREEN),
        GetSystemMetrics(SM_CYVIRTUALSCREEN),
    )


def window_rect(hwnd: int) -> tuple[int, int, int, int]:
    r = wt.RECT()
    GetWindowRect(hwnd, ctypes.byref(r))
    return r.left, r.top, r.right - r.left, r.bottom - r.top


def client_rect_screen(hwnd: int) -> tuple[int, int, int, int]:
    r = wt.RECT()
    GetClientRect(hwnd, ctypes.byref(r))
    p = wt.POINT(0, 0)
    ClientToScreen(hwnd, ctypes.byref(p))
    return p.x, p.y, r.right - r.left, r.bottom - r.top


def make_bitmapinfo() -> BITMAPINFO:
    bmi = BITMAPINFO()
    h = bmi.bmiHeader
    h.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    h.biPlanes = 1
    h.biBitCount = 32
    h.biCompression = BI_RGB
    return bmi
