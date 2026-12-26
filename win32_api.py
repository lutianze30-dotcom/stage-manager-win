"""Win32 API helpers for window enumeration, DPI-aware positioning, DWM thumbnails, and desktop icons."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from dataclasses import dataclass
import os
import threading
import time
from typing import Callable, Optional

user32 = ctypes.windll.user32
dwmapi = ctypes.windll.dwmapi
kernel32 = ctypes.windll.kernel32


class RECT(ctypes.Structure):
    _fields_ = [
        ("left", ctypes.c_long),
        ("top", ctypes.c_long),
        ("right", ctypes.c_long),
        ("bottom", ctypes.c_long),
    ]


class SIZE(ctypes.Structure):
    _fields_ = [
        ("cx", ctypes.c_long),
        ("cy", ctypes.c_long),
    ]


class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class WINDOWPLACEMENT(ctypes.Structure):
    _fields_ = [
        ("length", wintypes.UINT),
        ("flags", wintypes.UINT),
        ("showCmd", wintypes.UINT),
        ("ptMinPosition", POINT),
        ("ptMaxPosition", POINT),
        ("rcNormalPosition", RECT),
    ]


class MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", RECT),
        ("rcWork", RECT),
        ("dwFlags", wintypes.DWORD),
    ]


class MSG(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("message", wintypes.UINT),
        ("wParam", wintypes.WPARAM),
        ("lParam", wintypes.LPARAM),
        ("time", wintypes.DWORD),
        ("pt", POINT),
    ]


class DWM_THUMBNAIL_PROPERTIES(ctypes.Structure):
    _pack_ = 1
    _fields_ = [
        ("dwFlags", wintypes.DWORD),
        ("rcDestination", RECT),
        ("rcSource", RECT),
        ("opacity", ctypes.c_ubyte),
        ("fVisible", wintypes.BOOL),
        ("fSourceClientAreaOnly", wintypes.BOOL),
    ]


# Explicit 64-bit safe Win32 return/argument types
user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
user32.MonitorFromWindow.restype = wintypes.HMONITOR
user32.MonitorFromPoint.restype = wintypes.HMONITOR
user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.c_void_p]
user32.GetMonitorInfoW.restype = wintypes.BOOL
user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetShellWindow.restype = wintypes.HWND
user32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
user32.GetWindow.restype = wintypes.HWND
user32.IsWindow.argtypes = [wintypes.HWND]
user32.IsWindow.restype = wintypes.BOOL
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.IsWindowVisible.restype = wintypes.BOOL
user32.IsIconic.argtypes = [wintypes.HWND]
user32.IsIconic.restype = wintypes.BOOL
user32.IsZoomed.argtypes = [wintypes.HWND]
user32.IsZoomed.restype = wintypes.BOOL
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.ShowWindow.restype = wintypes.BOOL
user32.GetWindowPlacement.argtypes = [wintypes.HWND, ctypes.POINTER(WINDOWPLACEMENT)]
user32.GetWindowPlacement.restype = wintypes.BOOL
user32.SetWindowPlacement.argtypes = [wintypes.HWND, ctypes.POINTER(WINDOWPLACEMENT)]
user32.SetWindowPlacement.restype = wintypes.BOOL
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.SetForegroundWindow.restype = wintypes.BOOL
user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.GetWindowLongW.restype = ctypes.c_long
user32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
user32.SetWindowLongW.restype = ctypes.c_long
user32.GetCursorPos.argtypes = [ctypes.POINTER(POINT)]
user32.GetCursorPos.restype = wintypes.BOOL
user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
user32.GetAsyncKeyState.restype = ctypes.c_short
user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
user32.GetWindowTextLengthW.restype = ctypes.c_int
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowTextW.restype = ctypes.c_int
user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetClassNameW.restype = ctypes.c_int
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.c_void_p]
user32.GetWindowRect.restype = wintypes.BOOL
user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
user32.FindWindowW.restype = wintypes.HWND
user32.FindWindowExW.argtypes = [wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR]
user32.FindWindowExW.restype = wintypes.HWND
user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.SendMessageW.restype = ctypes.c_ssize_t
user32.SetWindowPos.argtypes = [
    wintypes.HWND,
    wintypes.HWND,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    wintypes.UINT,
]
user32.SetWindowPos.restype = wintypes.BOOL
user32.BeginDeferWindowPos.argtypes = [ctypes.c_int]
user32.BeginDeferWindowPos.restype = wintypes.HANDLE
user32.DeferWindowPos.argtypes = [
    wintypes.HANDLE,
    wintypes.HWND,
    wintypes.HWND,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    wintypes.UINT,
]
user32.DeferWindowPos.restype = wintypes.HANDLE
user32.EndDeferWindowPos.argtypes = [wintypes.HANDLE]
user32.EndDeferWindowPos.restype = wintypes.BOOL
user32.SetWinEventHook.restype = wintypes.HANDLE
user32.UnhookWinEvent.argtypes = [wintypes.HANDLE]
user32.UnhookWinEvent.restype = wintypes.BOOL

dwmapi.DwmGetWindowAttribute.argtypes = [
    wintypes.HWND,
    wintypes.DWORD,
    ctypes.c_void_p,
    wintypes.DWORD,
]
dwmapi.DwmGetWindowAttribute.restype = ctypes.c_long
dwmapi.DwmRegisterThumbnail.argtypes = [
    wintypes.HWND,
    wintypes.HWND,
    ctypes.POINTER(wintypes.HANDLE),
]
dwmapi.DwmRegisterThumbnail.restype = ctypes.c_long
dwmapi.DwmUnregisterThumbnail.argtypes = [wintypes.HANDLE]
dwmapi.DwmUnregisterThumbnail.restype = ctypes.c_long
dwmapi.DwmUpdateThumbnailProperties.argtypes = [
    wintypes.HANDLE,
    ctypes.POINTER(DWM_THUMBNAIL_PROPERTIES),
]
dwmapi.DwmUpdateThumbnailProperties.restype = ctypes.c_long
dwmapi.DwmQueryThumbnailSourceSize.argtypes = [
    wintypes.HANDLE,
    ctypes.POINTER(SIZE),
]
dwmapi.DwmQueryThumbnailSourceSize.restype = ctypes.c_long

# Constants
SW_MINIMIZE = 6
SW_RESTORE = 9

GW_OWNER = 4
GWL_EXSTYLE = -20
GWL_STYLE = -16

WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_APPWINDOW = 0x00040000
WS_EX_NOACTIVATE = 0x08000000
WS_CHILD = 0x40000000

SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040
SWP_ASYNCWINDOWPOS = 0x4000

HWND_TOP = 0
HWND_BOTTOM = 1

DWMWA_EXTENDED_FRAME_BOUNDS = 9
DWMWA_CLOAKED = 14

DWM_TNP_RECTDESTINATION = 0x00000001
DWM_TNP_OPACITY = 0x00000004
DWM_TNP_VISIBLE = 0x00000008
DWM_TNP_SOURCECLIENTAREAONLY = 0x00000010

MONITOR_DEFAULTTOPRIMARY = 1
MONITOR_DEFAULTTONEAREST = 2

SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79

EVENT_SYSTEM_FOREGROUND = 0x0003
EVENT_SYSTEM_MOVESIZESTART = 0x000A
EVENT_SYSTEM_MOVESIZEEND = 0x000B
EVENT_SYSTEM_MINIMIZESTART = 0x0016
WINEVENT_OUTOFCONTEXT = 0x0000
WINEVENT_SKIPOWNPROCESS = 0x0002

VK_LBUTTON = 0x01

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_NOREPEAT = 0x4000
WM_HOTKEY = 0x0312
WM_QUIT = 0x0012

LVM_GETITEMCOUNT = 0x1004
LVM_SETITEMPOSITION = 0x100F

EXCLUDED_CLASSES = {
    "Progman",
    "WorkerW",
    "Shell_TrayWnd",
    "Shell_SecondaryTrayWnd",
    "Windows.UI.Core.CoreWindow",
    "ForegroundStaging",
    "ApplicationManager_DesktopShellWindow",
    "MultitaskingViewFrame",
    "TaskListThumbnailWnd",
    "NotifyIconOverflowWindow",
    "TopLevelWindowForOverflowXamlIsland",
    "Xaml_WindowedPopupClass",
    "EdgeUiInputTopWndClass",
    "IME",
    "MSCTFIME UI",
}

WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
WINEVENTPROC = ctypes.WINFUNCTYPE(
    None,
    wintypes.HANDLE,
    wintypes.DWORD,
    wintypes.HWND,
    ctypes.c_long,
    ctypes.c_long,
    wintypes.DWORD,
    wintypes.DWORD,
)


@dataclass
class WindowInfo:
    hwnd: int
    title: str
    class_name: str
    rect: tuple[int, int, int, int]  # (x, y, w, h)
    pid: int


def enable_dpi_awareness() -> None:
    """Enable Per-Monitor DPI Awareness V2 so coordinates match physical pixels."""
    try:
        user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except Exception:
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            try:
                user32.SetProcessDPIAware()
            except Exception:
                pass


def get_work_area(hwnd: Optional[int] = None) -> tuple[int, int, int, int]:
    """Return (left, top, right, bottom) of the monitor work area (excluding taskbar)."""
    if hwnd:
        hmon = user32.MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST)
    else:
        pt = POINT(0, 0)
        hmon = user32.MonitorFromPoint(pt, MONITOR_DEFAULTTOPRIMARY)

    mi = MONITORINFO()
    mi.cbSize = ctypes.sizeof(MONITORINFO)
    if user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
        r = mi.rcWork
        return (r.left, r.top, r.right, r.bottom)

    w = user32.GetSystemMetrics(0)
    h = user32.GetSystemMetrics(1)
    return (0, 0, w, h - 40)


def get_virtual_screen_bounds() -> tuple[int, int, int, int]:
    """Return (left, top, right, bottom) spanning ALL connected monitors."""
    vx = user32.GetSystemMetrics(SM_XVIRTUALSCREEN)
    vy = user32.GetSystemMetrics(SM_YVIRTUALSCREEN)
    vw = user32.GetSystemMetrics(SM_CXVIRTUALSCREEN)
    vh = user32.GetSystemMetrics(SM_CYVIRTUALSCREEN)
    if vw <= 0 or vh <= 0:
        return get_work_area()
    return (vx, vy, vx + vw, vy + vh)


WS_CAPTION = 0x00C00000


def is_window_fullscreen(hwnd: int) -> bool:
    """Return True if `hwnd` is a real app window running in true fullscreen mode (e.g., video/game)."""
    if not hwnd or not user32.IsWindow(hwnd):
        return False
    if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
        return False
    if get_window_pid(hwnd) == os.getpid():
        return False

    cls = get_window_class(hwnd)
    if cls in EXCLUDED_CLASSES:
        return False

    hmon = user32.MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST)
    mi = MONITORINFO()
    mi.cbSize = ctypes.sizeof(MONITORINFO)
    if not user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
        return False

    mon = mi.rcMonitor
    work = mi.rcWork

    raw = RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(raw)):
        return False

    covers_monitor = (
        raw.left <= mon.left + 2
        and raw.top <= mon.top + 2
        and raw.right >= mon.right - 2
        and raw.bottom >= mon.bottom - 2
    )
    if not covers_monitor:
        return False

    # Distinguish true fullscreen from a normal maximized window when taskbar is auto-hidden
    style = user32.GetWindowLongW(hwnd, GWL_STYLE)
    has_caption = (style & WS_CAPTION) == WS_CAPTION
    taskbar_visible = (
        work.bottom < mon.bottom
        or work.top > mon.top
        or work.left > mon.left
        or work.right < mon.right
    )

    # If taskbar is visible and window covers the full monitor (including taskbar), it's definitely fullscreen.
    # If taskbar is auto-hidden, true fullscreen windows typically lack WS_CAPTION or aren't normal zoomed frames.
    if taskbar_visible:
        return True
    return (not has_caption) or (not user32.IsZoomed(hwnd))


def is_window_maximized(hwnd: int) -> bool:
    """Return True if `hwnd` is a visible, non-minimized maximized window of another process."""
    if not hwnd or not user32.IsWindow(hwnd):
        return False
    if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
        return False
    if get_window_pid(hwnd) == os.getpid():
        return False
    cls = get_window_class(hwnd)
    if cls in EXCLUDED_CLASSES:
        return False
    return bool(user32.IsZoomed(hwnd))


def is_window_valid(hwnd: int) -> bool:
    return bool(hwnd and user32.IsWindow(hwnd))


def is_window_minimized(hwnd: int) -> bool:
    return bool(hwnd and user32.IsIconic(hwnd))


def minimize_window(hwnd: int) -> bool:
    if not is_window_valid(hwnd):
        return False
    return bool(user32.ShowWindow(hwnd, SW_MINIMIZE))


def minimize_window_with_restore_rect(
    hwnd: int,
    restore_rect: tuple[int, int, int, int],
) -> bool:
    """
    Atomically set a window's normal/restored position to an ON-SCREEN rect AND minimize it!
    Guarantees that clicking it later on the Windows taskbar ALWAYS restores it ON-SCREEN
    (never off-screen, and never racing with SWP_ASYNCWINDOWPOS!).
    """
    if not is_window_valid(hwnd):
        return False
    x, y, w, h = restore_rect
    wp = WINDOWPLACEMENT()
    wp.length = ctypes.sizeof(WINDOWPLACEMENT)
    user32.GetWindowPlacement(hwnd, ctypes.byref(wp))
    wp.showCmd = 2  # SW_SHOWMINIMIZED
    wp.rcNormalPosition = RECT(int(x), int(y), int(x + w), int(y + h))
    ok = bool(user32.SetWindowPlacement(hwnd, ctypes.byref(wp)))
    if not ok:
        user32.ShowWindow(hwnd, SW_MINIMIZE)
    return ok


def is_window_cloaked(hwnd: int) -> bool:
    cloaked = ctypes.c_int(0)
    res = dwmapi.DwmGetWindowAttribute(
        hwnd,
        DWMWA_CLOAKED,
        ctypes.byref(cloaked),
        ctypes.sizeof(cloaked),
    )
    return res == 0 and cloaked.value != 0


def get_window_title(hwnd: int) -> str:
    length = user32.GetWindowTextLengthW(hwnd)
    if length <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buf, length + 1)
    return buf.value.strip()


def get_window_class(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def get_window_pid(hwnd: int) -> int:
    pid = wintypes.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return int(pid.value)


def get_window_rect(hwnd: int) -> tuple[int, int, int, int]:
    """Return (x, y, w, h) using extended frame bounds if available."""
    rect = RECT()
    res = dwmapi.DwmGetWindowAttribute(
        hwnd,
        DWMWA_EXTENDED_FRAME_BOUNDS,
        ctypes.byref(rect),
        ctypes.sizeof(rect),
    )
    if res != 0:
        user32.GetWindowRect(hwnd, ctypes.byref(rect))
    return (rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top)


def get_frame_margins(hwnd: int) -> tuple[int, int, int, int]:
    """Compute invisible DWM shadow border margins (left, top, right, bottom)."""
    raw = RECT()
    ext = RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(raw)):
        return (0, 0, 0, 0)
    res = dwmapi.DwmGetWindowAttribute(
        hwnd,
        DWMWA_EXTENDED_FRAME_BOUNDS,
        ctypes.byref(ext),
        ctypes.sizeof(ext),
    )
    if res != 0:
        return (0, 0, 0, 0)
    left = ext.left - raw.left
    top = ext.top - raw.top
    right = raw.right - ext.right
    bottom = raw.bottom - ext.bottom
    if any(abs(v) > 40 for v in (left, top, right, bottom)):
        return (0, 0, 0, 0)
    return (left, top, right, bottom)


def get_foreground_window() -> int:
    return int(user32.GetForegroundWindow() or 0)


def get_visible_windows(
    exclude_pids: Optional[set[int]] = None,
    exclude_hwnds: Optional[set[int]] = None,
    monitor_work_area: Optional[tuple[int, int, int, int]] = None,
    include_hwnds: Optional[set[int]] = None,
) -> list[WindowInfo]:
    """Enumerate real, visible, non-minimized top-level application windows in Z-order."""
    own_pid = os.getpid()
    skip_pids = set(exclude_pids or set())
    skip_pids.add(own_pid)
    skip_hwnds = set(exclude_hwnds or set())
    force_include = set(include_hwnds or set())

    windows: list[WindowInfo] = []

    def enum_cb(hwnd: int, _lparam: int) -> bool:
        if hwnd in skip_hwnds:
            return True
        if not user32.IsWindowVisible(hwnd):
            return True
        if user32.IsIconic(hwnd):
            return True

        pid = get_window_pid(hwnd)
        if pid in skip_pids:
            return True

        style = user32.GetWindowLongW(hwnd, GWL_STYLE)
        if style & WS_CHILD:
            return True

        ex_style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        if (ex_style & WS_EX_TOOLWINDOW) and not (ex_style & WS_EX_APPWINDOW):
            return True
        if (ex_style & WS_EX_NOACTIVATE) and not (ex_style & WS_EX_APPWINDOW):
            return True

        owner = user32.GetWindow(hwnd, GW_OWNER)
        if owner and not (ex_style & WS_EX_APPWINDOW):
            return True

        cls = get_window_class(hwnd)
        if cls in EXCLUDED_CLASSES:
            return True

        if is_window_cloaked(hwnd):
            return True

        title = get_window_title(hwnd)
        if not title:
            return True

        x, y, w, h = get_window_rect(hwnd)
        if w < 120 or h < 80:
            return True

        if monitor_work_area is not None and hwnd not in force_include:
            ml, mt, mr, mb = monitor_work_area
            cx = x + w // 2
            cy = y + h // 2
            if not (ml - 100 <= cx <= mr + 100 and mt - 100 <= cy <= mb + 100):
                return True

        windows.append(
            WindowInfo(
                hwnd=hwnd,
                title=title,
                class_name=cls,
                rect=(x, y, w, h),
                pid=pid,
            )
        )
        return True

    cb_func = WNDENUMPROC(enum_cb)
    user32.EnumWindows(cb_func, 0)
    return windows


def move_window_exact(
    hwnd: int,
    x: int,
    y: int,
    w: int,
    h: int,
    *,
    raise_top: bool = False,
    activate: bool = False,
    restore_minimized: bool = False,
    bottom: bool = False,
    insert_after_hwnd: Optional[int] = None,
) -> bool:
    """Move and resize a window so its visible DWM frame matches (x, y, w, h)."""
    if not is_window_valid(hwnd):
        return False

    if user32.IsIconic(hwnd):
        if not restore_minimized:
            return False
        user32.ShowWindow(hwnd, SW_RESTORE)
    elif user32.IsZoomed(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)

    ml, mt, mr, mb = get_frame_margins(hwnd)
    adj_x = int(round(x - ml))
    adj_y = int(round(y - mt))
    adj_w = max(120, int(round(w + ml + mr)))
    adj_h = max(80, int(round(h + mt + mb)))

    flags = SWP_SHOWWINDOW
    if not bottom and not insert_after_hwnd:
        flags |= SWP_ASYNCWINDOWPOS
    if not activate:
        flags |= SWP_NOACTIVATE
    if not raise_top and not bottom and not insert_after_hwnd:
        flags |= SWP_NOZORDER

    if raise_top:
        insert_after = HWND_TOP
    elif insert_after_hwnd:
        insert_after = insert_after_hwnd
    elif bottom:
        insert_after = HWND_BOTTOM
    else:
        insert_after = 0
    ok = bool(user32.SetWindowPos(hwnd, insert_after, adj_x, adj_y, adj_w, adj_h, flags))
    if activate:
        try:
            user32.SetForegroundWindow(hwnd)
        except Exception:
            pass
    return ok


def animate_windows(
    targets: list[tuple[int, tuple[int, int, int, int], bool]],
    duration_s: float = 0.10,
    steps: int = 5,
) -> None:
    """Smoothly move multiple non-minimized windows to their target rects."""
    valid_items = []
    for hwnd, dst, raise_top in targets:
        if not is_window_valid(hwnd) or user32.IsIconic(hwnd):
            continue
        if user32.IsZoomed(hwnd):
            user32.ShowWindow(hwnd, SW_RESTORE)
        src = get_window_rect(hwnd)
        margins = get_frame_margins(hwnd)
        valid_items.append((hwnd, src, dst, margins, raise_top))

    if not valid_items:
        return

    if duration_s <= 0 or steps <= 1:
        for hwnd, _src, dst, _m, raise_top in valid_items:
            move_window_exact(hwnd, *dst, raise_top=raise_top, activate=False)
        return

    step_delay = duration_s / steps
    for i in range(1, steps + 1):
        t = i / steps
        e = 1.0 - (1.0 - t) ** 3

        hdwp = user32.BeginDeferWindowPos(len(valid_items))
        for hwnd, (sx, sy, sw, sh), (dx, dy, dw, dh), (ml, mt, mr, mb), raise_top in valid_items:
            cx = sx + (dx - sx) * e
            cy = sy + (dy - sy) * e
            cw = sw + (dw - sw) * e
            ch = sh + (dh - sh) * e

            ax = int(round(cx - ml))
            ay = int(round(cy - mt))
            aw = max(120, int(round(cw + ml + mr)))
            ah = max(80, int(round(ch + mt + mb)))

            flags = SWP_NOACTIVATE | SWP_SHOWWINDOW
            if not (raise_top and i == steps):
                flags |= SWP_NOZORDER
            insert_after = HWND_TOP if (raise_top and i == steps) else 0

            if hdwp:
                hdwp = user32.DeferWindowPos(hdwp, hwnd, insert_after, ax, ay, aw, ah, flags)
            else:
                user32.SetWindowPos(hwnd, insert_after, ax, ay, aw, ah, flags)

        if hdwp:
            user32.EndDeferWindowPos(hdwp)

        if i < steps:
            time.sleep(step_delay)


# --- DWM Live Thumbnails (Proportional Hardware-Accelerated Scaling) ---

def register_dwm_thumbnail(dest_hwnd: int, src_hwnd: int) -> Optional[int]:
    """Register a live DWM thumbnail of src_hwnd inside dest_hwnd."""
    if not dest_hwnd or not src_hwnd:
        return None
    thumb = wintypes.HANDLE(0)
    hr = dwmapi.DwmRegisterThumbnail(dest_hwnd, src_hwnd, ctypes.byref(thumb))
    if hr != 0 or not thumb.value:
        return None
    return int(thumb.value)


def unregister_dwm_thumbnail(thumb_id: Optional[int]) -> None:
    if thumb_id:
        try:
            dwmapi.DwmUnregisterThumbnail(wintypes.HANDLE(thumb_id))
        except Exception:
            pass


def update_dwm_thumbnail(
    thumb_id: int,
    dest_rect: tuple[int, int, int, int],  # (left, top, right, bottom)
    opacity: int = 255,
    client_only: bool = False,
) -> bool:
    """Update destination rect for a DWM thumbnail, preserving source aspect ratio cleanly."""
    if not thumb_id:
        return False

    dl, dt, dr, db = dest_rect
    box_w = max(1, dr - dl)
    box_h = max(1, db - dt)

    # Query source size so we preserve exact aspect ratio inside the card
    src_sz = SIZE(0, 0)
    hr_sz = dwmapi.DwmQueryThumbnailSourceSize(wintypes.HANDLE(thumb_id), ctypes.byref(src_sz))
    if hr_sz == 0 and src_sz.cx > 0 and src_sz.cy > 0:
        src_ratio = src_sz.cx / src_sz.cy
        box_ratio = box_w / box_h
        if src_ratio > box_ratio:
            fit_w = box_w
            fit_h = max(1, int(round(box_w / src_ratio)))
        else:
            fit_h = box_h
            fit_w = max(1, int(round(box_h * src_ratio)))
        off_x = dl + (box_w - fit_w) // 2
        off_y = dt + (box_h - fit_h) // 2
        final_rect = RECT(off_x, off_y, off_x + fit_w, off_y + fit_h)
    else:
        final_rect = RECT(dl, dt, dr, db)

    props = DWM_THUMBNAIL_PROPERTIES()
    props.dwFlags = (
        DWM_TNP_RECTDESTINATION
        | DWM_TNP_OPACITY
        | DWM_TNP_VISIBLE
        | DWM_TNP_SOURCECLIENTAREAONLY
    )
    props.rcDestination = final_rect
    props.opacity = max(0, min(255, opacity))
    props.fVisible = True
    props.fSourceClientAreaOnly = bool(client_only)

    hr = dwmapi.DwmUpdateThumbnailProperties(wintypes.HANDLE(thumb_id), ctypes.byref(props))
    return hr == 0


# --- Desktop Icon Right-to-Left Arranger ---

def _find_desktop_shell_and_listview() -> tuple[int, int]:
    """Locate Windows Explorer's desktop (SHELLDLL_DefView, SysListView32) handles."""
    progman = user32.FindWindowW("Progman", None)
    if progman:
        shell = user32.FindWindowExW(progman, None, "SHELLDLL_DefView", None)
        if shell:
            lv = user32.FindWindowExW(shell, None, "SysListView32", None)
            if lv:
                return (int(shell), int(lv))

    found_shell = 0
    found_lv = 0

    def enum_cb(hwnd: int, _lparam: int) -> bool:
        nonlocal found_shell, found_lv
        shell = user32.FindWindowExW(hwnd, None, "SHELLDLL_DefView", None)
        if shell:
            lv = user32.FindWindowExW(shell, None, "SysListView32", None)
            if lv:
                found_shell = int(shell)
                found_lv = int(lv)
                return False
        return True

    user32.EnumWindows(WNDENUMPROC(enum_cb), 0)
    return (found_shell, found_lv)


def _find_desktop_listview() -> int:
    """Locate Windows Explorer's desktop SysListView32 handle."""
    return _find_desktop_shell_and_listview()[1]


def are_desktop_icons_visible() -> Optional[bool]:
    """Return True if Windows desktop icons are currently shown, False if hidden, None if unavailable."""
    _shell, lv = _find_desktop_shell_and_listview()
    if not lv:
        return None
    return bool(user32.IsWindowVisible(lv))


def toggle_desktop_icons_visibility() -> Optional[bool]:
    """Toggle Windows native 'Show desktop icons' setting. Returns new visibility state or None."""
    shell, lv = _find_desktop_shell_and_listview()
    if not shell or not lv:
        return None
    WM_COMMAND = 0x0111
    TOGGLE_DESKTOP_ICONS_CMD = 0x7402
    user32.SendMessageW(shell, WM_COMMAND, TOGGLE_DESKTOP_ICONS_CMD, 0)
    return bool(user32.IsWindowVisible(lv))


def align_desktop_icons_right(
    col_width: int = 82,
    row_height: int = 84,
    margin_right: int = 18,
    margin_top: int = 16,
    margin_bottom: int = 16,
) -> tuple[bool, int]:
    """
    Arrange all desktop shortcut icons into columns starting from the RIGHT edge going left.
    Note: Requires Windows desktop 'Auto arrange icons' (自动排列图标) to be unchecked.
    Returns (success, icon_count).
    """
    lv = _find_desktop_listview()
    if not lv:
        return (False, 0)

    count = int(user32.SendMessageW(lv, LVM_GETITEMCOUNT, 0, 0))
    if count <= 0:
        return (True, 0)

    left, top, right, bottom = get_work_area()
    avail_h = max(row_height, (bottom - top) - margin_top - margin_bottom)
    max_rows = max(1, avail_h // row_height)

    for i in range(count):
        col = i // max_rows
        row = i % max_rows
        x = max(left + 10, (right - left) - margin_right - (col + 1) * col_width + 12)
        y = margin_top + row * row_height
        lparam = ((y & 0xFFFF) << 16) | (x & 0xFFFF)
        user32.SendMessageW(lv, LVM_SETITEMPOSITION, i, lparam)

    return (True, count)


def get_cursor_pos() -> tuple[int, int]:
    """Return current screen-space mouse pointer position (x, y)."""
    pt = POINT(0, 0)
    if user32.GetCursorPos(ctypes.byref(pt)):
        return (int(pt.x), int(pt.y))
    return (-99999, -99999)


def is_left_mouse_down() -> bool:
    """Return True if the primary (left) mouse button is currently pressed."""
    return bool(user32.GetAsyncKeyState(VK_LBUTTON) & 0x8000)


def make_window_clickthrough(hwnd: int) -> None:
    """Make an overlay window mouse click-through and non-activating so it never disrupts dragging."""
    if not hwnd:
        return
    ex_style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
    new_style = ex_style | WS_EX_TRANSPARENT | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW
    user32.SetWindowLongW(hwnd, GWL_EXSTYLE, new_style)


def send_window_to_bottom(hwnd: int) -> bool:
    """Push a window behind other windows without moving/resizing or activating it."""
    if not is_window_valid(hwnd):
        return False
    return bool(
        user32.SetWindowPos(
            hwnd,
            HWND_BOTTOM,
            0,
            0,
            0,
            0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_ASYNCWINDOWPOS,
        )
    )


def focus_desktop() -> None:
    """Move keyboard focus cleanly to the Windows desktop shell so a parked window doesn't hold focus."""
    try:
        shell = user32.GetShellWindow()
        if shell:
            user32.SetForegroundWindow(shell)
    except Exception:
        pass


class _ACCENT_POLICY(ctypes.Structure):
    _fields_ = [
        ("AccentState", ctypes.c_int),
        ("AccentFlags", ctypes.c_int),
        ("GradientColor", wintypes.DWORD),
        ("AnimationId", ctypes.c_int),
    ]


class _WINDOWCOMPOSITIONATTRIBDATA(ctypes.Structure):
    _fields_ = [
        ("Attribute", ctypes.c_int),
        ("Data", ctypes.POINTER(_ACCENT_POLICY)),
        ("SizeOfData", ctypes.c_size_t),
    ]


def apply_window_blur_mode(hwnd: int, mode: str) -> bool:
    """
    Apply TranslucentTB-style DWM composition mode to a window HWND:
    - 'blur': ACCENT_ENABLE_BLURBEHIND (磨砂)
    - 'acrylic': ACCENT_ENABLE_ACRYLICBLURBEHIND (亚克力)
    - anything else: ACCENT_DISABLED (默认 / 透明 / 半透明 handled via alpha)
    """
    if not hwnd:
        return False
    try:
        set_wca = user32.SetWindowCompositionAttribute
        set_wca.argtypes = [wintypes.HWND, ctypes.POINTER(_WINDOWCOMPOSITIONATTRIBDATA)]
        set_wca.restype = wintypes.BOOL
        if mode == "blur":
            pol = _ACCENT_POLICY(3, 2, 0x55181B22, 0)
        elif mode == "acrylic":
            pol = _ACCENT_POLICY(4, 2, 0xAA181B22, 0)
        else:
            pol = _ACCENT_POLICY(0, 0, 0, 0)
        data = _WINDOWCOMPOSITIONATTRIBDATA(19, ctypes.pointer(pol), ctypes.sizeof(pol))
        return bool(set_wca(hwnd, ctypes.byref(data)))
    except Exception:
        return False


class ForegroundAndHotkeyWatcher:
    """Background Win32 message-loop thread for foreground/minimize/movesize events and global hotkey."""

    def __init__(
        self,
        on_foreground: Callable[[int], None],
        on_minimize: Optional[Callable[[int], None]] = None,
        on_movesize_start: Optional[Callable[[int], None]] = None,
        on_movesize_end: Optional[Callable[[int], None]] = None,
        on_hotkey: Optional[Callable[[], None]] = None,
        hotkey_vk: int = 0x20,  # VK_SPACE
        hotkey_mods: int = MOD_CONTROL | MOD_ALT | MOD_NOREPEAT,
    ) -> None:
        self._on_foreground = on_foreground
        self._on_minimize = on_minimize
        self._on_movesize_start = on_movesize_start
        self._on_movesize_end = on_movesize_end
        self._on_hotkey = on_hotkey
        self._hotkey_vk = hotkey_vk
        self._hotkey_mods = hotkey_mods
        self._thread: Optional[threading.Thread] = None
        self._thread_id: int = 0
        self._running = False
        self._cb_ref = None
        self.hotkey_registered = False

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._running = False
        if self._thread_id:
            user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)

    def _run(self) -> None:
        self._thread_id = kernel32.GetCurrentThreadId()

        def win_event_proc(
            _hook,
            event,
            hwnd,
            _id_object,
            _id_child,
            _event_thread,
            _event_time,
        ) -> None:
            if not hwnd:
                return
            try:
                if event == EVENT_SYSTEM_FOREGROUND:
                    self._on_foreground(int(hwnd))
                elif event == EVENT_SYSTEM_MINIMIZESTART and self._on_minimize:
                    self._on_minimize(int(hwnd))
                elif event == EVENT_SYSTEM_MOVESIZESTART and self._on_movesize_start:
                    self._on_movesize_start(int(hwnd))
                elif event == EVENT_SYSTEM_MOVESIZEEND and self._on_movesize_end:
                    self._on_movesize_end(int(hwnd))
            except Exception:
                pass

        self._cb_ref = WINEVENTPROC(win_event_proc)
        hook_fg = user32.SetWinEventHook(
            EVENT_SYSTEM_FOREGROUND,
            EVENT_SYSTEM_FOREGROUND,
            0,
            self._cb_ref,
            0,
            0,
            WINEVENT_OUTOFCONTEXT | WINEVENT_SKIPOWNPROCESS,
        )
        hook_min = user32.SetWinEventHook(
            EVENT_SYSTEM_MINIMIZESTART,
            EVENT_SYSTEM_MINIMIZESTART,
            0,
            self._cb_ref,
            0,
            0,
            WINEVENT_OUTOFCONTEXT | WINEVENT_SKIPOWNPROCESS,
        )
        hook_ms = user32.SetWinEventHook(
            EVENT_SYSTEM_MOVESIZESTART,
            EVENT_SYSTEM_MOVESIZEEND,
            0,
            self._cb_ref,
            0,
            0,
            WINEVENT_OUTOFCONTEXT | WINEVENT_SKIPOWNPROCESS,
        )

        hotkey_id = 1
        if self._on_hotkey is not None:
            self.hotkey_registered = bool(
                user32.RegisterHotKey(None, hotkey_id, self._hotkey_mods, self._hotkey_vk)
            )

        msg = MSG()
        while self._running:
            ret = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
            if ret <= 0:
                break
            if msg.message == WM_HOTKEY and msg.wParam == hotkey_id and self._on_hotkey:
                try:
                    self._on_hotkey()
                except Exception:
                    pass
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

        if self.hotkey_registered:
            user32.UnregisterHotKey(None, hotkey_id)
        if hook_fg:
            user32.UnhookWinEvent(hook_fg)
        if hook_min:
            user32.UnhookWinEvent(hook_min)
        if hook_ms:
            user32.UnhookWinEvent(hook_ms)
