"""Core Stage Manager (Watchdog-Protected Proportional DWM Preview) & On-Demand Split Layouts."""

from __future__ import annotations

import atexit
from dataclasses import dataclass
import json
import os
import time
from typing import Callable, Optional

from layouts import (
    Rect,
    StageManagerGeometry,
    THREE_WINDOW_PRESETS,
    TWO_WINDOW_PRESETS,
    compute_stage_manager_layout,
    compute_three_window_layout,
    compute_two_window_layout,
)
from win32_api import (
    WindowInfo,
    align_desktop_icons_right,
    focus_desktop,
    get_foreground_window,
    get_virtual_screen_bounds,
    get_visible_windows,
    get_window_rect,
    get_window_title,
    get_work_area,
    is_window_minimized,
    is_window_valid,
    minimize_window,
    minimize_window_with_restore_rect,
    move_window_exact,
)

STATE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_parked_recovery.json")


@dataclass
class ArrangeResult:
    mode: str  # "none" | "two" | "three" | "stage" | "restored" | "icons"
    window_count: int
    message: str
    stage_active: bool = False


@dataclass
class DropTarget:
    slot_index: int
    highlight_rect: Rect
    title: str
    subtitle: str
    will_push_out: bool = False


class StageManagerController:
    """
    Single-threaded controller (called exclusively on the UI main thread):
    - ZERO cross-thread locks -> deadlocks are mathematically impossible.
    - Inactive dock windows are parked off-screen at full 16:9 size so:
      1) Dragging the main window to the left dock (or minimizing it) leaves the right side
         100% CLEAN & EMPTY — no window pops up from behind!
      2) Left DWM thumbnails stay 60fps & proportionally scaled.
    - Every parked HWND is persisted atomically to `_parked_recovery.json` and guarded by
      `watchdog.py` (0% CPU kernel wait), so even if this process is force-killed in Task Manager,
      all windows are restored back onto the screen within milliseconds!
    """

    def __init__(
        self,
        on_status_change: Optional[Callable[[ArrangeResult], None]] = None,
        on_dock_update: Optional[Callable[[list[int], list[Rect]], None]] = None,
        on_dock_hide: Optional[Callable[[], None]] = None,
    ) -> None:
        self._on_status_change = on_status_change
        self._on_dock_update = on_dock_update
        self._on_dock_hide = on_dock_hide

        # User preferences
        self.two_preset: str = "left_right"
        self.three_preset: str = "main_left_2_right"
        self.slot_count: int = 5  # Default: 5 stacked 16:9 preview cards on left
        self.split_top_reserve: int = 44

        # Runtime state
        self.mode: str = "idle"
        self.stage_active: bool = False
        self.main_hwnd: Optional[int] = None
        self.side_slots: list[int] = []
        self.parked_hwnds: set[int] = set()
        self.geometry: Optional[StageManagerGeometry] = None
        self.saved_rects: dict[int, Rect] = {}
        self._ignore_until: float = 0.0
        self._toolbar_hwnd: Optional[int] = None

        atexit.register(self._atexit_restore_parked)

    def set_toolbar_hwnd(self, hwnd: int) -> None:
        self._toolbar_hwnd = hwnd

    def _get_target_work_area(self) -> tuple[int, int, int, int]:
        return get_work_area(self._toolbar_hwnd)

    def _get_park_origin(self, slot_idx: int = 0) -> tuple[int, int]:
        """
        Park at the far right edge with a staggered 1px on-screen strip per slot
        (kept inside the 8px right margin, at HWND_BOTTOM).
        Keeping >=1px uncovered on-screen prevents Chromium/Electron/Bilibili/Douyin
        from entering OCCLUDED state and turning their hardware video layers black/frozen.
        """
        _vl, _vt, vr, _vb = get_virtual_screen_bounds()
        _wl, wt, wr, _wb = self._get_target_work_area()
        peek_right = wr if wr >= vr else vr
        peek_px = 1 + min(max(0, slot_idx), 7)
        py = self.geometry.main_rect[1] if self.geometry else (wt + 42)
        return (peek_right - peek_px, py)

    def _sync_recovery_file(self) -> None:
        """Atomically persist all currently parked HWNDs and their restore rects for watchdog.py."""
        try:
            wl, wt, wr, wb = self._get_target_work_area()
            fallback_w = min(1440, int((wr - wl) * 0.72))
            fallback_h = min(810, int((wb - wt) * 0.72))
            fallback_rect = [
                wl + (wr - wl - fallback_w) // 2,
                wt + (wb - wt - fallback_h) // 2,
                fallback_w,
                fallback_h,
            ]
            rects_map = {}
            for h in self.parked_hwnds:
                if is_window_valid(h) and not is_window_minimized(h):
                    r = self.saved_rects.get(h)
                    rects_map[str(h)] = list(r) if r else fallback_rect
            tmp_path = STATE_FILE + ".tmp"
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump({"rects": rects_map}, f)
            os.replace(tmp_path, STATE_FILE)
        except Exception:
            pass

    def _park_window(self, hwnd: int, main_w: int, main_h: int, slot_idx: int = 0) -> None:
        """Park an inactive Stage Manager window at full size with 1px uncovered edge-peek."""
        if not is_window_valid(hwnd) or is_window_minimized(hwnd):
            return
        px, py = self._get_park_origin(slot_idx)
        move_window_exact(hwnd, px, py, main_w, main_h, raise_top=False, activate=False, bottom=True)
        self.parked_hwnds.add(hwnd)
        self._sync_recovery_file()

    def _repark_all_slots(self, main_w: int, main_h: int) -> None:
        """Ensure every parked slot has a staggered 1px uncovered edge and deterministic Z-order."""
        prev_hwnd: Optional[int] = None
        for idx, h in enumerate(self.side_slots):
            if is_window_valid(h) and not is_window_minimized(h):
                px, py = self._get_park_origin(idx)
                move_window_exact(
                    h,
                    px,
                    py,
                    main_w,
                    main_h,
                    raise_top=False,
                    activate=False,
                    bottom=(prev_hwnd is None),
                    insert_after_hwnd=prev_hwnd,
                )
                self.parked_hwnds.add(h)
                prev_hwnd = h
        self._sync_recovery_file()

    def _unpark_all_to_saved_or_main(self) -> None:
        """Bring all parked off-screen windows back onto the visible monitor."""
        if not self.parked_hwnds:
            self._sync_recovery_file()
            return
        wl, wt, wr, wb = self._get_target_work_area()
        fallback_w = min(1440, int((wr - wl) * 0.72))
        fallback_h = min(810, int((wb - wt) * 0.72))
        fallback_x = wl + (wr - wl - fallback_w) // 2
        fallback_y = wt + (wb - wt - fallback_h) // 2

        for hwnd in list(self.parked_hwnds):
            if is_window_valid(hwnd) and not is_window_minimized(hwnd):
                rect = self.saved_rects.get(hwnd, (fallback_x, fallback_y, fallback_w, fallback_h))
                move_window_exact(hwnd, *rect, raise_top=False, activate=False)
        self.parked_hwnds.clear()
        self._sync_recovery_file()

    def _atexit_restore_parked(self) -> None:
        try:
            self._unpark_all_to_saved_or_main()
        except Exception:
            pass

    def _is_large_enough_for_stage(self, rect: Rect, slot_size: tuple[int, int]) -> bool:
        """
        Size threshold filter:
        Only manage windows strictly larger than a left Stage Manager slot.
        Small utility/reminder windows (e.g. 管家提醒) are left completely untouched.
        """
        _x, _y, w, h = rect
        sw, sh = slot_size
        if w <= sw and h <= sh:
            return False
        if (w * h) <= (sw * sh):
            return False
        return True

    def _enumerate_windows(
        self,
        *,
        min_slot_size: Optional[tuple[int, int]] = None,
    ) -> tuple[tuple[int, int, int, int], list[WindowInfo]]:
        work_area = self._get_target_work_area()
        exclude = {self._toolbar_hwnd} if self._toolbar_hwnd else set()
        active_parked = {h for h in self.parked_hwnds if is_window_valid(h) and not is_window_minimized(h)}
        windows = get_visible_windows(
            exclude_hwnds=exclude,
            monitor_work_area=work_area,
            include_hwnds=active_parked,
        )

        if min_slot_size is not None:
            windows = [
                w
                for w in windows
                if w.hwnd in active_parked or self._is_large_enough_for_stage(w.rect, min_slot_size)
            ]

        fg = get_foreground_window()
        for i, w in enumerate(windows):
            if w.hwnd == fg and i > 0:
                windows.insert(0, windows.pop(i))
                break
        return work_area, windows

    def _save_original_rects(self, windows: list[WindowInfo]) -> None:
        for w in windows:
            if w.hwnd not in self.saved_rects and w.hwnd not in self.parked_hwnds:
                self.saved_rects[w.hwnd] = w.rect

    def _notify(self, result: ArrangeResult) -> None:
        if self._on_status_change:
            try:
                self._on_status_change(result)
            except Exception:
                pass

    def _update_dock(self) -> None:
        if self._on_dock_update and self.geometry is not None and self.stage_active:
            try:
                self._on_dock_update(list(self.side_slots), list(self.geometry.slot_rects))
            except Exception:
                pass

    def _hide_dock(self) -> None:
        if self._on_dock_hide:
            try:
                self._on_dock_hide()
            except Exception:
                pass

    def _preset_name(self, presets, key: str) -> str:
        for p in presets:
            if p.key == key:
                return p.name
        return key

    # --- Primary Default Action: 16:9 Stage Manager ---

    def smart_arrange(self) -> ArrangeResult:
        """Default one-click layout: enters 16:9 Stage Manager."""
        return self.apply_stage_manager()

    def apply_stage_manager(self) -> ArrangeResult:
        work_area = self._get_target_work_area()
        geom = compute_stage_manager_layout(work_area, slot_count=self.slot_count)
        _wa, windows = self._enumerate_windows(min_slot_size=geom.slot_size)

        if not windows:
            self.stage_active = False
            self.mode = "idle"
            self._hide_dock()
            res = ArrangeResult("none", 0, "未检测到需要台前调度的大窗口", stage_active=False)
            self._notify(res)
            return res

        self._save_original_rects(windows)

        main_win = windows[0]
        side_wins = windows[1:]

        self.mode = "stage"
        self.stage_active = True
        self.geometry = geom
        self.main_hwnd = main_win.hwnd
        self.side_slots = [w.hwnd for w in side_wins]
        self._ignore_until = time.monotonic() + 0.50

        mx, my, mw, mh = geom.main_rect

        # Park side windows with 1px uncovered edge-peek at full size (protected by watchdog.py!)
        self.parked_hwnds.discard(main_win.hwnd)
        self._repark_all_slots(mw, mh)

        # Raise and focus the active Main Stage window on the right
        move_window_exact(main_win.hwnd, mx, my, mw, mh, raise_top=True, activate=True)
        self._sync_recovery_file()
        self._update_dock()

        count = len(windows)
        res = ArrangeResult(
            "stage",
            count,
            f"台前调度中 · {count}窗 (左侧等比例预览)",
            stage_active=True,
        )
        self._notify(res)
        return res

    # --- On-Demand 2-Window & 3-Window Split Layouts ---

    def apply_two_layout(self, preset: Optional[str] = None) -> ArrangeResult:
        if preset:
            self.two_preset = preset
        work_area = self._get_target_work_area()
        geom = compute_stage_manager_layout(work_area, slot_count=self.slot_count)
        _wa, windows = self._enumerate_windows(min_slot_size=geom.slot_size)
        if len(windows) < 2:
            res = ArrangeResult("none", len(windows), "需要至少 2 个大窗口才能使用双窗布局", False)
            self._notify(res)
            return res

        self._save_original_rects(windows)
        self.stage_active = False
        self.mode = "two"
        self.main_hwnd = None
        self.side_slots = []
        self.geometry = None
        self._hide_dock()

        chosen = windows[:2]
        for w in chosen:
            self.parked_hwnds.discard(w.hwnd)
        self._unpark_all_to_saved_or_main()

        rects = compute_two_window_layout(
            work_area,
            preset=self.two_preset,
            top_reserve=self.split_top_reserve,
        )
        self._ignore_until = time.monotonic() + 0.4
        for i in range(2):
            move_window_exact(chosen[i].hwnd, *rects[i], raise_top=(i == 0), activate=(i == 0))

        name = self._preset_name(TWO_WINDOW_PRESETS, self.two_preset)
        res = ArrangeResult("two", 2, f"双窗 · {name}", stage_active=False)
        self._notify(res)
        return res

    def apply_three_layout(self, preset: Optional[str] = None) -> ArrangeResult:
        if preset:
            self.three_preset = preset
        work_area = self._get_target_work_area()
        geom = compute_stage_manager_layout(work_area, slot_count=self.slot_count)
        _wa, windows = self._enumerate_windows(min_slot_size=geom.slot_size)
        if len(windows) < 3:
            res = ArrangeResult("none", len(windows), "需要至少 3 个大窗口才能使用三窗布局", False)
            self._notify(res)
            return res

        self._save_original_rects(windows)
        self.stage_active = False
        self.mode = "three"
        self.main_hwnd = None
        self.side_slots = []
        self.geometry = None
        self._hide_dock()

        chosen = windows[:3]
        for w in chosen:
            self.parked_hwnds.discard(w.hwnd)
        self._unpark_all_to_saved_or_main()

        rects = compute_three_window_layout(
            work_area,
            preset=self.three_preset,
            top_reserve=self.split_top_reserve,
        )
        self._ignore_until = time.monotonic() + 0.4
        for i in range(3):
            move_window_exact(chosen[i].hwnd, *rects[i], raise_top=(i == 0), activate=(i == 0))

        name = self._preset_name(THREE_WINDOW_PRESETS, self.three_preset)
        res = ArrangeResult("three", 3, f"三窗 · {name}", stage_active=False)
        self._notify(res)
        return res

    # --- Stage Manager Interactive Swapping & True Minimize ---

    def swap_from_dock(self, _slot_idx: int, clicked_hwnd: int) -> None:
        """Called when the user clicks one of the left 16:9 preview cards."""
        if not self.stage_active or self.geometry is None:
            return
        if clicked_hwnd not in self.side_slots:
            return
        if not is_window_valid(clicked_hwnd):
            self.side_slots.remove(clicked_hwnd)
            self.parked_hwnds.discard(clicked_hwnd)
            self._sync_recovery_file()
            self._update_dock()
            return

        idx = self.side_slots.index(clicked_hwnd)
        old_main = self.main_hwnd
        mx, my, mw, mh = self.geometry.main_rect

        self._ignore_until = time.monotonic() + 0.45
        self.main_hwnd = clicked_hwnd
        self.parked_hwnds.discard(clicked_hwnd)

        # Old main returns into this exact left preview slot (if still valid & not minimized)
        if old_main and old_main != clicked_hwnd and is_window_valid(old_main) and not is_window_minimized(old_main):
            self.side_slots[idx] = old_main
        else:
            self.side_slots.pop(idx)
        self._repark_all_slots(mw, mh)

        # Bring clicked window into the huge right 16:9 Main Stage
        move_window_exact(
            clicked_hwnd,
            mx,
            my,
            mw,
            mh,
            raise_top=True,
            activate=True,
            restore_minimized=True,
        )

        self._update_dock()

        short_title = get_window_title(clicked_hwnd)[:16]
        total = 1 + len(self.side_slots)
        self._notify(ArrangeResult("stage", total, f"台前调度 · {short_title}", stage_active=True))

    def _minimize_parked_to_taskbar(self, hwnd: int) -> None:
        """
        Atomically set the window's normal/restored rect ON-SCREEN and minimize it via SetWindowPlacement.
        Guarantees clicking it later on the taskbar ALWAYS restores it ON-SCREEN (never off-screen!).
        """
        self.parked_hwnds.discard(hwnd)
        if is_window_valid(hwnd):
            if self.geometry is not None:
                restore_rect = self.geometry.main_rect
            else:
                wl, wt, wr, wb = self._get_target_work_area()
                rw = min(1440, int((wr - wl) * 0.72))
                rh = min(860, int((wb - wt) * 0.75))
                restore_rect = (wl + (wr - wl - rw) // 2, wt + (wb - wt - rh) // 2, rw, rh)
            minimize_window_with_restore_rect(hwnd, restore_rect)
        self._sync_recovery_file()

    def minimize_from_dock(self, _slot_idx: int, hwnd: int) -> None:
        """Called when the user clicks '—' on a left 16:9 preview card: truly minimize to taskbar."""
        self._ignore_until = time.monotonic() + 0.35
        if hwnd in self.side_slots:
            self.side_slots.remove(hwnd)
        self._minimize_parked_to_taskbar(hwnd)
        self._update_dock()
        total = (1 if self.main_hwnd else 0) + len(self.side_slots)
        self._notify(ArrangeResult("stage", total, f"台前调度中 · {total}窗", stage_active=True))

    # --- Drag-and-Drop Window into Left Stage Manager Dock ---

    def can_dock_window(self, hwnd: int, init_rect: Rect) -> bool:
        """Return True if a dragged window is eligible to be dropped into the left Stage Manager dock."""
        if not self.stage_active or self.geometry is None:
            return False
        if not hwnd or hwnd == self._toolbar_hwnd or not is_window_valid(hwnd):
            return False
        if is_window_minimized(hwnd):
            return False
        if hwnd == self.main_hwnd or hwnd in self.side_slots:
            return True
        return self._is_large_enough_for_stage(init_rect, self.geometry.slot_size)

    def hit_test_dock_drop(
        self,
        cursor_x: int,
        cursor_y: int,
        dragging_hwnd: Optional[int] = None,
    ) -> Optional[DropTarget]:
        """
        Strict MOUSE CURSOR hit-test against the left Stage Manager dock column.
        Returns the target slot & blue highlight prompt, or None if cursor is outside.
        """
        if not self.stage_active or self.geometry is None:
            return None
        slot_rects = self.geometry.slot_rects
        if not slot_rects:
            return None

        first_x, first_y, slot_w, _ = slot_rects[0]
        last_y = slot_rects[-1][1] + slot_rects[-1][3]

        if not (first_x - 10 <= cursor_x <= first_x + slot_w + 10):
            return None
        if not (first_y - 10 <= cursor_y <= last_y + 10):
            return None

        raw_idx = 0
        best_dist = 10**9
        for i, (_sx, sy, _sw, sh) in enumerate(slot_rects):
            if sy <= cursor_y <= sy + sh:
                raw_idx = i
                break
            center_y = sy + sh / 2.0
            dist = abs(cursor_y - center_y)
            if dist < best_dist:
                best_dist = dist
                raw_idx = i

        visible_slots = self.geometry.visible_slots
        already_in_dock = dragging_hwnd is not None and dragging_hwnd in self.side_slots
        existing_count = len(self.side_slots) - (1 if already_in_dock else 0)

        insert_idx = min(raw_idx, existing_count, visible_slots - 1)
        will_push_out = existing_count >= visible_slots
        will_shift = insert_idx < existing_count

        if will_push_out:
            title = f"⬇ 松开插入第 {insert_idx + 1} 格"
            subtitle = "下方窗口顺延下移，最底窗口将最小化到任务栏"
        elif will_shift:
            title = f"⬇ 松开插入第 {insert_idx + 1} 格"
            subtitle = "原位置及下方窗口将顺延下移"
        else:
            title = f"＋ 松开放入左侧第 {insert_idx + 1} 格"
            subtitle = "加入台前调度待机栏"

        return DropTarget(
            slot_index=insert_idx,
            highlight_rect=slot_rects[insert_idx],
            title=title,
            subtitle=subtitle,
            will_push_out=will_push_out,
        )

    def dock_window_at(self, hwnd: int, insert_idx: int) -> ArrangeResult:
        """
        Insert a dragged window into `side_slots` at `insert_idx`:
        - Existing windows at `insert_idx` and below shift down by 1.
        - If the dock overflows `visible_slots`, the bottom-most window is minimized to the taskbar.
        - If the dragged window WAS the Main Stage window, the right Main Stage stays 100% EMPTY
          (NO window pops out from the left dock to swap with it!).
        """
        if not self.stage_active or self.geometry is None or not is_window_valid(hwnd):
            return ArrangeResult("none", 0, "未处于台前调度模式", stage_active=self.stage_active)

        if hwnd not in self.saved_rects and hwnd not in self.parked_hwnds:
            self.saved_rects[hwnd] = get_window_rect(hwnd)

        was_main = hwnd == self.main_hwnd
        if was_main:
            self.main_hwnd = None

        if hwnd in self.side_slots:
            self.side_slots.remove(hwnd)

        visible_slots = self.geometry.visible_slots
        clamped_idx = max(0, min(insert_idx, len(self.side_slots), visible_slots - 1))
        self.side_slots.insert(clamped_idx, hwnd)

        # Overflow: push bottom-most window(s) out into the Windows taskbar!
        pushed_out = 0
        while len(self.side_slots) > visible_slots:
            overflow_hwnd = self.side_slots.pop()
            self._minimize_parked_to_taskbar(overflow_hwnd)
            pushed_out += 1

        mx, my, mw, mh = self.geometry.main_rect
        self._ignore_until = time.monotonic() + 0.50

        # Park the dropped window (and re-sync staggered 1px edge-peek Z-order)
        self._repark_all_slots(mw, mh)

        if self.main_hwnd and is_window_valid(self.main_hwnd) and not is_window_minimized(self.main_hwnd):
            # User dragged an extra/taskbar window into the dock while a main window was open: keep main window as-is
            move_window_exact(self.main_hwnd, mx, my, mw, mh, raise_top=True, activate=True)
        else:
            # Right Main Stage is now cleanly EMPTY — move focus to desktop, NEVER pop another window out!
            self.main_hwnd = None
            focus_desktop()

        self._update_dock()

        total = (1 if self.main_hwnd else 0) + len(self.side_slots)
        if pushed_out > 0:
            msg = f"已放入第 {clamped_idx + 1} 格 ({pushed_out}窗挤入任务栏)"
        else:
            msg = f"已放入左侧第 {clamped_idx + 1} 格 · 主屏已留空" if self.main_hwnd is None else f"已放入左侧第 {clamped_idx + 1} 格 · 共{total}窗"
        res = ArrangeResult("stage", total, msg, stage_active=True)
        self._notify(res)
        return res

    def on_window_minimized(self, hwnd: int) -> None:
        """True minimize: leaves the right side cleanly empty, never forces another window out."""
        if not self.stage_active:
            return
        if hwnd == self.main_hwnd:
            self.main_hwnd = None
            self._ignore_until = time.monotonic() + 0.45
            focus_desktop()
            total = len(self.side_slots)
            self._notify(ArrangeResult("stage", total, f"台前调度 · 主窗已最小化 ({total}窗待命)", stage_active=True))
        elif hwnd in self.side_slots:
            self.side_slots.remove(hwnd)
            self.parked_hwnds.discard(hwnd)
            self._sync_recovery_file()
            self._ignore_until = time.monotonic() + 0.30
            self._update_dock()

    def on_foreground_changed(self, hwnd: int) -> None:
        """
        1. If the user clicks a parked window's icon on the Taskbar / Alt+Tab, bring it into Main Stage.
        2. Safety net: if ANY newly activated window is off-screen (e.g. restored from taskbar),
           immediately pull it back on-screen to main_rect!
        """
        if not self.stage_active or self.geometry is None:
            return
        if time.monotonic() < self._ignore_until:
            return
        if hwnd == self.main_hwnd or hwnd == self._toolbar_hwnd:
            return
        if hwnd in self.side_slots:
            idx = self.side_slots.index(hwnd)
            self.swap_from_dock(idx, hwnd)
            return

        # Safety net: never let an activated window stay off-screen
        if is_window_valid(hwnd) and not is_window_minimized(hwnd):
            wl, wt, wr, wb = self._get_target_work_area()
            cx, cy, cw, ch = get_window_rect(hwnd)
            if cw >= 120 and ch >= 80 and (cx >= wr - 40 or cx + cw <= wl + 40 or cy >= wb - 40):
                mx, my, mw, mh = self.geometry.main_rect
                move_window_exact(hwnd, mx, my, mw, mh, raise_top=True, activate=True)

    def prune_dead_slots(self) -> None:
        """Remove any closed or minimized windows from side_slots so no ghost cards remain."""
        if not self.stage_active:
            return
        if self.main_hwnd and (not is_window_valid(self.main_hwnd) or is_window_minimized(self.main_hwnd)):
            self.main_hwnd = None

        alive = [
            h
            for h in self.side_slots
            if is_window_valid(h) and not is_window_minimized(h)
        ]
        if len(alive) != len(self.side_slots):
            removed = set(self.side_slots) - set(alive)
            for h in removed:
                self.parked_hwnds.discard(h)
            self.side_slots = alive
            self._sync_recovery_file()
            self._update_dock()
            total = (1 if self.main_hwnd else 0) + len(self.side_slots)
            self._notify(ArrangeResult("stage", total, f"台前调度中 · {total}窗", stage_active=True))

    # --- Desktop Icons & Restore ---

    def align_icons_right(self) -> ArrangeResult:
        ok, count = align_desktop_icons_right()
        if ok:
            msg = f"已将 {count} 个桌面图标靠右排列" if count > 0 else "未检测到桌面图标"
        else:
            msg = "未能访问桌面图标（请先取消右键“自动排列图标”）"
        res = ArrangeResult("icons", count, msg, stage_active=self.stage_active)
        self._notify(res)
        return res

    def restore_windows(self) -> ArrangeResult:
        self.stage_active = False
        self.mode = "idle"
        self.main_hwnd = None
        self.side_slots = []
        self.geometry = None
        self._ignore_until = time.monotonic() + 0.4
        self._hide_dock()

        restored = 0
        for hwnd, rect in list(self.saved_rects.items()):
            if is_window_valid(hwnd) and not is_window_minimized(hwnd):
                move_window_exact(hwnd, *rect, raise_top=False, activate=False)
                restored += 1
        self.parked_hwnds.clear()
        self.saved_rects.clear()
        self._sync_recovery_file()

        res = ArrangeResult(
            "restored",
            restored,
            f"已恢复 {restored} 个窗口原位" if restored else "已退出台前调度",
            stage_active=False,
        )
        self._notify(res)
        return res

    def shutdown(self) -> None:
        self.stage_active = False
        self._hide_dock()
        self._unpark_all_to_saved_or_main()
