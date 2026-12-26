"""Pure geometry layout calculators for 2-window, 3-window, and 16:9 Stage Manager modes."""

from __future__ import annotations

from dataclasses import dataclass

Rect = tuple[int, int, int, int]  # (x, y, width, height)
WorkArea = tuple[int, int, int, int]  # (left, top, right, bottom)

ASPECT_16_9 = 16.0 / 9.0
CARD_HEADER_H = 24  # Thin title bar height on each left 16:9 preview card


@dataclass(frozen=True)
class LayoutPreset:
    key: str
    name: str
    description: str


TWO_WINDOW_PRESETS: list[LayoutPreset] = [
    LayoutPreset("left_right", "左右平分", "左 50% / 右 50%"),
    LayoutPreset("main_side", "主次分屏", "左 65% / 右 35%"),
    LayoutPreset("top_bottom", "上下分屏", "上 50% / 下 50%"),
    LayoutPreset("dual_16_9", "双 16:9", "左右两个 16:9 居中并排"),
]

THREE_WINDOW_PRESETS: list[LayoutPreset] = [
    LayoutPreset("main_left_2_right", "左主右双", "左 55% 全高 / 右 45% 上下双窗"),
    LayoutPreset("three_columns", "三栏并排", "左 / 中 / 右 均分三栏"),
    LayoutPreset("top_1_bottom_2", "上一二下", "上 55% 全宽 / 下 45% 左右双窗"),
    LayoutPreset("main_right_2_left", "左双右主", "左 45% 上下双窗 / 右 55% 全高"),
]


def _fit_16_9(max_w: float, max_h: float) -> tuple[int, int]:
    """Return the largest (w, h) with 16:9 aspect ratio that fits within (max_w, max_h)."""
    if max_w <= 0 or max_h <= 0:
        return (160, 90)
    if max_w / max_h >= ASPECT_16_9:
        h = max_h
        w = h * ASPECT_16_9
    else:
        w = max_w
        h = w / ASPECT_16_9
    return (int(round(w)), int(round(h)))


def compute_two_window_layout(
    work_area: WorkArea,
    preset: str = "left_right",
    margin: int = 10,
    gap: int = 10,
    top_reserve: int = 44,
) -> list[Rect]:
    """Return 2 rects [(x, y, w, h), (x, y, w, h)] for the given 2-window preset."""
    left, top, right, bottom = work_area
    x0 = left + margin
    y0 = top + margin + top_reserve
    avail_w = max(320, (right - left) - 2 * margin)
    avail_h = max(200, (bottom - top) - 2 * margin - top_reserve)

    if preset == "main_side":
        w1 = int(round((avail_w - gap) * 0.65))
        w2 = avail_w - gap - w1
        return [
            (x0, y0, w1, avail_h),
            (x0 + w1 + gap, y0, w2, avail_h),
        ]

    if preset == "top_bottom":
        h1 = (avail_h - gap) // 2
        h2 = avail_h - gap - h1
        return [
            (x0, y0, avail_w, h1),
            (x0, y0 + h1 + gap, avail_w, h2),
        ]

    if preset == "dual_16_9":
        half_w = (avail_w - gap) / 2.0
        w, h = _fit_16_9(half_w, avail_h)
        total_w = 2 * w + gap
        sx = x0 + (avail_w - total_w) // 2
        sy = y0 + (avail_h - h) // 2
        return [
            (sx, sy, w, h),
            (sx + w + gap, sy, w, h),
        ]

    w1 = (avail_w - gap) // 2
    w2 = avail_w - gap - w1
    return [
        (x0, y0, w1, avail_h),
        (x0 + w1 + gap, y0, w2, avail_h),
    ]


def compute_three_window_layout(
    work_area: WorkArea,
    preset: str = "main_left_2_right",
    margin: int = 10,
    gap: int = 10,
    top_reserve: int = 44,
) -> list[Rect]:
    """Return 3 rects [(x, y, w, h), ...] for the given 3-window preset."""
    left, top, right, bottom = work_area
    x0 = left + margin
    y0 = top + margin + top_reserve
    avail_w = max(480, (right - left) - 2 * margin)
    avail_h = max(240, (bottom - top) - 2 * margin - top_reserve)

    if preset == "three_columns":
        w1 = (avail_w - 2 * gap) // 3
        w2 = (avail_w - 2 * gap) // 3
        w3 = avail_w - 2 * gap - w1 - w2
        return [
            (x0, y0, w1, avail_h),
            (x0 + w1 + gap, y0, w2, avail_h),
            (x0 + w1 + gap + w2 + gap, y0, w3, avail_h),
        ]

    if preset == "top_1_bottom_2":
        h_top = int(round((avail_h - gap) * 0.55))
        h_bot = avail_h - gap - h_top
        w_l = (avail_w - gap) // 2
        w_r = avail_w - gap - w_l
        return [
            (x0, y0, avail_w, h_top),
            (x0, y0 + h_top + gap, w_l, h_bot),
            (x0 + w_l + gap, y0 + h_top + gap, w_r, h_bot),
        ]

    if preset == "main_right_2_left":
        w_left = int(round((avail_w - gap) * 0.45))
        w_right = avail_w - gap - w_left
        h_top = (avail_h - gap) // 2
        h_bot = avail_h - gap - h_top
        return [
            (x0 + w_left + gap, y0, w_right, avail_h),
            (x0, y0, w_left, h_top),
            (x0, y0 + h_top + gap, w_left, h_bot),
        ]

    w_left = int(round((avail_w - gap) * 0.55))
    w_right = avail_w - gap - w_left
    h_top = (avail_h - gap) // 2
    h_bot = avail_h - gap - h_top
    return [
        (x0, y0, w_left, avail_h),
        (x0 + w_left + gap, y0, w_right, h_top),
        (x0 + w_left + gap, y0 + h_top + gap, w_right, h_bot),
    ]


@dataclass
class StageManagerGeometry:
    main_rect: Rect
    slot_rects: list[Rect]
    visible_slots: int
    slot_size: tuple[int, int]  # (slot_w, slot_h)


def compute_stage_manager_layout(
    work_area: WorkArea,
    slot_count: int = 5,
    margin: int = 8,
    gap: int = 8,
    main_top_reserve: int = 42,
) -> StageManagerGeometry:
    """
    Compute Stage Manager geometry:
    - Left column: `slot_count` (default 5) stacked 16:9 preview cards from top to bottom
    - Right Main Stage: keeps full remaining width and fills vertically from right below
      the top floating control bar all the way down to the taskbar (zero vertical waste).
    """
    left, top, right, bottom = work_area
    x0 = left + margin
    y0 = top + margin
    avail_w = max(640, (right - left) - 2 * margin)
    avail_h = max(360, (bottom - top) - 2 * margin)

    visible_slots = max(3, min(slot_count, 6))

    # Left column fills full height top-to-bottom above the taskbar
    slot_h = int((avail_h - (visible_slots - 1) * gap) // visible_slots)
    preview_h = max(80, slot_h - CARD_HEADER_H)
    slot_w = int(round(preview_h * ASPECT_16_9))

    # Cap left dock width to 26% of screen width so the right main stage stays HUGE
    max_dock_w = int(round(avail_w * 0.26))
    if slot_w > max_dock_w:
        slot_w = max_dock_w
        preview_h = int(round(slot_w / ASPECT_16_9))
        slot_h = preview_h + CARD_HEADER_H

    total_left_h = visible_slots * slot_h + (visible_slots - 1) * gap
    left_start_y = y0 + max(0, (avail_h - total_left_h) // 2)

    slot_rects: list[Rect] = []
    for i in range(visible_slots):
        sy = left_start_y + i * (slot_h + gap)
        slot_rects.append((x0, sy, slot_w, slot_h))

    # Right Main Stage: full remaining width, vertically filling from below top bar to taskbar
    stage_gap = max(14, int(round(gap * 1.8)))
    rem_x = x0 + slot_w + stage_gap
    rem_w = max(320, avail_w - slot_w - stage_gap)

    main_x = rem_x
    main_w = rem_w
    main_y = top + main_top_reserve
    main_h = max(240, (bottom - margin) - main_y)

    return StageManagerGeometry(
        main_rect=(main_x, main_y, main_w, main_h),
        slot_rects=slot_rects,
        visible_slots=visible_slots,
        slot_size=(slot_w, slot_h),
    )
