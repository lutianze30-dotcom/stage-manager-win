"""Floating Control Bar UI for Windows 16:9 Stage Manager & On-Demand Split Layouts."""

from __future__ import annotations

import ctypes
import json
import os
import queue
import subprocess
import sys
import tkinter as tk
from typing import Optional

from desktop_drawer import DesktopDrawerPopup
from dock_overlay import DockOverlayManager
from layouts import Rect, THREE_WINDOW_PRESETS, TWO_WINDOW_PRESETS
from stage_manager import ArrangeResult, StageManagerController
from watchdog import recover_parked_windows
from win32_api import (
    ForegroundAndHotkeyWatcher,
    apply_window_blur_mode,
    enable_dpi_awareness,
    get_cursor_pos,
    get_foreground_window,
    get_window_pid,
    get_window_rect,
    get_work_area,
    is_left_mouse_down,
    is_window_fullscreen,
    is_window_maximized,
)

# Color Palette
BG_BAR = "#181B22"
BG_PANEL = "#1E222B"
BG_CARD = "#262B36"
BG_CARD_HOVER = "#313846"
CHROMA_KEY = "#010203"
ACCENT = "#3B82F6"
ACCENT_HOVER = "#2563EB"
GREEN = "#22C55E"
AMBER = "#F59E0B"
TEXT_PRIMARY = "#F3F4F6"
TEXT_SECONDARY = "#9CA3AF"
BORDER = "#323846"
DANGER_HOVER = "#EF4444"

BAR_PREFS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_bar_prefs.json")

BAR_STYLES: list[tuple[str, str]] = [
    ("default", "默认"),
    ("translucent", "半透明"),
    ("transparent", "透明"),
    ("blur", "磨砂"),
    ("acrylic", "亚克力"),
]


class StageManagerApp:
    def __init__(self) -> None:
        enable_dpi_awareness()

        self.root = tk.Tk()
        self.root.title("台前调度 & 智能分屏")
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        try:
            self.root.attributes("-alpha", 0.96)
        except Exception:
            pass
        self.root.configure(bg=BORDER)

        self.dock = DockOverlayManager(
            self.root,
            on_card_click=self._on_dock_card_click,
            on_card_minimize=self._on_dock_card_minimize,
        )
        self.desktop_drawer = DesktopDrawerPopup(self.root)

        # Lock-free queue: background Win32 hook thread ONLY pushes tuples here,
        # and Tkinter main thread drains them -> deadlocks are impossible!
        self._event_queue: queue.Queue[tuple[str, int]] = queue.Queue()

        self.controller = StageManagerController(
            on_status_change=self._apply_status,
            on_dock_update=self.dock.render,
            on_dock_hide=self.dock.hide_all,
        )
        self.watcher = ForegroundAndHotkeyWatcher(
            on_foreground=lambda hwnd: self._event_queue.put(("fg", hwnd)),
            on_minimize=lambda hwnd: self._event_queue.put(("min", hwnd)),
            on_movesize_start=lambda hwnd: self._event_queue.put(("drag_start", hwnd)),
            on_movesize_end=lambda hwnd: self._event_queue.put(("drag_end", hwnd)),
            on_hotkey=lambda: self._event_queue.put(("hotkey", 0)),
        )

        self._expanded = False
        self._collapsed_bubble = False
        self._fullscreen_hidden = False
        self._maximized_hidden = False
        self._drag_x = 0
        self._drag_y = 0

        # Window drag-to-dock state
        self._drag_hwnd: Optional[int] = None
        self._drag_init_rect: Optional[Rect] = None
        self._drag_is_resize: bool = False
        self._drag_hover_slot: Optional[int] = None
        self._fallback_prev_fg: Optional[int] = None
        self._fallback_prev_rect: Optional[Rect] = None

        self._two_buttons: dict[str, tk.Button] = {}
        self._three_buttons: dict[str, tk.Button] = {}
        self._slot_buttons: dict[int, tk.Button] = {}
        self._style_buttons: dict[str, tk.Button] = {}
        self._bar_bg: str = BG_BAR
        self._bar_style: str = self._load_bar_style()

        self._build_ui()
        self.root.update_idletasks()
        self.controller.set_toolbar_hwnd(self.root.winfo_id())
        self._apply_bar_style(self._bar_style, save=False)
        self._position_top_center()

        # Brighten transparent bar automatically on hover so buttons are always easy to read & click
        self.root.bind("<Enter>", self._on_bar_enter)
        self.root.bind("<Leave>", self._on_bar_leave)

        self.watcher.start()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.after(50, self._drain_events)
        self.root.after(300, self._poll_fullscreen)

    def _position_top_center(self) -> None:
        left, top, right, _bottom = get_work_area()
        self.root.update_idletasks()
        w = self.root.winfo_reqwidth()
        # Flush to the very top edge and dead-centered horizontally
        x = left + (right - left - w) // 2
        y = top
        self.root.geometry(f"+{x}+{y}")

    def _build_ui(self) -> None:
        self.outer = tk.Frame(self.root, bg=BG_BAR, padx=1, pady=1)
        self.outer.pack(fill="both", expand=True)

        # --- Compact Top Bar ---
        self.bar_frame = tk.Frame(self.outer, bg=BG_BAR, padx=6, pady=2)
        self.bar_frame.pack(fill="x")

        self.grip = tk.Label(
            self.bar_frame,
            text="⋮⋮",
            fg=TEXT_SECONDARY,
            bg=BG_BAR,
            font=("Segoe UI", 9, "bold"),
            cursor="fleur",
            padx=3,
        )
        self.grip.pack(side="left")
        self._bind_drag(self.grip)

        # Primary Default Button: Stage Manager
        self.btn_smart = tk.Button(
            self.bar_frame,
            text="⚡ 台前调度",
            command=self._on_smart_arrange,
            bg=ACCENT,
            fg="#FFFFFF",
            activebackground=ACCENT_HOVER,
            activeforeground="#FFFFFF",
            relief="flat",
            bd=0,
            font=("Microsoft YaHei UI", 8, "bold"),
            padx=9,
            pady=2,
            cursor="hand2",
        )
        self.btn_smart.pack(side="left", padx=(3, 6))
        self._bind_hover(self.btn_smart, ACCENT, ACCENT_HOVER)

        self.status_dot = tk.Label(
            self.bar_frame,
            text="●",
            fg=TEXT_SECONDARY,
            bg=BG_BAR,
            font=("Segoe UI", 7),
        )
        self.status_dot.pack(side="left", padx=(0, 3))

        self.status_label = tk.Label(
            self.bar_frame,
            text="就绪 · Ctrl+Alt+Space",
            fg=TEXT_PRIMARY,
            bg=BG_BAR,
            font=("Microsoft YaHei UI", 8),
            cursor="fleur",
        )
        self.status_label.pack(side="left", padx=(0, 8))
        self._bind_drag(self.status_label)

        self.btn_desktop = tk.Button(
            self.bar_frame,
            text="⊞ 桌面",
            command=self._toggle_desktop_drawer,
            bg=BG_CARD,
            fg=TEXT_PRIMARY,
            activebackground=BG_CARD_HOVER,
            activeforeground="#FFFFFF",
            relief="flat",
            bd=0,
            font=("Microsoft YaHei UI", 8),
            padx=7,
            pady=2,
            cursor="hand2",
        )
        self.btn_desktop.pack(side="left", padx=(0, 4))
        self._bind_hover(self.btn_desktop, BG_CARD, BG_CARD_HOVER)

        self.btn_expand = tk.Button(
            self.bar_frame,
            text="分屏/设置 ▾",
            command=self._toggle_expand,
            bg=BG_CARD,
            fg=TEXT_PRIMARY,
            activebackground=BG_CARD_HOVER,
            activeforeground="#FFFFFF",
            relief="flat",
            bd=0,
            font=("Microsoft YaHei UI", 8),
            padx=7,
            pady=2,
            cursor="hand2",
        )
        self.btn_expand.pack(side="left", padx=(0, 3))
        self._bind_hover(self.btn_expand, BG_CARD, BG_CARD_HOVER)

        self.btn_mini = tk.Button(
            self.bar_frame,
            text="—",
            command=self._collapse_to_bubble,
            bg=BG_BAR,
            fg=TEXT_SECONDARY,
            activebackground=BG_CARD_HOVER,
            activeforeground="#FFFFFF",
            relief="flat",
            bd=0,
            font=("Segoe UI", 8, "bold"),
            padx=5,
            pady=1,
            cursor="hand2",
        )
        self.btn_mini.pack(side="left", padx=(1, 1))
        self._bind_bar_hover(self.btn_mini, BG_CARD_HOVER)

        self.btn_close = tk.Button(
            self.bar_frame,
            text="×",
            command=self._on_close,
            bg=BG_BAR,
            fg=TEXT_SECONDARY,
            activebackground=DANGER_HOVER,
            activeforeground="#FFFFFF",
            relief="flat",
            bd=0,
            font=("Segoe UI", 10, "bold"),
            padx=5,
            pady=0,
            cursor="hand2",
        )
        self.btn_close.pack(side="left")
        self._bind_bar_hover(self.btn_close, DANGER_HOVER)

        # --- Tiny Collapsed Bubble ---
        self.bubble_frame = tk.Frame(self.outer, bg=BG_BAR, padx=3, pady=1)
        self.btn_bubble = tk.Button(
            self.bubble_frame,
            text="⚡ 调度",
            command=self._expand_from_bubble,
            bg=ACCENT,
            fg="#FFFFFF",
            activebackground=ACCENT_HOVER,
            activeforeground="#FFFFFF",
            relief="flat",
            bd=0,
            font=("Microsoft YaHei UI", 8, "bold"),
            padx=7,
            pady=1,
            cursor="hand2",
        )
        self.btn_bubble.pack(side="left")
        self._bind_drag(self.bubble_frame)

        # --- Expandable Drawer ---
        self.drawer = tk.Frame(self.outer, bg=BG_PANEL, padx=12, pady=10)
        self._build_drawer()

    def _build_drawer(self) -> None:
        rule_lbl = tk.Label(
            self.drawer,
            text="默认一键台前调度（左侧等比例 16:9 实时预览，自动忽略比小窗还小的提醒窗口）",
            fg=TEXT_SECONDARY,
            bg=BG_PANEL,
            font=("Microsoft YaHei UI", 8),
            anchor="w",
        )
        rule_lbl.pack(fill="x", pady=(0, 8))

        # Section 1: Stage Manager Left Slot Count
        self._section_label("台前调度设置")
        row_stage = tk.Frame(self.drawer, bg=BG_PANEL)
        row_stage.pack(fill="x", pady=(4, 10))

        tk.Label(
            row_stage,
            text="左侧 16:9 槽位数：",
            fg=TEXT_SECONDARY,
            bg=BG_PANEL,
            font=("Microsoft YaHei UI", 9),
        ).pack(side="left")

        for count_val, label in [(3, "3个"), (4, "4个"), (5, "5个 (默认)"), (6, "6个")]:
            btn = tk.Button(
                row_stage,
                text=label,
                command=lambda c=count_val: self._select_slot_count(c),
                bg=BG_CARD,
                fg=TEXT_PRIMARY,
                activebackground=ACCENT_HOVER,
                activeforeground="#FFFFFF",
                relief="flat",
                bd=0,
                font=("Microsoft YaHei UI", 8),
                padx=9,
                pady=3,
                cursor="hand2",
            )
            btn.pack(side="left", padx=(0, 5))
            self._slot_buttons[count_val] = btn

        # Section 2: On-demand 2-window presets
        self._section_label("按需切换 · 双窗分屏")
        row2 = tk.Frame(self.drawer, bg=BG_PANEL)
        row2.pack(fill="x", pady=(4, 10))
        for preset in TWO_WINDOW_PRESETS:
            btn = tk.Button(
                row2,
                text=preset.name,
                command=lambda k=preset.key: self._select_two_preset(k),
                bg=BG_CARD,
                fg=TEXT_PRIMARY,
                activebackground=ACCENT_HOVER,
                activeforeground="#FFFFFF",
                relief="flat",
                bd=0,
                font=("Microsoft YaHei UI", 9),
                padx=10,
                pady=5,
                cursor="hand2",
            )
            btn.pack(side="left", padx=(0, 6), expand=True, fill="x")
            self._two_buttons[preset.key] = btn

        # Section 3: On-demand 3-window presets
        self._section_label("按需切换 · 三窗分屏")
        row3 = tk.Frame(self.drawer, bg=BG_PANEL)
        row3.pack(fill="x", pady=(4, 10))
        for preset in THREE_WINDOW_PRESETS:
            btn = tk.Button(
                row3,
                text=preset.name,
                command=lambda k=preset.key: self._select_three_preset(k),
                bg=BG_CARD,
                fg=TEXT_PRIMARY,
                activebackground=ACCENT_HOVER,
                activeforeground="#FFFFFF",
                relief="flat",
                bd=0,
                font=("Microsoft YaHei UI", 9),
                padx=10,
                pady=5,
                cursor="hand2",
            )
            btn.pack(side="left", padx=(0, 6), expand=True, fill="x")
            self._three_buttons[preset.key] = btn

        # Section 4: Bar Appearance (TranslucentTB-style: 默认 / 半透明 / 透明 / 磨砂 / 亚克力)
        self._section_label("控制栏外观")
        row_style = tk.Frame(self.drawer, bg=BG_PANEL)
        row_style.pack(fill="x", pady=(4, 10))
        for style_key, style_label in BAR_STYLES:
            btn = tk.Button(
                row_style,
                text=style_label,
                command=lambda s=style_key: self._select_bar_style(s),
                bg=BG_CARD,
                fg=TEXT_PRIMARY,
                activebackground=ACCENT_HOVER,
                activeforeground="#FFFFFF",
                relief="flat",
                bd=0,
                font=("Microsoft YaHei UI", 8),
                padx=9,
                pady=4,
                cursor="hand2",
            )
            btn.pack(side="left", padx=(0, 5), expand=True, fill="x")
            self._style_buttons[style_key] = btn

        # Section 5: Utilities (Desktop Icons Right + Restore)
        row_util = tk.Frame(self.drawer, bg=BG_PANEL)
        row_util.pack(fill="x", pady=(2, 0))

        self.btn_icons_right = tk.Button(
            row_util,
            text="➡ 桌面图标靠右整理",
            command=self._on_align_icons_right,
            bg=BG_CARD,
            fg=TEXT_PRIMARY,
            activebackground=BG_CARD_HOVER,
            activeforeground="#FFFFFF",
            relief="flat",
            bd=0,
            font=("Microsoft YaHei UI", 8),
            padx=10,
            pady=4,
            cursor="hand2",
        )
        self.btn_icons_right.pack(side="left", padx=(0, 8))
        self._bind_hover(self.btn_icons_right, BG_CARD, BG_CARD_HOVER)

        self.btn_restore = tk.Button(
            row_util,
            text="↩ 退出调度并恢复原位",
            command=self._on_restore,
            bg=BG_CARD,
            fg=TEXT_PRIMARY,
            activebackground=BG_CARD_HOVER,
            activeforeground="#FFFFFF",
            relief="flat",
            bd=0,
            font=("Microsoft YaHei UI", 8),
            padx=10,
            pady=4,
            cursor="hand2",
        )
        self.btn_restore.pack(side="right")
        self._bind_hover(self.btn_restore, BG_CARD, BG_CARD_HOVER)

        self._refresh_preset_styles()

    def _section_label(self, text: str) -> None:
        tk.Label(
            self.drawer,
            text=text,
            fg=TEXT_PRIMARY,
            bg=BG_PANEL,
            font=("Microsoft YaHei UI", 9, "bold"),
            anchor="w",
        ).pack(fill="x")

    def _refresh_preset_styles(self) -> None:
        for count_val, btn in self._slot_buttons.items():
            active = count_val == self.controller.slot_count
            btn.configure(bg=ACCENT if active else BG_CARD, fg="#FFFFFF" if active else TEXT_PRIMARY)
        for key, btn in self._two_buttons.items():
            active = self.controller.mode == "two" and key == self.controller.two_preset
            btn.configure(bg=ACCENT if active else BG_CARD, fg="#FFFFFF" if active else TEXT_PRIMARY)
        for key, btn in self._three_buttons.items():
            active = self.controller.mode == "three" and key == self.controller.three_preset
            btn.configure(bg=ACCENT if active else BG_CARD, fg="#FFFFFF" if active else TEXT_PRIMARY)
        for key, btn in self._style_buttons.items():
            active = key == self._bar_style
            btn.configure(bg=ACCENT if active else BG_CARD, fg="#FFFFFF" if active else TEXT_PRIMARY)

    def _bind_hover(self, widget: tk.Widget, normal_bg: str, hover_bg: str) -> None:
        widget.bind("<Enter>", lambda _e: widget.configure(bg=hover_bg))
        widget.bind("<Leave>", lambda _e: widget.configure(bg=normal_bg))

    def _bind_bar_hover(self, widget: tk.Widget, hover_bg: str) -> None:
        widget.bind("<Enter>", lambda _e: widget.configure(bg=hover_bg))
        widget.bind("<Leave>", lambda _e: widget.configure(bg=self._bar_bg))

    def _load_bar_style(self) -> str:
        valid = {k for k, _ in BAR_STYLES}
        try:
            if os.path.exists(BAR_PREFS_FILE):
                with open(BAR_PREFS_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                s = data.get("bar_style", "default")
                if s in valid:
                    return s
        except Exception:
            pass
        return "default"

    def _save_bar_style(self, style: str) -> None:
        try:
            with open(BAR_PREFS_FILE, "w", encoding="utf-8") as f:
                json.dump({"bar_style": style}, f)
        except Exception:
            pass

    def _select_bar_style(self, style: str) -> None:
        self._apply_bar_style(style, save=True)
        self._refresh_preset_styles()

    def _apply_bar_style(self, style: str, *, save: bool = True) -> None:
        self._bar_style = style
        if save:
            self._save_bar_style(style)

        use_dwm = style in ("blur", "acrylic")
        bar_bg = CHROMA_KEY if use_dwm else BG_BAR
        self._bar_bg = bar_bg

        # Update bar surface colors
        for widget in (
            self.outer,
            self.bar_frame,
            self.grip,
            self.status_dot,
            self.status_label,
            self.btn_mini,
            self.btn_close,
            self.bubble_frame,
        ):
            widget.configure(bg=bar_bg)

        try:
            if use_dwm:
                self.root.configure(bg=CHROMA_KEY)
                self.root.attributes("-transparentcolor", CHROMA_KEY)
                self.root.attributes("-alpha", 0.98)
            else:
                self.root.configure(bg=BORDER)
                self.root.attributes("-transparentcolor", "")
                if style == "transparent":
                    self.root.attributes("-alpha", 0.48)
                elif style == "translucent":
                    self.root.attributes("-alpha", 0.76)
                else:
                    self.root.attributes("-alpha", 0.96)
        except Exception:
            pass

        hwnd = self.root.winfo_id()
        apply_window_blur_mode(hwnd, style if use_dwm else "default")

    def _on_bar_enter(self, _event=None) -> None:
        if self._bar_style == "transparent":
            try:
                self.root.attributes("-alpha", 0.90)
            except Exception:
                pass

    def _on_bar_leave(self, _event=None) -> None:
        if self._bar_style == "transparent" and not self._expanded:
            try:
                self.root.attributes("-alpha", 0.48)
            except Exception:
                pass

    def _bind_drag(self, widget: tk.Widget) -> None:
        widget.bind("<ButtonPress-1>", self._start_drag)
        widget.bind("<B1-Motion>", self._do_drag)

    def _start_drag(self, event: tk.Event) -> None:
        self._drag_x = event.x_root - self.root.winfo_x()
        self._drag_y = event.y_root - self.root.winfo_y()

    def _do_drag(self, event: tk.Event) -> None:
        x = event.x_root - self._drag_x
        y = event.y_root - self._drag_y
        self.root.geometry(f"+{x}+{y}")

    def _toggle_desktop_drawer(self) -> None:
        self.desktop_drawer.toggle(anchor_bottom=False)

    def _toggle_expand(self) -> None:
        self._expanded = not self._expanded
        if self._expanded:
            self.drawer.pack(fill="x")
            self.btn_expand.configure(text="分屏/设置 ▴")
        else:
            self.drawer.pack_forget()
            self.btn_expand.configure(text="分屏/设置 ▾")

    def _collapse_to_bubble(self) -> None:
        self._collapsed_bubble = True
        if self._expanded:
            self.drawer.pack_forget()
            self._expanded = False
            self.btn_expand.configure(text="分屏/设置 ▾")
        self.bar_frame.pack_forget()
        self.bubble_frame.pack()

    def _expand_from_bubble(self) -> None:
        was_max_hidden = self._maximized_hidden
        self._collapsed_bubble = False
        self._maximized_hidden = False
        self.bubble_frame.pack_forget()
        self.bar_frame.pack(fill="x")
        if was_max_hidden:
            self._on_smart_arrange()

    # --- Actions ---

    def _on_smart_arrange(self) -> None:
        self.controller.smart_arrange()
        self._refresh_preset_styles()

    def _schedule_smart_arrange(self) -> None:
        self.root.after(0, self._on_smart_arrange)

    def _select_slot_count(self, count: int) -> None:
        self.controller.slot_count = count
        self._refresh_preset_styles()
        if self.controller.stage_active:
            self.controller.apply_stage_manager()

    def _select_two_preset(self, key: str) -> None:
        self.controller.apply_two_layout(key)
        self._refresh_preset_styles()

    def _select_three_preset(self, key: str) -> None:
        self.controller.apply_three_layout(key)
        self._refresh_preset_styles()

    def _on_align_icons_right(self) -> None:
        self.controller.align_icons_right()

    def _on_restore(self) -> None:
        self.controller.restore_windows()
        self._refresh_preset_styles()

    def _on_dock_card_click(self, slot_idx: int, hwnd: int) -> None:
        self.controller.swap_from_dock(slot_idx, hwnd)

    def _on_dock_card_minimize(self, slot_idx: int, hwnd: int) -> None:
        self.controller.minimize_from_dock(slot_idx, hwnd)

    # --- Thread-safe UI callbacks ---

    def _schedule_dock_update(self, side_hwnds: list[int], slot_rects: list[Rect]) -> None:
        self.root.after(0, lambda: self.dock.render(side_hwnds, slot_rects))

    def _schedule_dock_hide(self) -> None:
        self.root.after(0, self.dock.hide_all)

    def _schedule_status_update(self, result: ArrangeResult) -> None:
        self.root.after(0, lambda: self._apply_status(result))

    def _apply_status(self, result: ArrangeResult) -> None:
        self.status_label.configure(text=result.message)
        if result.stage_active:
            self.status_dot.configure(fg=GREEN)
        elif result.mode in ("two", "three"):
            self.status_dot.configure(fg=ACCENT)
        elif result.mode == "none":
            self.status_dot.configure(fg=AMBER)
        else:
            self.status_dot.configure(fg=TEXT_SECONDARY)

    def _begin_window_drag(self, hwnd: int, init_rect: Optional[Rect] = None) -> None:
        if not hwnd or get_window_pid(hwnd) == os.getpid():
            return
        self._drag_hwnd = hwnd
        self._drag_init_rect = init_rect if init_rect is not None else get_window_rect(hwnd)
        self._drag_is_resize = False
        self._drag_hover_slot = None
        if self._maximized_hidden and not is_window_maximized(hwnd):
            self._maximized_hidden = False
            if not self._collapsed_bubble:
                self.bubble_frame.pack_forget()
                self.bar_frame.pack(fill="x")
            self.dock.set_fullscreen_hidden(False)

    def _finish_window_drag(self, _hwnd: int = 0) -> None:
        self.dock.hide_drop_highlight()
        drag_hwnd = self._drag_hwnd
        was_resize = self._drag_is_resize
        hover_slot = self._drag_hover_slot
        init_rect = self._drag_init_rect

        self._drag_hwnd = None
        self._drag_init_rect = None
        self._drag_is_resize = False
        self._drag_hover_slot = None
        self._fallback_prev_fg = None
        self._fallback_prev_rect = None

        if not drag_hwnd or was_resize or hover_slot is None or init_rect is None:
            return
        if not self.controller.can_dock_window(drag_hwnd, init_rect):
            return

        # Final verification: mouse pointer must still be inside the left dock column on drop!
        mx, my = get_cursor_pos()
        target = self.controller.hit_test_dock_drop(mx, my, dragging_hwnd=drag_hwnd)
        if target is not None:
            self.controller.dock_window_at(drag_hwnd, target.slot_index)

    def _update_drag_feedback(self) -> None:
        """Track active window drags at 20fps and render the glowing blue drop highlight."""
        if not self.controller.stage_active or self._fullscreen_hidden:
            if self._drag_hwnd is not None:
                self._finish_window_drag(self._drag_hwnd)
            return

        # Fallback drag detection for custom-chrome frameless apps that don't emit MOVESIZESTART
        if self._drag_hwnd is None:
            if is_left_mouse_down():
                fg = get_foreground_window()
                if fg and get_window_pid(fg) != os.getpid() and not is_window_maximized(fg):
                    rect = get_window_rect(fg)
                    if self._fallback_prev_fg == fg and self._fallback_prev_rect is not None:
                        px, py, pw, ph = self._fallback_prev_rect
                        cx, cy, cw, ch = rect
                        if (abs(cx - px) > 3 or abs(cy - py) > 3) and abs(cw - pw) <= 2 and abs(ch - ph) <= 2:
                            self._begin_window_drag(fg, init_rect=self._fallback_prev_rect)
                    self._fallback_prev_fg = fg
                    self._fallback_prev_rect = rect
                else:
                    self._fallback_prev_fg = None
                    self._fallback_prev_rect = None
            else:
                self._fallback_prev_fg = None
                self._fallback_prev_rect = None
            if self._drag_hwnd is None:
                return

        # Safety: if left mouse button was released without a MOVESIZEEND event, complete drop now!
        if not is_left_mouse_down():
            self._finish_window_drag(self._drag_hwnd)
            return

        assert self._drag_init_rect is not None
        cur = get_window_rect(self._drag_hwnd)
        # Distinguish resizing a window edge from dragging its title bar
        if abs(cur[2] - self._drag_init_rect[2]) > 4 or abs(cur[3] - self._drag_init_rect[3]) > 4:
            self._drag_is_resize = True
            self._drag_hover_slot = None
            self.dock.hide_drop_highlight()
            return

        if not self._drag_is_resize and self.controller.can_dock_window(self._drag_hwnd, self._drag_init_rect):
            mx, my = get_cursor_pos()
            target = self.controller.hit_test_dock_drop(mx, my, dragging_hwnd=self._drag_hwnd)
            if target is not None:
                self._drag_hover_slot = target.slot_index
                self.dock.show_drop_highlight(target.highlight_rect, target.title, target.subtitle)
            else:
                self._drag_hover_slot = None
                self.dock.hide_drop_highlight()
        else:
            self._drag_hover_slot = None
            self.dock.hide_drop_highlight()

    def _drain_events(self) -> None:
        """Drain WinEventHook & Hotkey events safely on the Tkinter main thread (zero deadlocks)."""
        try:
            for _ in range(32):
                kind, hwnd = self._event_queue.get_nowait()
                if kind == "fg":
                    self.controller.on_foreground_changed(hwnd)
                elif kind == "min":
                    self.controller.on_window_minimized(hwnd)
                elif kind == "drag_start":
                    self._begin_window_drag(hwnd)
                elif kind == "drag_end":
                    self._finish_window_drag(hwnd)
                elif kind == "hotkey":
                    self._on_smart_arrange()
        except queue.Empty:
            pass
        except Exception:
            pass

        try:
            self._update_drag_feedback()
        except Exception:
            pass

        self.root.after(50, self._drain_events)

    def _poll_fullscreen(self) -> None:
        """
        Periodically:
        1. Prune closed/minimized windows from left dock slots.
        2. Auto-hide BOTH toolbar and left dock cards when any app is Fullscreen (video/game).
        3. Auto-hide left dock cards (and shrink toolbar to tiny bubble) when any app is Maximized
           (e.g. maximized PDF reader / browser) so nothing blocks its sidebar or toolbar!
        """
        try:
            self.controller.prune_dead_slots()
            fg = get_foreground_window()
            is_fs = is_window_fullscreen(fg)
            is_max = (not is_fs) and is_window_maximized(fg)

            if is_fs:
                if not self._fullscreen_hidden:
                    self._fullscreen_hidden = True
                    self._maximized_hidden = False
                    self.dock.set_fullscreen_hidden(True)
                    self.root.withdraw()
            elif is_max:
                if self._fullscreen_hidden:
                    self._fullscreen_hidden = False
                    self.root.deiconify()
                if not self._maximized_hidden:
                    self._maximized_hidden = True
                    self.dock.set_fullscreen_hidden(True)
                    if not self._collapsed_bubble:
                        if self._expanded:
                            self.drawer.pack_forget()
                            self._expanded = False
                            self.btn_expand.configure(text="分屏/设置 ▾")
                        self.bar_frame.pack_forget()
                        self.bubble_frame.pack()
            else:
                if self._fullscreen_hidden:
                    self._fullscreen_hidden = False
                    self.root.deiconify()
                if self._maximized_hidden:
                    self._maximized_hidden = False
                    if not self._collapsed_bubble:
                        self.bubble_frame.pack_forget()
                        self.bar_frame.pack(fill="x")
                self.dock.set_fullscreen_hidden(False)
        except Exception:
            pass
        self.root.after(300, self._poll_fullscreen)

    def _on_close(self) -> None:
        self.watcher.stop()
        self.controller.shutdown()
        self.dock.destroy_all()
        self.root.destroy()

    def run(self) -> None:
        self.root.mainloop()


def _spawn_crash_watchdog() -> None:
    """Spawn zero-CPU watchdog.py that immediately restores parked windows if app.py is ever killed."""
    try:
        watchdog_script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "watchdog.py")
        exe = sys.executable
        if exe.lower().endswith("python.exe"):
            pw = exe[:-10] + "pythonw.exe"
            if os.path.exists(pw):
                exe = pw
        create_no_window = 0x08000000
        subprocess.Popen(
            [exe, watchdog_script, str(os.getpid())],
            creationflags=create_no_window,
            close_fds=True,
        )
    except Exception:
        pass


def main() -> None:
    # Single-instance guard so double-clicking the shortcut never spawns duplicate conflicting overlays
    kernel32 = ctypes.windll.kernel32
    _mutex = kernel32.CreateMutexW(None, False, "Local\\AntigravityStageManagerWinMutex")
    ERROR_ALREADY_EXISTS = 183
    if kernel32.GetLastError() == ERROR_ALREADY_EXISTS:
        sys.exit(0)

    # Recover any leftover parked windows from a prior hard crash / power loss
    recover_parked_windows()
    _spawn_crash_watchdog()

    app = StageManagerApp()
    app.run()


if __name__ == "__main__":
    main()
