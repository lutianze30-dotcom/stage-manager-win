"""iOS / macOS-style Desktop App Drawer (Categorized Launchpad + Usage-Frequency Sorting).

Can be opened either:
1. From the Stage Manager floating bar (`⊞ 桌面` button), OR
2. Standalone by pinning `桌面图标.lnk` directly to the Windows Taskbar!
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from dataclasses import dataclass
import json
import os
import struct
import subprocess
import time
import tkinter as tk
from tkinter import filedialog, messagebox
from typing import Optional
import zlib

from win32_api import (
    are_desktop_icons_visible,
    enable_dpi_awareness,
    get_work_area,
    toggle_desktop_icons_visibility,
)

# --- Win32 Native 48x48 HD Icon Extraction (Zero external dependencies!) ---

_ole32 = ctypes.windll.ole32
_shell32 = ctypes.windll.shell32
_comctl32 = ctypes.windll.comctl32
_user32 = ctypes.windll.user32
_gdi32 = ctypes.windll.gdi32


class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]


_IID_IImageList = _GUID(
    0x46EB5926,
    0x582E,
    0x4017,
    (ctypes.c_ubyte * 8)(0x9F, 0xDF, 0xE8, 0x99, 0x8D, 0xAA, 0x09, 0x50),
)


class _SHFILEINFOW(ctypes.Structure):
    _fields_ = [
        ("hIcon", wintypes.HICON),
        ("iIcon", ctypes.c_int),
        ("dwAttributes", wintypes.DWORD),
        ("szDisplayName", wintypes.WCHAR * 260),
        ("szTypeName", wintypes.WCHAR * 80),
    ]


class _ICONINFO(ctypes.Structure):
    _fields_ = [
        ("fIcon", wintypes.BOOL),
        ("xHotspot", wintypes.DWORD),
        ("yHotspot", wintypes.DWORD),
        ("hbmMask", wintypes.HBITMAP),
        ("hbmColor", wintypes.HBITMAP),
    ]


class _BITMAP(ctypes.Structure):
    _fields_ = [
        ("bmType", ctypes.c_long),
        ("bmWidth", ctypes.c_long),
        ("bmHeight", ctypes.c_long),
        ("bmWidthBytes", ctypes.c_long),
        ("bmPlanes", wintypes.WORD),
        ("bmBitsPixel", wintypes.WORD),
        ("bmBits", ctypes.c_void_p),
    ]


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", ctypes.c_long),
        ("biHeight", ctypes.c_long),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", ctypes.c_long),
        ("biYPelsPerMeter", ctypes.c_long),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


_shell32.SHGetFileInfoW.argtypes = [
    wintypes.LPCWSTR,
    wintypes.DWORD,
    ctypes.POINTER(_SHFILEINFOW),
    wintypes.UINT,
    wintypes.UINT,
]
_shell32.SHGetFileInfoW.restype = ctypes.c_size_t
_shell32.SHGetImageList.argtypes = [ctypes.c_int, ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_void_p)]
_shell32.SHGetImageList.restype = ctypes.c_long
_comctl32.ImageList_GetIcon.argtypes = [ctypes.c_void_p, ctypes.c_int, wintypes.UINT]
_comctl32.ImageList_GetIcon.restype = wintypes.HICON
_user32.GetIconInfo.argtypes = [wintypes.HICON, ctypes.POINTER(_ICONINFO)]
_user32.GetIconInfo.restype = wintypes.BOOL
_user32.DestroyIcon.argtypes = [wintypes.HICON]
_gdi32.GetObjectW.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p]
_gdi32.DeleteObject.argtypes = [wintypes.HANDLE]
_gdi32.GetDIBits.argtypes = [
    wintypes.HDC,
    wintypes.HBITMAP,
    wintypes.UINT,
    wintypes.UINT,
    ctypes.c_void_p,
    ctypes.c_void_p,
    wintypes.UINT,
]
_user32.GetDC.argtypes = [wintypes.HWND]
_user32.GetDC.restype = wintypes.HDC
_user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]

_SHGFI_ICON = 0x00000100
_SHGFI_LARGEICON = 0x00000000
_SHGFI_SYSICONINDEX = 0x00004000
_SHIL_EXTRALARGE = 2  # Crisp 48x48 HD icons
_ILD_TRANSPARENT = 0x00000001
_COM_INITIALIZED = False
_EXTRALARGE_IML: Optional[ctypes.c_void_p] = None


def _ensure_com() -> None:
    global _COM_INITIALIZED
    if not _COM_INITIALIZED:
        try:
            _ole32.CoInitialize(None)
        except Exception:
            pass
        _COM_INITIALIZED = True


def _get_extralarge_imagelist() -> Optional[ctypes.c_void_p]:
    global _EXTRALARGE_IML
    if _EXTRALARGE_IML is not None:
        return _EXTRALARGE_IML
    iml = ctypes.c_void_p(0)
    hr = _shell32.SHGetImageList(_SHIL_EXTRALARGE, ctypes.byref(_IID_IImageList), ctypes.byref(iml))
    if hr == 0 and iml.value:
        _EXTRALARGE_IML = iml
        return _EXTRALARGE_IML
    return None


def _rgba_to_png(w: int, h: int, rgba: bytes) -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    stride = w * 4
    raw = b"".join(b"\x00" + rgba[y * stride : (y + 1) * stride] for y in range(h))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw, 6))
        + chunk(b"IEND", b"")
    )


def extract_file_icon_png(path: str) -> Optional[bytes]:
    """Extract the native Windows 48x48 HD icon for any file/shortcut/folder as RGBA PNG bytes."""
    _ensure_com()
    hicon = None
    shfi = _SHFILEINFOW()

    iml = _get_extralarge_imagelist()
    if iml is not None:
        ret = _shell32.SHGetFileInfoW(path, 0, ctypes.byref(shfi), ctypes.sizeof(shfi), _SHGFI_SYSICONINDEX)
        if ret:
            hicon = _comctl32.ImageList_GetIcon(iml, shfi.iIcon, _ILD_TRANSPARENT)

    if not hicon:
        ret = _shell32.SHGetFileInfoW(
            path, 0, ctypes.byref(shfi), ctypes.sizeof(shfi), _SHGFI_ICON | _SHGFI_LARGEICON
        )
        if ret and shfi.hIcon:
            hicon = shfi.hIcon

    if not hicon:
        return None

    ii = _ICONINFO()
    try:
        if not _user32.GetIconInfo(hicon, ctypes.byref(ii)):
            return None
        try:
            if not ii.hbmColor:
                return None
            bm = _BITMAP()
            if not _gdi32.GetObjectW(ii.hbmColor, ctypes.sizeof(bm), ctypes.byref(bm)):
                return None
            w, h = int(bm.bmWidth), int(bm.bmHeight)
            if w <= 0 or h <= 0 or w > 256 or h > 256:
                return None

            bmi = _BITMAPINFOHEADER()
            bmi.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
            bmi.biWidth = w
            bmi.biHeight = -h
            bmi.biPlanes = 1
            bmi.biBitCount = 32

            color_buf = ctypes.create_string_buffer(w * h * 4)
            hdc = _user32.GetDC(0)
            try:
                lines = _gdi32.GetDIBits(hdc, ii.hbmColor, 0, h, color_buf, ctypes.byref(bmi), 0)
                if lines <= 0:
                    return None
                raw_bgra = bytearray(color_buf.raw)

                has_alpha = any(raw_bgra[i] != 0 for i in range(3, len(raw_bgra), 4))
                mask_raw = None
                if not has_alpha and ii.hbmMask:
                    mask_buf = ctypes.create_string_buffer(w * h * 4)
                    if _gdi32.GetDIBits(hdc, ii.hbmMask, 0, h, mask_buf, ctypes.byref(bmi), 0) > 0:
                        mask_raw = mask_buf.raw
            finally:
                _user32.ReleaseDC(0, hdc)

            rgba = bytearray(w * h * 4)
            for i in range(0, len(raw_bgra), 4):
                rgba[i] = raw_bgra[i + 2]
                rgba[i + 1] = raw_bgra[i + 1]
                rgba[i + 2] = raw_bgra[i]
                if has_alpha:
                    rgba[i + 3] = raw_bgra[i + 3]
                elif mask_raw is not None:
                    rgba[i + 3] = 0 if mask_raw[i] > 127 else 255
                else:
                    rgba[i + 3] = 255

            return _rgba_to_png(w, h, bytes(rgba))
        finally:
            if ii.hbmColor:
                _gdi32.DeleteObject(ii.hbmColor)
            if ii.hbmMask:
                _gdi32.DeleteObject(ii.hbmMask)
    finally:
        _user32.DestroyIcon(hicon)


# --- 6 Smart Categories + Persistent Usage & Override Store ---

@dataclass(frozen=True)
class CategoryDef:
    key: str
    icon: str
    name: str
    accent: str  # Signature accent color for section header pill & indicator


CATEGORIES: list[CategoryDef] = [
    CategoryDef("ai_dev", "🤖", "AI 与开发", "#60A5FA"),
    CategoryDef("games", "🎮", "游戏与 VR", "#34D399"),
    CategoryDef("media", "🎬", "影音与娱乐", "#FB7185"),
    CategoryDef("network", "🌐", "网络与下载", "#22D3EE"),
    CategoryDef("social", "📱", "社交与互联", "#FBBF24"),
    CategoryDef("tools", "🛠", "效率与系统", "#A78BFA"),
]

CATEGORY_MAP: dict[str, CategoryDef] = {c.key: c for c in CATEGORIES}

_CATEGORY_KEYWORDS: list[tuple[str, tuple[str, ...]]] = [
    (
        "ai_dev",
        (
            "antigravity",
            "chatgpt",
            "cherry studio",
            "deepseek",
            "gemini",
            "workbuddy",
            "ai工具",
            "trae",
            "intellij",
            "eclipse",
            "navicat",
            "vscode",
            "visual studio",
            "ssms",
            "cursor",
            "claude",
            "pycharm",
            "webstorm",
            "git",
            "docker",
            "postman",
            "ollama",
            "lm studio",
            "comfyui",
            "activitywatch",
            "dpc听写",
        ),
    ),
    (
        "games",
        (
            "steam",
            "epic games",
            "暴雪战网",
            "battle.net",
            "育碧",
            "ubisoft",
            "uu加速",
            "雷神加速",
            "飞智",
            "flydigi",
            "sunshine",
            "virtual desktop",
            "meta horizon",
            "quest助手",
            "quest",
            "vr",
            "绝区零",
            "zzmi",
            "米哈游",
            "哈迪斯",
            "hades",
            "persona",
            "女神异闻录",
            "明末",
            "渊虚之羽",
            "第一狂战士",
            "卡赞",
            "红色沙漠",
            "龙之剑",
            "原神",
            "星穹",
            "黑神话",
            "游戏目录",
            "wegame",
            "xbox",
            "riot",
        ),
    ),
    (
        "media",
        (
            "potplayer",
            "哔哩哔哩",
            "bilibili",
            "bilidown",
            "抖音",
            "douyin",
            "youtube",
            "剪映",
            "photoshop",
            "illustrator",
            "网易云音乐",
            "qq音乐",
            "酷狗",
            "spotify",
            "apple music",
            "看片",
            "xplayer",
            "smartsub",
            "buzz",
            "xnview",
            "wallpaper engine",
            "壁纸引擎",
            "live2d",
            "vlc",
            "mpv",
            "obs",
            "播放器",
            "影音",
        ),
    ),
    (
        "network",
        (
            "clash",
            "肥猫云",
            "v2ray",
            "mihomo",
            "flclash",
            "shadowsocks",
            "vpn",
            "校园网",
            "google chrome",
            "chrome",
            "microsoft edge",
            "firefox",
            "brave",
            "internet download manager",
            "idm",
            "夸克网盘",
            "百度网盘",
            "阿里云盘",
            "迅雷",
            "qbittorrent",
            "motrix",
            "网盘",
            "winscp",
        ),
    ),
    (
        "social",
        (
            "微信",
            "wechat",
            "tim",
            "telegram",
            "discord",
            "飞书",
            "钉钉",
            "boss直聘",
            "localsend",
            "爱思助手",
            "itunes",
            "vivo办公",
            "互传",
            "投屏",
            "scrcpy",
            "手机互联",
        ),
    ),
]

PREFS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_drawer_prefs.json")


class DrawerPrefsStore:
    """Stores usage frequency/recency, sort mode, and user category overrides."""

    def __init__(self, path: str = PREFS_FILE) -> None:
        self.path = path
        self.sort_mode: str = "freq"  # "freq" | "recent" | "name"
        self.overrides: dict[str, str] = {}  # item.name.lower() -> category_key
        self.usage: dict[str, dict[str, float]] = {}  # norm_path -> {"count": int, "last_used": float}
        self.load()

    def load(self) -> None:
        if not os.path.exists(self.path):
            return
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if data.get("sort_mode") in ("freq", "recent", "name"):
                self.sort_mode = data["sort_mode"]
            if isinstance(data.get("overrides"), dict):
                self.overrides = {str(k): str(v) for k, v in data["overrides"].items() if v in CATEGORY_MAP}
            if isinstance(data.get("usage"), dict):
                self.usage = data["usage"]
        except Exception:
            pass

    def save(self) -> None:
        try:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(
                    {
                        "sort_mode": self.sort_mode,
                        "overrides": self.overrides,
                        "usage": self.usage,
                    },
                    f,
                    ensure_ascii=False,
                    indent=2,
                )
            os.replace(tmp, self.path)
        except Exception:
            pass

    def record_launch(self, item_path: str) -> None:
        key = os.path.normcase(item_path)
        entry = self.usage.get(key) or {"count": 0, "last_used": 0.0}
        entry["count"] = int(entry.get("count", 0)) + 1
        entry["last_used"] = time.time()
        self.usage[key] = entry
        self.save()

    def get_usage(self, item_path: str) -> tuple[int, float]:
        entry = self.usage.get(os.path.normcase(item_path))
        if not entry:
            return (0, 0.0)
        return (int(entry.get("count", 0)), float(entry.get("last_used", 0.0)))

    def frequency_score(self, item_path: str, now: Optional[float] = None) -> float:
        """Recency-weighted frequency score: frequent + recently used items float to the top."""
        count, last_used = self.get_usage(item_path)
        if count <= 0:
            return 0.0
        t_now = now if now is not None else time.time()
        age_days = max(0.0, (t_now - last_used) / 86400.0)
        return count / (1.0 + age_days * 0.15)

    def set_override(self, item_name: str, category_key: str) -> None:
        if category_key in CATEGORY_MAP:
            self.overrides[item_name.lower()] = category_key
            self.save()


def classify_item(name: str, is_dir: bool, overrides: Optional[dict[str, str]] = None) -> str:
    low = name.strip().lower()
    if overrides and low in overrides and overrides[low] in CATEGORY_MAP:
        return overrides[low]

    # Exact short matches (avoid matching 'ea' inside 'steam' or 'idea')
    if low == "ea":
        return "games"
    if low == "qq":
        return "social"

    for cat_key, keywords in _CATEGORY_KEYWORDS:
        for kw in keywords:
            if kw in low:
                return cat_key

    return "tools"


# --- Desktop Scanner ---

@dataclass
class DesktopItem:
    name: str
    path: str
    category: str  # one of CATEGORIES keys
    is_dir: bool
    mtime: float


def get_desktop_dirs() -> list[str]:
    dirs = []
    user_desk = os.path.join(os.path.expanduser("~"), "Desktop")
    if os.path.isdir(user_desk):
        dirs.append(user_desk)
    pub_desk = os.path.join(os.environ.get("PUBLIC", r"C:\Users\Public"), "Desktop")
    if os.path.isdir(pub_desk) and os.path.normcase(pub_desk) != os.path.normcase(user_desk):
        dirs.append(pub_desk)
    return dirs


SKIP_NAMES = {"desktop.ini", "桌面图标.lnk", "buzz.lnk", "暴雪战网.lnk", "福昕阅读器.lnk"}


def scan_desktop_items(overrides: Optional[dict[str, str]] = None) -> list[DesktopItem]:
    """Scan User + Public Desktop folders live and assign each item to one of the 6 categories."""
    items: list[DesktopItem] = []
    seen_paths: set[str] = set()

    for d in get_desktop_dirs():
        try:
            entries = list(os.scandir(d))
        except Exception:
            continue
        for entry in entries:
            low = entry.name.lower()
            if low in SKIP_NAMES or entry.name.startswith("~$"):
                continue
            full_path = entry.path
            norm = os.path.normcase(full_path)
            if norm in seen_paths:
                continue
            seen_paths.add(norm)

            try:
                is_dir = entry.is_dir()
                mtime = entry.stat().st_mtime
            except Exception:
                is_dir = False
                mtime = 0.0

            ext = os.path.splitext(entry.name)[1].lower()
            if is_dir:
                display = entry.name
            elif ext in (".lnk", ".url", ".appref-ms"):
                display = os.path.splitext(entry.name)[0]
            else:
                display = entry.name

            cat = classify_item(display, is_dir, overrides=overrides)
            items.append(DesktopItem(name=display, path=full_path, category=cat, is_dir=is_dir, mtime=mtime))

    items.sort(key=lambda it: it.name.lower())
    return items


# --- Theme Colors (Refined Dark Frosted Aesthetic) ---

BG_MAIN = "#14171F"
BG_HEADER = "#1B1F2A"
BG_SECTION = "#1B202C"
BG_SECTION_BORDER = "#2A3142"
BG_TILE = "#1B202C"
BG_TILE_HOVER = "#2A3347"
BG_INPUT = "#11141B"
BG_BTN = "#252B39"
BG_BTN_HOVER = "#323A4D"
ACCENT = "#3B82F6"
ACCENT_HOVER = "#2563EB"
BORDER = "#323A4D"
TEXT_PRIMARY = "#F3F4F6"
TEXT_SECONDARY = "#9CA3AF"
TEXT_MUTED = "#6B7280"


class DesktopDrawerPopup:
    """Floating iOS/macOS-style Categorized Launchpad Drawer."""

    def __init__(
        self,
        root: tk.Tk,
        *,
        standalone: bool = False,
        on_close_callback=None,
    ) -> None:
        self.root = root
        self.standalone = standalone
        self._on_close_callback = on_close_callback

        self.prefs = DrawerPrefsStore()
        self._visible = False
        self._items: list[DesktopItem] = []
        self._icon_cache: dict[tuple[str, float], tk.PhotoImage] = {}
        self._active_category: str = "all"
        self._cat_buttons: dict[str, tk.Button] = {}
        self._sort_buttons: dict[str, tk.Button] = {}
        self._rendered_widgets: list[tk.Widget] = []
        self._section_cards: list[tuple[str, tk.Frame]] = []
        self._drag_state: Optional[dict] = None
        self._drag_ghost: Optional[tk.Toplevel] = None
        self._context_menu_open = False
        self._modal_open = False

        if standalone:
            self.win = root
        else:
            self.win = tk.Toplevel(root)
            self.win.withdraw()

        self.win.title("桌面图标 · 启动台")
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        try:
            self.win.attributes("-alpha", 0.97)
        except Exception:
            pass
        self.win.configure(bg=BORDER)

        self._build_ui()
        self.win.bind("<Escape>", lambda _e: self.hide())
        self.win.bind("<FocusOut>", self._on_focus_out)

    def _build_ui(self) -> None:
        self.outer = tk.Frame(self.win, bg=BG_MAIN)
        self.outer.pack(fill="both", expand=True, padx=1, pady=1)

        # --- Top Header ---
        header = tk.Frame(self.outer, bg=BG_HEADER, padx=22, pady=14)
        header.pack(fill="x")

        # Row 1: Title + Utility buttons
        title_row = tk.Frame(header, bg=BG_HEADER)
        title_row.pack(fill="x")

        tk.Label(
            title_row,
            text="⊞ 桌面启动台",
            fg=TEXT_PRIMARY,
            bg=BG_HEADER,
            font=("Microsoft YaHei UI", 13, "bold"),
        ).pack(side="left")

        self.lbl_count = tk.Label(
            title_row,
            text="",
            fg=TEXT_SECONDARY,
            bg=BG_HEADER,
            font=("Microsoft YaHei UI", 10),
            padx=12,
        )
        self.lbl_count.pack(side="left")

        btn_close = tk.Button(
            title_row,
            text="×",
            command=self.hide,
            bg=BG_HEADER,
            fg=TEXT_SECONDARY,
            activebackground="#EF4444",
            activeforeground="#FFFFFF",
            relief="flat",
            bd=0,
            font=("Segoe UI", 14, "bold"),
            padx=10,
            cursor="hand2",
        )
        btn_close.pack(side="right")

        btn_open_dir = tk.Button(
            title_row,
            text="📂 打开目录",
            command=self._open_desktop_folder,
            bg=BG_BTN,
            fg=TEXT_PRIMARY,
            activebackground=BG_BTN_HOVER,
            activeforeground="#FFFFFF",
            relief="flat",
            bd=0,
            font=("Microsoft YaHei UI", 9),
            padx=12,
            pady=5,
            cursor="hand2",
        )
        btn_open_dir.pack(side="right", padx=(0, 8))

        self.btn_toggle_desktop = tk.Button(
            title_row,
            text="🙈 隐藏原桌面图标",
            command=self._toggle_native_desktop_icons,
            bg=BG_BTN,
            fg=TEXT_PRIMARY,
            activebackground=ACCENT_HOVER,
            activeforeground="#FFFFFF",
            relief="flat",
            bd=0,
            font=("Microsoft YaHei UI", 9),
            padx=12,
            pady=5,
            cursor="hand2",
        )
        self.btn_toggle_desktop.pack(side="right", padx=(0, 8))

        btn_refresh = tk.Button(
            title_row,
            text="↻ 刷新",
            command=self.refresh,
            bg=BG_BTN,
            fg=TEXT_PRIMARY,
            activebackground=BG_BTN_HOVER,
            activeforeground="#FFFFFF",
            relief="flat",
            bd=0,
            font=("Microsoft YaHei UI", 9),
            padx=10,
            pady=5,
            cursor="hand2",
        )
        btn_refresh.pack(side="right", padx=(0, 8))

        btn_add = tk.Button(
            title_row,
            text="＋ 添加",
            command=self._open_add_dialog,
            bg=ACCENT,
            fg="#FFFFFF",
            activebackground=ACCENT_HOVER,
            activeforeground="#FFFFFF",
            relief="flat",
            bd=0,
            font=("Microsoft YaHei UI", 9, "bold"),
            padx=12,
            pady=5,
            cursor="hand2",
        )
        btn_add.pack(side="right", padx=(0, 8))

        # Row 2: Search Box + Sort Buttons
        control_row = tk.Frame(header, bg=BG_HEADER)
        control_row.pack(fill="x", pady=(12, 0))

        self.search_var = tk.StringVar()
        self.search_var.trace_add("write", lambda *_a: self._render_content())

        search_box = tk.Frame(
            control_row,
            bg=BG_INPUT,
            padx=12,
            pady=6,
            highlightbackground=BORDER,
            highlightthickness=1,
        )
        search_box.pack(side="left", fill="x", expand=True, padx=(0, 16))

        tk.Label(search_box, text="🔍", fg=TEXT_SECONDARY, bg=BG_INPUT, font=("Segoe UI", 10)).pack(side="left")
        self.entry_search = tk.Entry(
            search_box,
            textvariable=self.search_var,
            bg=BG_INPUT,
            fg=TEXT_PRIMARY,
            insertbackground=TEXT_PRIMARY,
            relief="flat",
            bd=0,
            font=("Microsoft YaHei UI", 10),
        )
        self.entry_search.pack(side="left", fill="x", expand=True, padx=(8, 0))

        # Sort mode toggle buttons
        sort_wrap = tk.Frame(control_row, bg=BG_HEADER)
        sort_wrap.pack(side="right")

        tk.Label(
            sort_wrap,
            text="排序：",
            fg=TEXT_SECONDARY,
            bg=BG_HEADER,
            font=("Microsoft YaHei UI", 9),
        ).pack(side="left", padx=(0, 4))

        for s_key, s_label in [("freq", "🔥 常用优先"), ("recent", "🕒 最近使用"), ("name", "🔤 按名称")]:
            btn = tk.Button(
                sort_wrap,
                text=s_label,
                command=lambda k=s_key: self._select_sort(k),
                bg=BG_BTN,
                fg=TEXT_PRIMARY,
                activebackground=ACCENT_HOVER,
                activeforeground="#FFFFFF",
                relief="flat",
                bd=0,
                font=("Microsoft YaHei UI", 9),
                padx=11,
                pady=5,
                cursor="hand2",
            )
            btn.pack(side="left", padx=(0, 5))
            self._sort_buttons[s_key] = btn

        # Row 3: Category Filter Pills
        cat_row = tk.Frame(header, bg=BG_HEADER)
        cat_row.pack(fill="x", pady=(10, 0))

        all_btn = tk.Button(
            cat_row,
            text="✨ 全部（分组视图）",
            command=lambda: self._select_category("all"),
            bg=ACCENT,
            fg="#FFFFFF",
            activebackground=ACCENT_HOVER,
            activeforeground="#FFFFFF",
            relief="flat",
            bd=0,
            font=("Microsoft YaHei UI", 9, "bold"),
            padx=14,
            pady=5,
            cursor="hand2",
        )
        all_btn.pack(side="left", padx=(0, 8))
        self._cat_buttons["all"] = all_btn

        for cat in CATEGORIES:
            btn = tk.Button(
                cat_row,
                text=f"{cat.icon} {cat.name}",
                command=lambda k=cat.key: self._select_category(k),
                bg=BG_BTN,
                fg=TEXT_PRIMARY,
                activebackground=BG_BTN_HOVER,
                activeforeground="#FFFFFF",
                relief="flat",
                bd=0,
                font=("Microsoft YaHei UI", 9),
                padx=12,
                pady=5,
                cursor="hand2",
            )
            btn.pack(side="left", padx=(0, 6))
            self._cat_buttons[cat.key] = btn

        # --- Scrollable Content Area ---
        body = tk.Frame(self.outer, bg=BG_MAIN)
        body.pack(fill="both", expand=True, padx=18, pady=(14, 8))

        self.canvas = tk.Canvas(body, bg=BG_MAIN, highlightthickness=0, bd=0)
        self.scrollbar = tk.Scrollbar(body, orient="vertical", command=self.canvas.yview)
        self.content_frame = tk.Frame(self.canvas, bg=BG_MAIN)

        self.content_frame.bind(
            "<Configure>",
            lambda _e: self.canvas.configure(scrollregion=self.canvas.bbox("all")),
        )
        self.canvas_win = self.canvas.create_window((0, 0), window=self.content_frame, anchor="nw")
        self.canvas.configure(yscrollcommand=self.scrollbar.set)

        self.canvas.pack(side="left", fill="both", expand=True)
        self.scrollbar.pack(side="right", fill="y")

        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(self.canvas_win, width=e.width))
        self.win.bind_all("<MouseWheel>", self._on_mousewheel)

        # Bottom tip bar
        tip = tk.Label(
            self.outer,
            text="单击打开 · 按住拖拽到其他分类卡片或顶部标签可调整分类 · 右键查看更多 · 按 ESC 关闭",
            fg=TEXT_SECONDARY,
            bg=BG_HEADER,
            font=("Microsoft YaHei UI", 9),
            anchor="w",
            padx=22,
            pady=8,
        )
        tip.pack(fill="x", side="bottom")

        self._refresh_filter_styles()

    def _on_mousewheel(self, event) -> None:
        if self._visible:
            try:
                self.canvas.yview_scroll(int(-1 * (event.delta / 120) * 3), "units")
            except Exception:
                pass

    def _refresh_filter_styles(self) -> None:
        for k, btn in self._cat_buttons.items():
            active = k == self._active_category
            if active:
                bg = ACCENT if k == "all" else CATEGORY_MAP[k].accent
                fg = "#0B1120" if k != "all" else "#FFFFFF"
                btn.configure(bg=bg, fg=fg, font=("Microsoft YaHei UI", 9, "bold"))
            else:
                btn.configure(bg=BG_BTN, fg=TEXT_PRIMARY, font=("Microsoft YaHei UI", 9))

        for k, btn in self._sort_buttons.items():
            active = k == self.prefs.sort_mode
            btn.configure(
                bg=ACCENT if active else BG_BTN,
                fg="#FFFFFF" if active else TEXT_PRIMARY,
                font=("Microsoft YaHei UI", 9, "bold" if active else "normal"),
            )

    def _select_category(self, cat: str) -> None:
        self._active_category = cat
        self._refresh_filter_styles()
        self._render_content()

    def _select_sort(self, mode: str) -> None:
        self.prefs.sort_mode = mode
        self.prefs.save()
        self._refresh_filter_styles()
        self._render_content()

    def _sync_desktop_toggle_label(self) -> None:
        vis = are_desktop_icons_visible()
        if vis is False:
            self.btn_toggle_desktop.configure(text="👁 显示原桌面图标", bg="#14532D", fg="#86EFAC")
        else:
            self.btn_toggle_desktop.configure(text="🙈 隐藏原桌面图标", bg=BG_BTN, fg=TEXT_PRIMARY)

    def _toggle_native_desktop_icons(self) -> None:
        toggle_desktop_icons_visibility()
        self._sync_desktop_toggle_label()

    def _open_desktop_folder(self) -> None:
        user_desk = os.path.join(os.path.expanduser("~"), "Desktop")
        try:
            os.startfile(user_desk)
        except Exception:
            pass
        self.hide()

    def _get_icon(self, item: DesktopItem) -> Optional[tk.PhotoImage]:
        key = (item.path, item.mtime)
        if key in self._icon_cache:
            return self._icon_cache[key]
        png = extract_file_icon_png(item.path)
        if not png:
            return None
        try:
            img = tk.PhotoImage(master=self.win, data=png)
            self._icon_cache[key] = img
            return img
        except Exception:
            return None

    def _sort_items(self, items: list[DesktopItem]) -> list[DesktopItem]:
        now = time.time()
        mode = self.prefs.sort_mode
        if mode == "freq":
            return sorted(
                items,
                key=lambda it: (
                    -self.prefs.frequency_score(it.path, now),
                    -self.prefs.get_usage(it.path)[1],
                    it.name.lower(),
                ),
            )
        if mode == "recent":
            return sorted(
                items,
                key=lambda it: (
                    -self.prefs.get_usage(it.path)[1],
                    it.name.lower(),
                ),
            )
        return sorted(items, key=lambda it: it.name.lower())

    def refresh(self) -> None:
        self.prefs.load()
        self._items = scan_desktop_items(overrides=self.prefs.overrides)
        self._sync_desktop_toggle_label()
        self._refresh_filter_styles()
        self._render_content()

    def _clear_content(self) -> None:
        self._section_cards.clear()
        for w in self._rendered_widgets:
            try:
                w.destroy()
            except Exception:
                pass
        self._rendered_widgets.clear()

    def _render_content(self) -> None:
        self._clear_content()

        query = self.search_var.get().strip().lower()
        matched = [it for it in self._items if (not query or query in it.name.lower())]

        if self._active_category != "all":
            matched = [it for it in matched if it.category == self._active_category]

        self.lbl_count.configure(text=f"共 {len(matched)} 项")

        if not matched:
            empty = tk.Label(
                self.content_frame,
                text="没有找到匹配的桌面图标",
                fg=TEXT_SECONDARY,
                bg=BG_MAIN,
                font=("Microsoft YaHei UI", 12),
                pady=80,
            )
            empty.pack(fill="x")
            self._rendered_widgets.append(empty)
            return

        if self._active_category == "all":
            # Grouped Section Cards view with clean spacing & visual breathing room!
            grouped: dict[str, list[DesktopItem]] = {c.key: [] for c in CATEGORIES}
            for it in matched:
                grouped.setdefault(it.category, []).append(it)

            for cat in CATEGORIES:
                cat_items = grouped.get(cat.key) or []
                if not cat_items:
                    continue
                sorted_cat_items = self._sort_items(cat_items)
                self._render_section_card(cat, sorted_cat_items)
        else:
            cat = CATEGORY_MAP[self._active_category]
            self._render_section_card(cat, self._sort_items(matched))

        self.canvas.yview_moveto(0)

    def _render_section_card(self, cat: CategoryDef, items: list[DesktopItem]) -> None:
        """Render one elevated dark-glass category card with generous spacing between categories."""
        # Outer 1px subtle border wrapper + generous bottom spacing (18px) between categories
        card_border = tk.Frame(self.content_frame, bg=BG_SECTION_BORDER)
        card_border.pack(fill="x", padx=6, pady=(0, 18))
        self._rendered_widgets.append(card_border)
        self._section_cards.append((cat.key, card_border))

        card = tk.Frame(card_border, bg=BG_SECTION, padx=16, pady=14)
        card.pack(fill="both", expand=True, padx=1, pady=1)

        # Refined Category Header Row (signature accent bar + icon + title + count pill)
        sec_header = tk.Frame(card, bg=BG_SECTION)
        sec_header.pack(fill="x", pady=(0, 10))

        # Left vertical colored accent bar
        accent_bar = tk.Frame(sec_header, bg=cat.accent, width=4, height=18)
        accent_bar.pack(side="left", padx=(0, 10))
        accent_bar.pack_propagate(False)

        tk.Label(
            sec_header,
            text=f"{cat.icon}  {cat.name}",
            fg=TEXT_PRIMARY,
            bg=BG_SECTION,
            font=("Microsoft YaHei UI", 11, "bold"),
        ).pack(side="left")

        tk.Label(
            sec_header,
            text=f" {len(items)} ",
            fg=cat.accent,
            bg="#141822",
            font=("Segoe UI", 9, "bold"),
            padx=6,
            pady=1,
        ).pack(side="left", padx=(10, 0))

        # Subtle hairline divider under header
        tk.Frame(card, bg="#252C3D", height=1).pack(fill="x", pady=(0, 10))

        # 8-column crisp icon grid inside this category card
        grid = tk.Frame(card, bg=BG_SECTION)
        grid.pack(fill="x")

        cols = 8
        for c in range(cols):
            grid.grid_columnconfigure(c, weight=1, uniform=f"col_{cat.key}")

        for idx, item in enumerate(items):
            r = idx // cols
            c = idx % cols
            self._render_tile(grid, item, r, c)

    def _render_tile(self, parent: tk.Frame, item: DesktopItem, row: int, col: int) -> None:
        tile = tk.Frame(parent, bg=BG_TILE, padx=8, pady=10, cursor="hand2")
        tile.grid(row=row, column=col, padx=6, pady=6, sticky="nsew")

        img = self._get_icon(item)
        if img is not None:
            icon_lbl = tk.Label(tile, image=img, bg=BG_TILE, cursor="hand2")
            icon_lbl.image = img
        else:
            fallback = "📁" if item.is_dir else "🚀"
            icon_lbl = tk.Label(
                tile,
                text=fallback,
                fg=TEXT_PRIMARY,
                bg=BG_TILE,
                font=("Segoe UI Emoji", 28),
                cursor="hand2",
            )
        icon_lbl.pack(pady=(2, 7))

        name_lbl = tk.Label(
            tile,
            text=item.name,
            fg=TEXT_PRIMARY,
            bg=BG_TILE,
            font=("Microsoft YaHei UI", 10),
            wraplength=156,
            justify="center",
            height=2,
            cursor="hand2",
        )
        name_lbl.pack(fill="x")

        def on_enter(_e, t=tile, ic=icon_lbl, nm=name_lbl):
            t.configure(bg=BG_TILE_HOVER)
            ic.configure(bg=BG_TILE_HOVER)
            nm.configure(bg=BG_TILE_HOVER)

        def on_leave(_e, t=tile, ic=icon_lbl, nm=name_lbl):
            t.configure(bg=BG_TILE)
            ic.configure(bg=BG_TILE)
            nm.configure(bg=BG_TILE)

        for w in (tile, icon_lbl, name_lbl):
            w.bind("<Enter>", on_enter)
            w.bind("<Leave>", on_leave)
            w.bind("<ButtonPress-1>", lambda e, it=item: self._on_tile_press(e, it))
            w.bind("<B1-Motion>", self._on_tile_motion)
            w.bind("<ButtonRelease-1>", self._on_tile_release)
            w.bind("<Button-3>", lambda e, it=item: self._show_context_menu(e, it))

    def _find_drop_category(self, x_root: int, y_root: int) -> Optional[str]:
        # Check top category filter pills first
        for k, btn in self._cat_buttons.items():
            if k == "all":
                continue
            try:
                bx, by = btn.winfo_rootx(), btn.winfo_rooty()
                bw, bh = btn.winfo_width(), btn.winfo_height()
                if bx <= x_root <= bx + bw and by <= y_root <= by + bh:
                    return k
            except Exception:
                pass
        # Check rendered category section cards
        for cat_key, card_border in self._section_cards:
            try:
                cx, cy = card_border.winfo_rootx(), card_border.winfo_rooty()
                cw, ch = card_border.winfo_width(), card_border.winfo_height()
                if cx <= x_root <= cx + cw and cy <= y_root <= cy + ch:
                    return cat_key
            except Exception:
                pass
        return None

    def _update_drag_visuals(self, x_root: int, y_root: int, target_cat: Optional[str]) -> None:
        state = self._drag_state
        if not state:
            return
        item: DesktopItem = state["item"]
        for cat_key, card_border in self._section_cards:
            is_target = target_cat == cat_key and target_cat != item.category
            try:
                card_border.configure(bg=CATEGORY_MAP[cat_key].accent if is_target else BG_SECTION_BORDER)
            except Exception:
                pass

        if self._drag_ghost is None:
            ghost = tk.Toplevel(self.win)
            ghost.overrideredirect(True)
            ghost.attributes("-topmost", True)
            try:
                ghost.attributes("-alpha", 0.9)
            except Exception:
                pass
            lbl = tk.Label(
                ghost,
                text=item.name,
                bg=ACCENT,
                fg="#FFFFFF",
                font=("Microsoft YaHei UI", 9, "bold"),
                padx=12,
                pady=6,
            )
            lbl.pack()
            self._drag_ghost = ghost
            state["ghost_lbl"] = lbl

        lbl = state.get("ghost_lbl")
        if lbl is not None:
            if target_cat and target_cat != item.category:
                c = CATEGORY_MAP[target_cat]
                lbl.configure(text=f"{item.name}  →  {c.icon} {c.name}", bg=c.accent, fg="#0B1120")
            else:
                lbl.configure(text=f"拖到目标分类: {item.name}", bg=BG_BTN_HOVER, fg=TEXT_PRIMARY)

        try:
            self._drag_ghost.geometry(f"+{x_root + 14}+{y_root + 14}")
        except Exception:
            pass

    def _cleanup_drag(self) -> None:
        for _k, card_border in self._section_cards:
            try:
                card_border.configure(bg=BG_SECTION_BORDER)
            except Exception:
                pass
        if self._drag_ghost is not None:
            try:
                self._drag_ghost.destroy()
            except Exception:
                pass
            self._drag_ghost = None
        self._drag_state = None

    def _on_tile_press(self, event, item: DesktopItem) -> None:
        self._drag_state = {
            "item": item,
            "start_x": event.x_root,
            "start_y": event.y_root,
            "dragging": False,
        }

    def _on_tile_motion(self, event) -> None:
        state = self._drag_state
        if not state:
            return
        dx = abs(event.x_root - state["start_x"])
        dy = abs(event.y_root - state["start_y"])
        if not state["dragging"] and (dx > 8 or dy > 8):
            state["dragging"] = True
        if state["dragging"]:
            target_cat = self._find_drop_category(event.x_root, event.y_root)
            self._update_drag_visuals(event.x_root, event.y_root, target_cat)

    def _on_tile_release(self, event) -> None:
        state = self._drag_state
        if not state:
            return
        item: DesktopItem = state["item"]
        was_dragging = state["dragging"]
        target_cat = self._find_drop_category(event.x_root, event.y_root) if was_dragging else None
        self._cleanup_drag()
        if not was_dragging:
            self._launch_item(item.path)
        elif target_cat and target_cat != item.category:
            self._reassign_category(item.name, target_cat)

    def _launch_item(self, path: str) -> None:
        self.prefs.record_launch(path)
        try:
            os.startfile(path)
        except Exception:
            pass
        self.hide()

    def _show_context_menu(self, event, item: DesktopItem) -> None:
        self._context_menu_open = True
        menu = tk.Menu(
            self.win,
            tearoff=0,
            bg=BG_HEADER,
            fg=TEXT_PRIMARY,
            activebackground=ACCENT,
            activeforeground="#FFFFFF",
            font=("Microsoft YaHei UI", 9),
        )
        menu.add_command(label="打开", command=lambda: self._launch_item(item.path))
        menu.add_command(label="打开文件所在位置", command=lambda: self._reveal_in_explorer(item.path))
        menu.add_separator()

        # Submenu to reassign category manually (saved permanently!)
        move_menu = tk.Menu(
            menu,
            tearoff=0,
            bg=BG_HEADER,
            fg=TEXT_PRIMARY,
            activebackground=ACCENT,
            activeforeground="#FFFFFF",
            font=("Microsoft YaHei UI", 9),
        )
        for cat in CATEGORIES:
            prefix = "✓ " if item.category == cat.key else "   "
            move_menu.add_command(
                label=f"{prefix}{cat.icon} {cat.name}",
                command=lambda k=cat.key, nm=item.name: self._reassign_category(nm, k),
            )
        menu.add_cascade(label="移动到分类", menu=move_menu)
        menu.add_separator()
        menu.add_command(label="🗑 删除图标", command=lambda it=item: self._delete_item(it))
        menu.add_command(label="刷新列表", command=self.refresh)

        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()
            self.win.after(150, lambda: setattr(self, "_context_menu_open", False))

    def _reassign_category(self, item_name: str, cat_key: str) -> None:
        self.prefs.set_override(item_name, cat_key)
        self.refresh()

    def _reveal_in_explorer(self, path: str) -> None:
        try:
            subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
        except Exception:
            pass
        self.hide()

    def _create_desktop_shortcut(self, name: str, target: str, cat_key: str) -> bool:
        user_desk = os.path.join(os.path.expanduser("~"), "Desktop")
        safe_name = "".join(c for c in name.strip() if c not in r'\/:*?"<>|')
        if not safe_name:
            return False

        low_t = target.strip().lower()
        if low_t.startswith(("http://", "https://")):
            url_path = os.path.join(user_desk, f"{safe_name}.url")
            with open(url_path, "w", encoding="utf-8") as f:
                f.write(f"[InternetShortcut]\nURL={target.strip()}\n")
        else:
            lnk_path = os.path.join(user_desk, f"{safe_name}.lnk")
            workdir = target if os.path.isdir(target) else os.path.dirname(target)
            ps_script = (
                "$sh = New-Object -ComObject WScript.Shell; "
                f"$sc = $sh.CreateShortcut('{lnk_path.replace(chr(39), chr(39)*2)}'); "
                f"$sc.TargetPath = '{target.replace(chr(39), chr(39)*2)}'; "
                f"if (Test-Path '{workdir.replace(chr(39), chr(39)*2)}') {{ $sc.WorkingDirectory = '{workdir.replace(chr(39), chr(39)*2)}' }}; "
                "$sc.Save()"
            )
            res = subprocess.run(
                ["powershell", "-NoProfile", "-Command", ps_script],
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                capture_output=True,
                text=True,
            )
            if res.returncode != 0:
                return False

        self.prefs.set_override(safe_name, cat_key)
        return True

    def _open_add_dialog(self) -> None:
        self._modal_open = True
        dlg = tk.Toplevel(self.win)
        dlg.title("添加图标到桌面")
        dlg.configure(bg=BG_HEADER)
        dlg.attributes("-topmost", True)
        dlg.resizable(False, False)
        dlg.transient(self.win)

        w, h = 520, 320
        x = self.win.winfo_rootx() + (self.win.winfo_width() - w) // 2
        y = self.win.winfo_rooty() + (self.win.winfo_height() - h) // 2
        dlg.geometry(f"{w}x{h}+{x}+{y}")

        target_var = tk.StringVar()
        name_var = tk.StringVar()
        default_cat = self._active_category if self._active_category != "all" else "tools"
        cat_var = tk.StringVar(value=default_cat)

        body = tk.Frame(dlg, bg=BG_HEADER, padx=20, pady=18)
        body.pack(fill="both", expand=True)

        tk.Label(
            body,
            text="目标路径或网址（支持 .exe / .bat / 文件夹 / https://）",
            fg=TEXT_SECONDARY,
            bg=BG_HEADER,
            font=("Microsoft YaHei UI", 9),
            anchor="w",
        ).pack(fill="x")

        row_t = tk.Frame(body, bg=BG_HEADER)
        row_t.pack(fill="x", pady=(6, 12))
        entry_t = tk.Entry(
            row_t,
            textvariable=target_var,
            bg=BG_INPUT,
            fg=TEXT_PRIMARY,
            insertbackground=TEXT_PRIMARY,
            relief="flat",
            font=("Microsoft YaHei UI", 10),
        )
        entry_t.pack(side="left", fill="x", expand=True, ipady=6, padx=(0, 8))

        def pick_file() -> None:
            p = filedialog.askopenfilename(
                parent=dlg,
                title="选择程序或文件",
                filetypes=[("常用可执行/快捷方式", "*.exe;*.bat;*.cmd;*.lnk;*.url"), ("所有文件", "*.*")],
            )
            if p:
                target_var.set(os.path.normpath(p))
                if not name_var.get().strip():
                    name_var.set(os.path.splitext(os.path.basename(p))[0])

        def pick_dir() -> None:
            p = filedialog.askdirectory(parent=dlg, title="选择文件夹")
            if p:
                target_var.set(os.path.normpath(p))
                if not name_var.get().strip():
                    name_var.set(os.path.basename(os.path.normpath(p)))

        for txt, cmd in [("选文件", pick_file), ("选文件夹", pick_dir)]:
            tk.Button(
                row_t,
                text=txt,
                command=cmd,
                bg=BG_BTN,
                fg=TEXT_PRIMARY,
                activebackground=BG_BTN_HOVER,
                relief="flat",
                font=("Microsoft YaHei UI", 9),
                padx=10,
                pady=5,
                cursor="hand2",
            ).pack(side="left", padx=(4, 0))

        tk.Label(
            body,
            text="显示名称",
            fg=TEXT_SECONDARY,
            bg=BG_HEADER,
            font=("Microsoft YaHei UI", 9),
            anchor="w",
        ).pack(fill="x")
        tk.Entry(
            body,
            textvariable=name_var,
            bg=BG_INPUT,
            fg=TEXT_PRIMARY,
            insertbackground=TEXT_PRIMARY,
            relief="flat",
            font=("Microsoft YaHei UI", 10),
        ).pack(fill="x", pady=(6, 12), ipady=6)

        tk.Label(
            body,
            text="放入分类",
            fg=TEXT_SECONDARY,
            bg=BG_HEADER,
            font=("Microsoft YaHei UI", 9),
            anchor="w",
        ).pack(fill="x")

        cat_box = tk.Frame(body, bg=BG_HEADER)
        cat_box.pack(fill="x", pady=(6, 16))
        cat_btns: dict[str, tk.Button] = {}

        def refresh_cat_btns() -> None:
            cur = cat_var.get()
            for k, b in cat_btns.items():
                if k == cur:
                    b.configure(bg=CATEGORY_MAP[k].accent, fg="#0B1120", font=("Microsoft YaHei UI", 8, "bold"))
                else:
                    b.configure(bg=BG_BTN, fg=TEXT_PRIMARY, font=("Microsoft YaHei UI", 8))

        for c in CATEGORIES:
            b = tk.Button(
                cat_box,
                text=f"{c.icon} {c.name}",
                command=lambda k=c.key: (cat_var.set(k), refresh_cat_btns()),
                relief="flat",
                padx=8,
                pady=4,
                cursor="hand2",
            )
            b.pack(side="left", padx=(0, 4))
            cat_btns[c.key] = b
        refresh_cat_btns()

        def close_dlg() -> None:
            try:
                dlg.destroy()
            except Exception:
                pass
            self._modal_open = False
            self.win.focus_force()

        def submit() -> None:
            t = target_var.get().strip()
            nm = name_var.get().strip()
            if not t or not nm:
                messagebox.showwarning("提示", "请填写目标路径/网址和显示名称", parent=dlg)
                return
            if not t.lower().startswith(("http://", "https://")) and not os.path.exists(t):
                messagebox.showwarning("提示", f"找不到目标路径：\n{t}", parent=dlg)
                return
            if self._create_desktop_shortcut(nm, t, cat_var.get()):
                close_dlg()
                self.refresh()
            else:
                messagebox.showerror("失败", "创建桌面快捷方式失败", parent=dlg)

        btn_row = tk.Frame(body, bg=BG_HEADER)
        btn_row.pack(fill="x")
        tk.Button(
            btn_row,
            text="确定添加",
            command=submit,
            bg=ACCENT,
            fg="#FFFFFF",
            activebackground=ACCENT_HOVER,
            relief="flat",
            font=("Microsoft YaHei UI", 9, "bold"),
            padx=16,
            pady=6,
            cursor="hand2",
        ).pack(side="right")
        tk.Button(
            btn_row,
            text="取消",
            command=close_dlg,
            bg=BG_BTN,
            fg=TEXT_PRIMARY,
            relief="flat",
            font=("Microsoft YaHei UI", 9),
            padx=14,
            pady=6,
            cursor="hand2",
        ).pack(side="right", padx=(0, 8))

        dlg.protocol("WM_DELETE_WINDOW", close_dlg)
        entry_t.focus_set()

    def _delete_item(self, item: DesktopItem) -> None:
        self._modal_open = True
        try:
            ok = messagebox.askyesno(
                "确认删除",
                f"确定将「{item.name}」移到回收站并从桌面移除吗？",
                parent=self.win,
            )
            if not ok:
                return
            norm = os.path.normpath(item.path).replace("'", "''")
            if item.is_dir:
                ps = (
                    "Add-Type -AssemblyName Microsoft.VisualBasic; "
                    f"[Microsoft.VisualBasic.FileIO.FileSystem]::DeleteDirectory('{norm}', 'OnlyErrorDialogs', 'SendToRecycleBin')"
                )
            else:
                ps = (
                    "Add-Type -AssemblyName Microsoft.VisualBasic; "
                    f"[Microsoft.VisualBasic.FileIO.FileSystem]::DeleteFile('{norm}', 'OnlyErrorDialogs', 'SendToRecycleBin')"
                )
            res = subprocess.run(
                ["powershell", "-NoProfile", "-Command", ps],
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                capture_output=True,
                text=True,
            )
            if res.returncode != 0 or os.path.exists(item.path):
                messagebox.showerror(
                    "删除失败",
                    "无法删除该图标（如果在公共桌面，可能需要管理员权限）。",
                    parent=self.win,
                )
                return
            self.refresh()
        finally:
            self._modal_open = False
            try:
                self.win.focus_force()
            except Exception:
                pass

    def _on_focus_out(self, _event=None) -> None:
        if not self._visible or self._context_menu_open or self._modal_open:
            return
        self.win.after(120, self._check_focus_close)

    def _check_focus_close(self) -> None:
        if not self._visible or self._context_menu_open or self._modal_open:
            return
        try:
            focused = self.win.focus_get()
            if focused is None:
                self.hide()
        except Exception:
            pass

    def show(self, anchor_bottom: bool = False) -> None:
        self.search_var.set("")
        self.refresh()

        wl, wt, wr, wb = get_work_area()
        avail_w = wr - wl
        avail_h = wb - wt
        # Large, spacious, dead-centered iOS/macOS Launchpad (~84% of screen)
        w = max(960, int(avail_w * 0.84))
        h = max(680, int(avail_h * 0.84))
        w = min(w, avail_w - 40)
        h = min(h, avail_h - 40)
        x = wl + (avail_w - w) // 2
        y = wt + (avail_h - h) // 2

        self.win.geometry(f"{w}x{h}+{x}+{y}")
        self.win.deiconify()
        self.win.attributes("-topmost", True)
        self.win.lift()
        self.win.focus_force()
        self.entry_search.focus_set()
        self._visible = True

    def hide(self) -> None:
        self._visible = False
        if self.standalone:
            try:
                self.win.destroy()
            except Exception:
                pass
        else:
            self.win.withdraw()
        if self._on_close_callback:
            try:
                self._on_close_callback()
            except Exception:
                pass

    def toggle(self, anchor_bottom: bool = False) -> None:
        if self._visible:
            self.hide()
        else:
            self.show(anchor_bottom=anchor_bottom)


def main() -> None:
    enable_dpi_awareness()
    root = tk.Tk()
    drawer = DesktopDrawerPopup(root, standalone=True)
    drawer.show(anchor_bottom=True)
    root.mainloop()


if __name__ == "__main__":
    main()
