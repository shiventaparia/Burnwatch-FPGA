"""Catch stale status, transposed coordinates and incomplete board runs."""
from unittest.mock import Mock

import numpy as np
import pytest

from board_check import check_frame, replay, read_plan
from detector.config import IMG_H, IMG_W, TILES_X, TILES_Y


def test_first_bad_tile():
    expected = np.zeros((TILES_Y, TILES_X), np.uint8)
    actual = expected.copy()
    actual[3, 17] = 255
    with pytest.raises(ValueError, match=r"Frame 7.*\[3,17\].*255.*0"):
        check_frame(7, (actual, False, 0), expected, 0, 0)


@pytest.mark.parametrize("gate,changed", [(True, 0), (False, 1)])
def test_status_mismatch(gate, changed):
    expected = np.zeros((TILES_Y, TILES_X), np.uint8)
    with pytest.raises(ValueError, match="gate/count"):
        check_frame(0, (expected, gate, changed), expected, 0, 0)


@pytest.mark.parametrize("driver, offset", [("hls", 0xA0), ("rtl", 0x28)])
def test_counter_must_restart_after_reset(tmp_path, driver, offset):
    from device.axis_engine import AxisEngine
    from device.pl_engine import PlEngine

    expected = np.zeros((TILES_Y, TILES_X), np.uint8)
    engine = Mock(frame_count_offset=(AxisEngine if driver == "rtl" else PlEngine).frame_count_offset)
    engine.step.return_value = (expected, False, 0)
    engine.ip.read.side_effect = [1, 2]
    for name in ("params.txt", "expect.txt"):
        (tmp_path / name).write_text("")
    rows = [(0, 1, 1, 0, 0), (1, 1, 0, 0, 0)]
    for i in range(2):
        (tmp_path / f"frame_{i:04d}.bin").write_bytes(bytes(IMG_H*IMG_W*4))
        (tmp_path / f"scores_{i:04d}.bin").write_bytes(expected.tobytes())
    with pytest.raises(ValueError, match="counter 2, expected 1"):
        replay(tmp_path, engine, rows, {"frames_checked": 0}, True)
    assert engine.reset.call_count == 2
    engine.ip.read.assert_called_with(offset)


def test_incomplete_fixture(tmp_path):
    (tmp_path / "params.txt").write_text("SPEC 1\nIMG_W 1280\nIMG_H 720\nTILE 16\nFRAMES 40\n")
    (tmp_path / "expect.txt").write_text("0 1 1 0 0\n")
    with pytest.raises(ValueError, match="complete plan"):
        read_plan(tmp_path)
