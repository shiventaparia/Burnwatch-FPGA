"""Guard reported benchmark counts and the association between alerts and reviewed frames."""
import json
from pathlib import Path
from unittest.mock import Mock

import pytest

from detector.config import ArmParams, Params
from tools import eval_clips, heldout_eval

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("tile", [8, 16])
@pytest.mark.parametrize("path", ["heldout/tile", "regression/public"])
def test_public_report_matches_labels_and_alarm_totals(tile, path):
    labels = eval_clips.read_labels(ROOT / "testdata" / "heldout_labels.csv")
    report = json.loads((ROOT / "docs" / f"{path}{tile}.json").read_text())
    if path.startswith("regression/"):
        assert (report["source"], report["split"]) == ("public", "regression")
    mode, clips = heldout_eval.merge([report], labels)
    assert mode == tile and len(clips) == 32
    assert heldout_eval.summarise(clips) == report["summary"]
    assert all((r["stage"] == "alarm") == bool(r["alarms"]) for r in clips)


def test_reject_inconsistent_benchmark_chunks():
    labels = [{"clip": "a", "label": "smoke"}, {"clip": "b", "label": "other"}]
    a, b = ({"tile": 8, "clips": [r]} for r in labels)
    assert heldout_eval.merge([b, a], labels) == (8, labels)
    for parts in ([a], [a, a, b], [a, dict(b, tile=16)], [a, dict(b, clips=[dict(labels[1], label="smoke")])]):
        with pytest.raises(ValueError):
            heldout_eval.merge(parts, labels)


def test_review_uses_first_alarm_inside_window(monkeypatch):
    row = dict(clip="a", label="smoke", smoke_start_s="180", smoke_end_s="245", notes="")
    times = [10, 240, 410]
    frames = [(t, None) for t in times]
    def pipeline(*args):
        for t in times:
            yield dict(t=t, gate=False, region=None, actions=[{"type": "upload"}])

    monkeypatch.setattr(eval_clips, "pipeline", pipeline)
    result = eval_clips.evaluate(row, frames, Params(), ArmParams(), 0)
    eval_clips.attach_review([result], {("a", 10): "no", ("a", 240): "yes"})
    assert result["detected"] and result["tts"] == 60 and result["false"] == 2
    assert result["on_smoke"] == "yes" and result["alarms"] == times
    table = eval_clips.table_md([result], Params(), ArmParams(), 3, "test")
    assert "10.0, 240.0, 410.0" in table


@pytest.mark.parametrize("fps, grabbed, error", [(0, True, ValueError), (30, False, OSError), (30, True, OSError)])
def test_unusable_clip_cannot_be_counted_as_a_miss(monkeypatch, fps, grabbed, error):
    cap = Mock()
    cap.get.return_value = fps
    cap.grab.return_value = grabbed
    cap.retrieve.return_value = False, None
    monkeypatch.setattr(eval_clips.cv2, "VideoCapture", lambda path: cap)
    with pytest.raises(error):
        list(eval_clips.clip_frames("invalid", 3))
    cap.release.assert_called_once()


def test_evaluators_agree_on_smoke_window(monkeypatch):
    row = dict(clip="a", label="smoke", smoke_start_s="10", smoke_end_s="20", notes="")
    times = [3.0, 15.0, 25.0]
    frames = [(t, None) for t in times]

    def fake_pipeline(*args):
        for t in times:
            yield dict(t=t, gate=False, region=None, actions=[{"type": "upload"}])

    monkeypatch.setattr(eval_clips, "pipeline", fake_pipeline)
    monkeypatch.setattr(heldout_eval, "find_clip", lambda clip: "fake.mp4")
    monkeypatch.setattr(heldout_eval, "clip_frames", lambda path, fps, tile: frames)

    class NoMotion:
        def update(self, t, rgb): pass
        def median(self): return 0.0

    class FakePipe:
        def __init__(self, *args):
            self.tracker = Mock(region=None)

        def step(self, t, rgb):
            return dict(t=t, gate=False, region=None, actions=[{"type": "upload"}])

    monkeypatch.setattr(heldout_eval, "CameraMotion", NoMotion)
    monkeypatch.setattr(heldout_eval, "Pipeline", FakePipe)
    ev = eval_clips.evaluate(row, frames, Params(), ArmParams(), 0)
    ho = heldout_eval.run_clip(row, 8, None)
    assert ev["detected"] is True and ho["detected"] is True
    assert ev["false"] == 2 and ho["false"] == 2
    assert ev["tts"] == 5.0 and ho["tts"] == 5.0
    assert heldout_eval.summarise([ho])["smoke_detected"] == "1/1"
    assert heldout_eval.summarise([ho])["smoke_false_alarms"] == 2
    assert heldout_eval.summarise([ho])["alarm_times_s"] == [15.0]


def test_heldout_windowed_miss_and_strict_eval_clips():
    row = dict(clip="a", label="smoke", smoke_start_s="10", smoke_end_s="20", notes="")
    verdict = eval_clips.classify_alarms(row, [5.0, 25.0], 30.0, require_window=False)
    assert verdict["detected"] is False and verdict["false_alarms"] == [5.0, 25.0]
    unwindowed = dict(clip="a", label="smoke", smoke_start_s="", smoke_end_s="", notes="")
    assert eval_clips.classify_alarms(unwindowed, [5.0], 30.0, require_window=False)["detected"] is True
    with pytest.raises(ValueError, match="requires smoke_start_s"):
        eval_clips.classify_alarms(unwindowed, [5.0], 30.0, require_window=True)
    bad_end = dict(clip="a", label="smoke", smoke_start_s="", smoke_end_s="10", notes="")
    with pytest.raises(ValueError, match="smoke_end_s requires smoke_start_s"):
        eval_clips.classify_alarms(bad_end, [5.0], 30.0, require_window=False)
    reversed_win = dict(clip="a", label="smoke", smoke_start_s="20", smoke_end_s="10", notes="")
    with pytest.raises(ValueError, match="before smoke_start_s"):
        eval_clips.classify_alarms(reversed_win, [15.0], 30.0, require_window=False)
