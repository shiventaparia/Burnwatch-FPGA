"""The live runner's decision must depend on the scene, not on how fast frames arrive."""
import json

import cv2
import numpy as np
import pytest

import burnwatch


def scene(t, rising):
    """The --demo scene in continuous time: a flickering grey patch that rises, or one that never appears."""
    frame = np.full((720, 1280, 3), 38, np.uint8)
    i = int(t * 3 + 1e-6)
    if rising and i >= 5:
        frame[max(0, 480 - (i - 5) * 6):560, 560:720] = 65 if i % 2 else 128
    return frame


def run(tmp_path, monkeypatch, fps, rising):
    monkeypatch.setattr(burnwatch, "frames",
                        lambda args: ((n / fps, scene(n / fps, rising)) for n in range(16 * fps)))
    monkeypatch.setattr("sys.argv", ["burnwatch.py", "--demo", "--output", str(tmp_path / str(fps))])
    burnwatch.main()
    log = next((tmp_path / str(fps)).glob("*/events.jsonl"))
    return [json.loads(line)["elapsed_s"] for line in log.read_text().splitlines()]


@pytest.mark.parametrize("rising", [True, False])
def test_same_alarm_at_3_10_and_30_fps(tmp_path, monkeypatch, rising):
    at3, at10, at30 = (run(tmp_path, monkeypatch, fps, rising) for fps in (3, 10, 30))
    assert len(at3) == (1 if rising else 0)
    assert len(at10) == len(at30) == len(at3)
    # A source can only be sampled on its own frames, so times may differ by one 10 fps frame.
    assert at10 == pytest.approx(at3, abs=0.11) and at30 == pytest.approx(at3, abs=0.11)


def test_video_cli_can_keep_a_smaller_smoke_like_track(tmp_path, monkeypatch):
    """Exercise the video decoder, default CLI settings, tracker and saved alert together."""
    from tools.synthetic_regression import scene as synthetic_scene

    clip = tmp_path / "distractor.avi"
    writer = cv2.VideoWriter(str(clip), cv2.VideoWriter_fourcc(*"MJPG"), 3, (1280, 720))
    try:
        assert writer.isOpened()
        for i in range(30):
            frame = synthetic_scene("rising_patch", i)
            if i in (12, 21):
                frame[32:352, 32:352] = 128
            writer.write(frame)
    finally:
        writer.release()

    def alerts(name, *flags):
        folder = tmp_path / name
        monkeypatch.setattr("sys.argv", ["burnwatch.py", "--video", str(clip), "--output", str(folder), *flags])
        burnwatch.main()
        log = next(folder.glob("*/events.jsonl"))
        return [json.loads(line) for line in log.read_text().splitlines()]

    assert alerts("single") == []
    event, = alerts("multi", "--multi-region")
    assert event["state"] == "SUSPECT" and event["tracker"] == "multi"
    assert event["bbox_pixels"][0] >= 544  # right-hand patch, clear of the distractor
    hybrid, = alerts("hybrid", "--hybrid")
    assert hybrid["tracker"] == "hybrid" and hybrid["bbox_pixels"][0] >= 544
    fallback, = alerts("plume", "--plume")
    assert fallback["tracker"] == "plume" and fallback["evidence"] == "scores"
    assert fallback["bbox_pixels"] == hybrid["bbox_pixels"] and fallback["elapsed_s"] == hybrid["elapsed_s"]


def test_live_runner_skips_only_confirmed_drops(tmp_path, monkeypatch, capsys):
    from device import axis_engine as ax
    from detector.golden import TileEngine

    class Intermittent(TileEngine):
        def __init__(self, failure):
            super().__init__(tile=8)
            self.failure = failure
            self.calls = 0
            self.closed = False

        def step(self, *args):
            self.calls += 1
            if self.calls == 22:
                raise self.failure
            return super().step(*args)

        def close(self):
            self.closed = True

    monkeypatch.setattr("sys.argv", ["burnwatch.py", "--demo", "--rtl-bit", "test.bit",
                                     "--output", str(tmp_path)])
    engine = Intermittent(ax.InputFrameDropped("recoverable"))
    monkeypatch.setattr(ax, "AxisEngine", lambda *args: engine)
    burnwatch.main()
    assert engine.calls == 48 and engine.closed
    assert "Input frames dropped after recovery: 1" in capsys.readouterr().out
    records = next(tmp_path.glob("*/events.jsonl")).read_text().splitlines()
    assert len(records) == 1
    assert json.loads(records[0])["tracker"] == "single"
    assert json.loads(records[0])["elapsed_s"] >= 13.0  # rebuild persistence after the gap

    engine = Intermittent(TimeoutError("no acknowledgement"))
    with pytest.raises(TimeoutError, match="no acknowledgement"):
        burnwatch.main()
    assert engine.calls == 22 and engine.closed
