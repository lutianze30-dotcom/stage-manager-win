"""Unit tests for 16:9 Stage Manager geometry, size filter, DWM dock swap, and true minimize."""

from unittest.mock import patch

from layouts import (
    ASPECT_16_9,
    CARD_HEADER_H,
    THREE_WINDOW_PRESETS,
    TWO_WINDOW_PRESETS,
    compute_stage_manager_layout,
    compute_three_window_layout,
    compute_two_window_layout,
)
from stage_manager import StageManagerController
from win32_api import WindowInfo


def assert_in_bounds(rect, work_area):
    x, y, w, h = rect
    l, t, r, b = work_area
    assert x >= l and y >= t and x + w <= r and y + h <= b, f"{rect} out of {work_area}"


def assert_16_9(w, h, tol=0.02):
    ratio = w / h
    assert abs(ratio - ASPECT_16_9) < tol, f"Expected ~16:9, got {w}x{h} ({ratio:.3f})"


def test_two_and_three_window_layouts():
    wa = (0, 0, 2560, 1390)
    for preset in TWO_WINDOW_PRESETS:
        rects = compute_two_window_layout(wa, preset=preset.key)
        assert len(rects) == 2
        for r in rects:
            assert_in_bounds(r, wa)
        if preset.key == "dual_16_9":
            for r in rects:
                assert_16_9(r[2], r[3])

    for preset in THREE_WINDOW_PRESETS:
        rects = compute_three_window_layout(wa, preset=preset.key)
        assert len(rects) == 3
        for r in rects:
            assert_in_bounds(r, wa)
    print("test_two_and_three_window_layouts PASSED")


def test_stage_manager_2k_geometry():
    wa = (0, 0, 2560, 1390)
    for slots in (3, 4, 5):
        geom = compute_stage_manager_layout(wa, slot_count=slots)
        assert geom.visible_slots == slots
        assert len(geom.slot_rects) == slots
        assert_in_bounds(geom.main_rect, wa)
        # Main stage starts right below top floating bar and fills down to taskbar
        assert geom.main_rect[1] == wa[1] + 42
        assert geom.main_rect[1] + geom.main_rect[3] == wa[3] - 8

        mx = geom.main_rect[0]
        for i, slot in enumerate(geom.slot_rects):
            assert_in_bounds(slot, wa)
            sx, sy, sw, sh = slot
            assert_16_9(sw, sh - CARD_HEADER_H)
            assert sx + sw < mx, f"Left slot {slot} overlaps main {geom.main_rect}"
            if i > 0:
                prev_y = geom.slot_rects[i - 1][1]
                prev_h = geom.slot_rects[i - 1][3]
                assert sy >= prev_y + prev_h

        print(
            f"  2K slots={slots}: card={geom.slot_rects[0][2]}x{geom.slot_rects[0][3]}, "
            f"main={geom.main_rect[2]}x{geom.main_rect[3]}"
        )
    print("test_stage_manager_2k_geometry PASSED")


def test_default_stage_size_filter_swap_and_minimize():
    wa = (0, 0, 2560, 1390)
    dock_states = []
    dock_hidden = []

    ctrl = StageManagerController(
        on_dock_update=lambda hwnds, rects: dock_states.append(list(hwnds)),
        on_dock_hide=lambda: dock_hidden.append(True),
    )

    # 3 large windows + 1 small reminder widget (e.g. 管家提醒 380x260)
    wins = [
        WindowInfo(hwnd=100, title="Main App", class_name="Test", rect=(200, 100, 1400, 900), pid=1000),
        WindowInfo(hwnd=101, title="Gemini", class_name="Test", rect=(100, 100, 1200, 800), pid=1001),
        WindowInfo(hwnd=102, title="Antigravity", class_name="Test", rect=(150, 150, 1300, 850), pid=1002),
        WindowInfo(hwnd=999, title="管家提醒", class_name="Test", rect=(2100, 900, 380, 260), pid=1999),
    ]

    moved_rects = []

    def fake_move(hwnd, x, y, w, h, **_kwargs):
        moved_rects.append((hwnd, (x, y, w, h)))
        return True

    with (
        patch("stage_manager.get_work_area", return_value=wa),
        patch("stage_manager.get_virtual_screen_bounds", return_value=(0, 0, 2560, 1440)),
        patch("stage_manager.get_foreground_window", return_value=100),
        patch("stage_manager.get_visible_windows", return_value=wins),
        patch("stage_manager.move_window_exact", side_effect=fake_move),
        patch("stage_manager.focus_desktop"),
        patch("stage_manager.is_window_valid", return_value=True),
        patch("stage_manager.is_window_minimized", return_value=False),
        patch("stage_manager.minimize_window_with_restore_rect", return_value=True) as mock_min,
        patch("stage_manager.get_window_title", side_effect=lambda h: f"Win {h}"),
    ):
        # 1. Default smart_arrange enters Stage Manager even with 3 large windows, and IGNORES 999!
        res = ctrl.smart_arrange()
        assert res.mode == "stage"
        assert ctrl.stage_active
        assert ctrl.main_hwnd == 100
        assert ctrl.side_slots == [101, 102]
        assert 999 not in ctrl.side_slots and 999 != ctrl.main_hwnd
        assert dock_states[-1] == [101, 102]
        # Main window (100) is on-screen inside work_area; side slots (101, 102) are cleanly parked
        main_moves = [r for h, r in moved_rects if h == 100]
        assert_in_bounds(main_moves[-1], wa)
        assert ctrl.parked_hwnds == {101, 102}

        # 2. Click left card index 1 (hwnd=102) -> swaps 102 <-> 100 at index 1!
        ctrl.swap_from_dock(1, 102)
        assert ctrl.main_hwnd == 102
        assert ctrl.side_slots == [101, 100]
        assert dock_states[-1] == [101, 100]

        # 3. User minimizes main window (102): main becomes None, NO new window popped out!
        ctrl.on_window_minimized(102)
        assert ctrl.main_hwnd is None
        assert ctrl.side_slots == [101, 100]

        # 4. User minimizes left card (101) via '—' button: atomically sets ON-SCREEN restore rect & minimizes!
        ctrl.minimize_from_dock(0, 101)
        assert ctrl.side_slots == [100]
        assert mock_min.called
        min_hwnd, min_restore_rect = mock_min.call_args[0]
        assert min_hwnd == 101
        assert_in_bounds(min_restore_rect, wa)
        assert dock_states[-1] == [100]

        # 5. User explicitly switches to 2-window layout -> dock hides & all parked restored!
        res2 = ctrl.apply_two_layout("left_right")
        assert res2.mode == "two"
        assert not ctrl.stage_active
        assert ctrl.parked_hwnds == set()
        assert len(dock_hidden) >= 1

    print("test_default_stage_size_filter_swap_and_minimize PASSED")


def test_drag_to_dock_shift_and_overflow():
    wa = (0, 0, 2560, 1390)
    dock_states = []
    ctrl = StageManagerController(on_dock_update=lambda hwnds, _rects: dock_states.append(list(hwnds)))
    ctrl.slot_count = 5

    # 6 large windows -> main=100, side_slots=[101, 102, 103, 104, 105] (5/5 full!)
    wins_full = [
        WindowInfo(hwnd=100 + i, title=f"Win {i}", class_name="Test", rect=(200, 100, 1400, 900), pid=1000 + i)
        for i in range(6)
    ]
    minimized = []

    with (
        patch("stage_manager.get_work_area", return_value=wa),
        patch("stage_manager.get_virtual_screen_bounds", return_value=(0, 0, 2560, 1440)),
        patch("stage_manager.get_foreground_window", return_value=100),
        patch("stage_manager.move_window_exact", return_value=True),
        patch("stage_manager.focus_desktop") as mock_focus_desktop,
        patch("stage_manager.is_window_valid", return_value=True),
        patch("stage_manager.is_window_minimized", return_value=False),
        patch("stage_manager.get_window_rect", return_value=(400, 200, 1200, 800)),
        patch(
            "stage_manager.minimize_window_with_restore_rect",
            side_effect=lambda h, r: minimized.append(h) or True,
        ),
    ):
        # Start with 3 windows -> main=100, side_slots=[101, 102] (2/5)
        with patch("stage_manager.get_visible_windows", return_value=wins_full[:3]):
            ctrl.smart_arrange()
        assert ctrl.main_hwnd == 100
        assert ctrl.side_slots == [101, 102]

        # Pointer OUTSIDE left dock (x=800) -> MUST return None even if window edge touches dock
        assert ctrl.hit_test_dock_drop(800, 100, dragging_hwnd=200) is None

        # Small reminder window (380x260) -> NOT eligible for dock
        assert not ctrl.can_dock_window(999, (100, 100, 380, 260))
        # Normal window (1200x800) -> eligible
        assert ctrl.can_dock_window(200, (100, 100, 1200, 800))

        # Hover over slot 0 (occupied by 101) -> shift down, NOT full
        slot0 = ctrl.geometry.slot_rects[0]
        hit0 = ctrl.hit_test_dock_drop(slot0[0] + 50, slot0[1] + 50, dragging_hwnd=200)
        assert hit0 is not None
        assert hit0.slot_index == 0
        assert not hit0.will_push_out

        # Drop new window 200 onto slot 0 -> [200, 101, 102], main stays 100!
        ctrl.dock_window_at(200, hit0.slot_index)
        assert ctrl.side_slots == [200, 101, 102]
        assert ctrl.main_hwnd == 100
        assert minimized == []

        # Now start with FULL 5/5 dock: main=100, side=[101, 102, 103, 104, 105]
        with patch("stage_manager.get_visible_windows", return_value=wins_full):
            ctrl.smart_arrange()
        assert ctrl.side_slots == [101, 102, 103, 104, 105]

        # Hover main window (100) over slot 1 (102) -> will_push_out MUST be True!
        slot1 = ctrl.geometry.slot_rects[1]
        hit1 = ctrl.hit_test_dock_drop(slot1[0] + 50, slot1[1] + 50, dragging_hwnd=100)
        assert hit1 is not None
        assert hit1.slot_index == 1
        assert hit1.will_push_out

        # Drop main window (100) onto slot 1 -> main becomes EMPTY (None), NO window popped out,
        # focus_desktop() called, 100 enters slot 1, and 105 minimized to taskbar!
        ctrl.dock_window_at(100, hit1.slot_index)
        assert ctrl.main_hwnd is None
        assert ctrl.side_slots == [101, 100, 102, 103, 104]
        assert 100 in ctrl.parked_hwnds
        assert 105 not in ctrl.parked_hwnds
        assert minimized == [105]
        assert mock_focus_desktop.called

        # Clean up recovery file state
        ctrl.restore_windows()

    print("test_drag_to_dock_shift_and_overflow PASSED")


def test_watchdog_recovery():
    import json, tempfile, os
    from watchdog import recover_parked_windows

    wa = (0, 0, 2560, 1390)
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as tf:
        json.dump({"rects": {"555": [200, 100, 1200, 800]}}, tf)
        tmp_path = tf.name

    restored_calls = []
    try:
        with (
            patch("watchdog.get_work_area", return_value=wa),
            patch("watchdog.is_window_valid", return_value=True),
            patch("watchdog.is_window_minimized", return_value=False),
            patch("watchdog.get_window_rect", return_value=(2720, 80, 2096, 1179)),
            patch("watchdog.move_window_exact", side_effect=lambda h, x, y, w, h2, **kw: restored_calls.append((h, x, y, w, h2)) or True),
        ):
            count = recover_parked_windows(tmp_path)
            assert count == 1
            assert len(restored_calls) == 1
            assert restored_calls[0] == (555, 200, 100, 1200, 800)
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
    print("test_watchdog_recovery PASSED")


if __name__ == "__main__":
    test_two_and_three_window_layouts()
    test_stage_manager_2k_geometry()
    test_default_stage_size_filter_swap_and_minimize()
    test_drag_to_dock_shift_and_overflow()
    test_watchdog_recovery()
    print("ALL TESTS PASSED!")
