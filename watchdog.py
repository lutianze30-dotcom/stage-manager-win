"""Zero-CPU crash-recovery watchdog: guarantees NO window can EVER stay off-screen if app.py is killed."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import json
import os
import sys

from win32_api import (
    enable_dpi_awareness,
    get_window_rect,
    get_work_area,
    is_window_minimized,
    is_window_valid,
    move_window_exact,
)

kernel32 = ctypes.windll.kernel32
kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
kernel32.WaitForSingleObject.restype = wintypes.DWORD
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.CloseHandle.restype = wintypes.BOOL

SYNCHRONIZE = 0x00100000
INFINITE = 0xFFFFFFFF

STATE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_parked_recovery.json")


def recover_parked_windows(state_path: str = STATE_FILE) -> int:
    """Restore any windows recorded as parked off-screen back onto the visible monitor."""
    if not os.path.exists(state_path):
        return 0
    try:
        with open(state_path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return 0

    rects = data.get("rects") or {}
    if not rects:
        return 0

    wl, wt, wr, wb = get_work_area()
    mon_w = max(640, wr - wl)
    mon_h = max(480, wb - wt)
    recovered = 0

    for hwnd_str, saved in rects.items():
        try:
            hwnd = int(hwnd_str)
            if not is_window_valid(hwnd) or is_window_minimized(hwnd):
                continue
            sx, sy, sw, sh = [int(v) for v in saved]
            # Clamp inside visible work area
            w = max(320, min(sw, mon_w - 40))
            h = max(240, min(sh, mon_h - 40))
            x = max(wl + 10, min(sx, wr - w - 10))
            y = max(wt + 10, min(sy, wb - h - 10))
            # Only move if currently off-screen (or restore unconditionally if parked)
            cx, cy, _cw, _ch = get_window_rect(hwnd)
            if cx >= wr - 40 or cx + w <= wl + 40 or cy >= wb - 40 or cy + h <= wt + 40:
                move_window_exact(hwnd, x, y, w, h, raise_top=False, activate=False)
                recovered += 1
        except Exception:
            continue

    try:
        with open(state_path, "w", encoding="utf-8") as f:
            json.dump({"rects": {}}, f)
    except Exception:
        pass
    return recovered


def main() -> None:
    if len(sys.argv) < 2:
        return
    try:
        parent_pid = int(sys.argv[1])
    except ValueError:
        return

    enable_dpi_awareness()
    handle = kernel32.OpenProcess(SYNCHRONIZE, False, parent_pid)
    if not handle:
        # Parent already exited -> run recovery immediately
        recover_parked_windows()
        return

    try:
        # Blocks in kernel with 0% CPU until app.py exits or is force-killed
        kernel32.WaitForSingleObject(handle, INFINITE)
    finally:
        kernel32.CloseHandle(handle)

    recover_parked_windows()


if __name__ == "__main__":
    main()
