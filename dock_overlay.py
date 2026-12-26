"""Left-side 16:9 DWM Live Thumbnail Dock Cards (true proportional scaling!)."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import tkinter as tk
from typing import Callable, Optional

from layouts import CARD_HEADER_H, Rect
from win32_api import (
    get_window_title,
    make_window_clickthrough,
    register_dwm_thumbnail,
    unregister_dwm_thumbnail,
    update_dwm_thumbnail,
)

user32 = ctypes.windll.user32
user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
user32.GetAncestor.restype = wintypes.HWND
GA_ROOT = 2

CARD_BG = "#14171F"
CARD_HEADER_BG = "#1B202B"
CARD_BORDER = "#2F3646"
CARD_BORDER_HOVER = "#3B82F6"
TEXT_TITLE = "#E5E7EB"
BTN_MIN_FG = "#9CA3AF"
BTN_MIN_HOVER = "#EF4444"


class ThumbnailCard:
    """A single 16:9 live-scaled DWM preview card on the left dock."""

    def __init__(
        self,
        root: tk.Tk,
        slot_index: int,
        on_click: Callable[[int, int], None],
        on_minimize: Callable[[int, int], None],
        on_scroll: Callable[[int], None],
    ) -> None:
        self.root = root
        self.slot_index = slot_index
        self._on_click = on_click
        self._on_minimize = on_minimize
        self._on_scroll = on_scroll

        self.target_hwnd: Optional[int] = None
        self._thumb_id: Optional[int] = None
        self._rect: Rect = (0, 0, 320, 200)
        self._visible = False

        self.win = tk.Toplevel(root)
        self.win.withdraw()
        self.win.overrideredirect(True)
        self.win.configure(bg=CARD_BORDER)

        # 1px border frame
        self.inner = tk.Frame(self.win, bg=CARD_BG)
        self.inner.pack(fill="both", expand=True, padx=1, pady=1)

        # Thin header bar (24px)
        self.header = tk.Frame(self.inner, bg=CARD_HEADER_BG, height=CARD_HEADER_H)
        self.header.pack(fill="x", side="top")
        self.header.pack_propagate(False)

        self.title_lbl = tk.Label(
            self.header,
            text="",
            fg=TEXT_TITLE,
            bg=CARD_HEADER_BG,
            font=("Microsoft YaHei UI", 8),
            anchor="w",
            padx=8,
            cursor="hand2",
        )
        self.title_lbl.pack(side="left", fill="both", expand=True)

        self.btn_min = tk.Button(
            self.header,
            text="—",
            command=self._handle_minimize,
            bg=CARD_HEADER_BG,
            fg=BTN_MIN_FG,
            activebackground=BTN_MIN_HOVER,
            activeforeground="#FFFFFF",
            relief="flat",
            bd=0,
            font=("Segoe UI", 8, "bold"),
            padx=8,
            pady=0,
            cursor="hand2",
        )
        self.btn_min.pack(side="right", fill="y")
        self.btn_min.bind("<Enter>", lambda _e: self.btn_min.configure(bg=BTN_MIN_HOVER, fg="#FFFFFF"))
        self.btn_min.bind("<Leave>", lambda _e: self.btn_min.configure(bg=CARD_HEADER_BG, fg=BTN_MIN_FG))

        # Live DWM preview area
        self.preview_area = tk.Frame(self.inner, bg=CARD_BG, cursor="hand2")
        self.preview_area.pack(fill="both", expand=True)

        # Bind click-to-swap, hover highlight, and scroll
        for widget in (self.inner, self.header, self.title_lbl, self.preview_area):
            widget.bind("<Button-1>", self._handle_click)
            widget.bind("<Enter>", self._on_enter)
            widget.bind("<Leave>", self._on_leave)
            widget.bind("<MouseWheel>", self._handle_scroll)

    def _get_top_hwnd(self) -> int:
        wid = self.win.winfo_id()
        top = user32.GetAncestor(wid, GA_ROOT)
        return int(top or wid)

    def _on_enter(self, _event=None) -> None:
        self.win.configure(bg=CARD_BORDER_HOVER)

    def _on_leave(self, _event=None) -> None:
        self.win.configure(bg=CARD_BORDER)

    def _handle_click(self, _event=None) -> None:
        if self.target_hwnd:
            self._on_click(self.slot_index, self.target_hwnd)

    def _handle_minimize(self) -> None:
        if self.target_hwnd:
            self._on_minimize(self.slot_index, self.target_hwnd)

    def _handle_scroll(self, event) -> None:
        delta = -1 if event.delta < 0 else 1
        self._on_scroll(delta)

    def show_window(self, target_hwnd: int, rect: Rect) -> None:
        """Bind this card to `target_hwnd` at `rect` and display its live DWM thumbnail."""
        x, y, w, h = rect
        self._rect = rect
        need_rebind = (self.target_hwnd != target_hwnd) or (self._thumb_id is None)

        if need_rebind and self._thumb_id:
            unregister_dwm_thumbnail(self._thumb_id)
            self._thumb_id = None

        self.target_hwnd = target_hwnd
        title = get_window_title(target_hwnd) or "窗口"
        if len(title) > 34:
            title = title[:33] + "…"
        self.title_lbl.configure(text=title)

        self.win.geometry(f"{w}x{h}+{x}+{y}")
        if not self._visible:
            self.win.deiconify()
            self._visible = True
            self.win.lift()
        self.win.update_idletasks()

        dest_hwnd = self._get_top_hwnd()
        if self._thumb_id is None:
            self._thumb_id = register_dwm_thumbnail(dest_hwnd, target_hwnd)

        if self._thumb_id:
            # Destination rect in client coordinates of this card window
            dest_rect = (2, CARD_HEADER_H + 1, max(4, w - 2), max(CARD_HEADER_H + 4, h - 2))
            update_dwm_thumbnail(self._thumb_id, dest_rect, opacity=255, client_only=False)

    def hide(self) -> None:
        if self._thumb_id:
            unregister_dwm_thumbnail(self._thumb_id)
            self._thumb_id = None
        self.target_hwnd = None
        if self._visible:
            self.win.withdraw()
            self._visible = False

    def destroy(self) -> None:
        self.hide()
        try:
            self.win.destroy()
        except Exception:
            pass


class DropHighlightOverlay:
    """Translucent glowing blue click-through highlight popup shown when dragging a window into the left dock."""

    def __init__(self, root: tk.Tk) -> None:
        self.win = tk.Toplevel(root)
        self.win.withdraw()
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        try:
            self.win.attributes("-alpha", 0.84)
        except Exception:
            pass
        self.win.configure(bg="#38BDF8")  # Bright glowing blue border

        self.inner = tk.Frame(self.win, bg="#1E3A8A")
        self.inner.pack(fill="both", expand=True, padx=4, pady=4)

        self.box = tk.Frame(self.inner, bg="#1E3A8A")
        self.box.place(relx=0.5, rely=0.5, anchor="center")

        self.lbl_main = tk.Label(
            self.box,
            text="⬇ 松开鼠标放入此位置",
            fg="#FFFFFF",
            bg="#1E3A8A",
            font=("Microsoft YaHei UI", 12, "bold"),
        )
        self.lbl_main.pack()

        self.lbl_sub = tk.Label(
            self.box,
            text="",
            fg="#BAE6FD",
            bg="#1E3A8A",
            font=("Microsoft YaHei UI", 9),
            pady=4,
        )
        self.lbl_sub.pack()

        self._visible = False
        self._clickthrough_applied = False
        self._last_state: Optional[tuple[Rect, str, str]] = None

    def show(self, rect: Rect, title: str, subtitle: str) -> None:
        state = (rect, title, subtitle)
        if self._visible and self._last_state == state:
            return
        self._last_state = state

        x, y, w, h = rect
        self.lbl_main.configure(text=title)
        self.lbl_sub.configure(text=subtitle)
        self.win.geometry(f"{w}x{h}+{x}+{y}")

        if not self._visible:
            self.win.deiconify()
            self._visible = True
        self.win.attributes("-topmost", True)
        self.win.lift()
        self.win.update_idletasks()

        if not self._clickthrough_applied:
            wid = self.win.winfo_id()
            top = user32.GetAncestor(wid, GA_ROOT)
            make_window_clickthrough(int(top or wid))
            self._clickthrough_applied = True

    def hide(self) -> None:
        self._last_state = None
        if self._visible:
            self.win.withdraw()
            self._visible = False

    def destroy(self) -> None:
        self.hide()
        try:
            self.win.destroy()
        except Exception:
            pass


class DockOverlayManager:
    """Manages the vertical stack of 16:9 DWM live preview cards on the left edge."""

    def __init__(
        self,
        root: tk.Tk,
        on_card_click: Callable[[int, int], None],
        on_card_minimize: Callable[[int, int], None],
    ) -> None:
        self.root = root
        self._on_card_click = on_card_click
        self._on_card_minimize = on_card_minimize
        self._cards: list[ThumbnailCard] = []
        self._scroll_offset: int = 0
        self._last_hwnds: list[int] = []
        self._last_rects: list[Rect] = []
        self._fullscreen_hidden: bool = False
        self._drop_overlay = DropHighlightOverlay(root)

    def show_drop_highlight(self, rect: Rect, title: str, subtitle: str) -> None:
        self._drop_overlay.show(rect, title, subtitle)

    def hide_drop_highlight(self) -> None:
        self._drop_overlay.hide()

    def _ensure_card_count(self, count: int) -> None:
        while len(self._cards) < count:
            idx = len(self._cards)
            self._cards.append(
                ThumbnailCard(
                    self.root,
                    slot_index=idx,
                    on_click=self._handle_click,
                    on_minimize=self._handle_minimize,
                    on_scroll=self._handle_scroll,
                )
            )
        while len(self._cards) > count:
            card = self._cards.pop()
            card.destroy()

    def _handle_click(self, card_idx: int, hwnd: int) -> None:
        real_idx = card_idx + self._scroll_offset
        self._on_card_click(real_idx, hwnd)

    def _handle_minimize(self, card_idx: int, hwnd: int) -> None:
        real_idx = card_idx + self._scroll_offset
        self._on_card_minimize(real_idx, hwnd)

    def _handle_scroll(self, direction: int) -> None:
        max_slots = len(self._last_rects)
        total = len(self._last_hwnds)
        if total <= max_slots:
            return
        max_offset = total - max_slots
        new_offset = max(0, min(max_offset, self._scroll_offset - direction))
        if new_offset != self._scroll_offset:
            self._scroll_offset = new_offset
            self.render(self._last_hwnds, self._last_rects)

    def render(self, side_hwnds: list[int], slot_rects: list[Rect]) -> None:
        """Render live DWM thumbnails for `side_hwnds` into `slot_rects`."""
        self._last_hwnds = list(side_hwnds)
        self._last_rects = list(slot_rects)

        if self._fullscreen_hidden:
            for card in self._cards:
                card.hide()
            return

        max_slots = len(slot_rects)
        self._ensure_card_count(max_slots)

        if len(side_hwnds) <= max_slots:
            self._scroll_offset = 0
        else:
            self._scroll_offset = min(self._scroll_offset, len(side_hwnds) - max_slots)

        visible_hwnds = side_hwnds[self._scroll_offset : self._scroll_offset + max_slots]

        for i in range(max_slots):
            if i < len(visible_hwnds):
                self._cards[i].show_window(visible_hwnds[i], slot_rects[i])
            else:
                self._cards[i].hide()

    def set_fullscreen_hidden(self, hidden: bool) -> None:
        """Temporarily hide all dock cards while a fullscreen video/app is active."""
        if self._fullscreen_hidden == hidden:
            return
        self._fullscreen_hidden = hidden
        if hidden:
            self._drop_overlay.hide()
            for card in self._cards:
                card.hide()
        elif self._last_hwnds and self._last_rects:
            self.render(self._last_hwnds, self._last_rects)

    def hide_all(self) -> None:
        self._last_hwnds = []
        self._scroll_offset = 0
        self._fullscreen_hidden = False
        self._drop_overlay.hide()
        for card in self._cards:
            card.hide()

    def destroy_all(self) -> None:
        self._drop_overlay.destroy()
        for card in self._cards:
            card.destroy()
        self._cards.clear()
