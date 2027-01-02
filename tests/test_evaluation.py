"""Guard reported benchmark counts and the association between alerts and reviewed frames."""
import csv
import json
from pathlib import Path
from unittest.mock import Mock

import pytest

from detector.config import ArmParams, Params
from tools import compare_trackers, eval_clips, heldout_eval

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


@pytest.mark.parametrize("tile, tracker, missed, false, rate", [
    (8, "single", {"furg/Car1", "furg/house5"}, 7, 11.8),
    (8, "multi", {"furg/house5"}, 15, 25.3),
    (8, "hybrid", {"furg/house5"}, 7, 11.8),
    (8, "plume", set(), 0, 0.0),
    (16, "single", {"furg/Car1", "furg/car2", "furg/house5"}, 5, 8.4),
    (16, "multi", {"furg/house5"}, 14, 23.6),
    (16, "hybrid", {"furg/house5"}, 5, 8.4),
    (16, "plume", set(), 0, 0.0),
])
def test_paired_public_results(tile, tracker, missed, false, rate):
    labels = eval_clips.read_labels(ROOT / "testdata" / "heldout_labels.csv")
    with (ROOT / "docs" / "regression" / "trackers.csv").open(newline="") as f:
        rows = list(csv.DictReader(f))
    assert len({r["sha256"] for r in rows}) == len(rows) == 32
    assert sum(int(r["samples"]) for r in rows) == 7141
    clips = [dict(clip=r["clip"], label=r["label"], seconds=float(r["seconds"]),
                  alarms=[float(t) for t in r[f"{tracker}{tile}_s"].split()]) for r in rows]
    heldout_eval.merge([dict(tile=tile, tracker=tracker, clips=clips)], labels)
    assert {r["clip"] for r in clips if r["label"] == "smoke" and not r["alarms"]} == missed
    assert sum(len(r["alarms"]) for r in clips if r["label"] != "smoke") == false
    summary = heldout_eval.summarise(clips)
    assert summary["clean_clips_alarmed"] == f"{false}/24"
    assert summary["false_alarms_per_hour"] == rate


def test_public_alert_locations_match_manifest_and_preserve_smoke_times():
    folder = ROOT / "docs" / "regression"
    with (folder / "locations.csv").open(newline="") as stream:
        locations = list(csv.DictReader(stream))
    with (folder / "trackers.csv").open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    rgb_changes = {"furg/Car1", "furg/car2", "furg/car3", "furg/house5"}
    seen = 0
    for tile in ("8", "16"):
        for row in rows:
            alerts = {}
            for mode in ("single", "multi", "hybrid", "plume"):
                items = [a for a in locations if (a["clip"], a["tile"], a["tracker"]) == (row["clip"], tile, mode)]
                seen += len(items)
                # Both files round the source time independently. For example
                # 16.34968 s gives 16.350 in one file and 16.3 in the other.
                times = [float(t) for t in row[f"{mode}{tile}_s"].split()]
                assert [float(a["seconds"]) for a in items] == pytest.approx(times, abs=0.0505)
                alerts[mode] = []
                for a in items:
                    box = tuple(int(a[k]) for k in ("left", "top", "right", "bottom"))
                    assert 0 <= box[0] < box[2] <= 1280 and 0 <= box[1] < box[3] <= 720
                    if mode == "plume":
                        assert a["evidence"] == ("plume" if row["clip"] in rgb_changes else "aligned")
                    else:
                        assert a["evidence"] == "scores"
                    alerts[mode].append((a["seconds"], box))
            if row["label"] == "smoke" and row["clip"] not in rgb_changes:
                assert alerts["hybrid"][0][0] == alerts["plume"][0][0]
                assert alerts["hybrid"][0][1] != alerts["plume"][0][1]
    assert seen == len(locations)


def test_reject_inconsistent_benchmark_chunks():
    labels = [{"clip": "a", "label": "smoke"}, {"clip": "b", "label": "other"}]
    a, b = ({"tile": 8, "clips": [r]} for r in labels)
    assert heldout_eval.merge([b, a], labels) == (8, labels)
    for parts in ([a], [a, a, b], [a, dict(b, tile=16)], [a, dict(b, clips=[dict(labels[1], label="smoke")])]):
        with pytest.raises(ValueError):
            heldout_eval.merge(parts, labels)


def test_heldout_rejects_mixed_tracker_chunks():
    labels = [dict(clip="a", label="smoke"), dict(clip="b", label="other")]
    parts = [dict(tile=8, tracker=mode, clips=[row])
             for mode, row in zip(("single", "multi"), labels)]
    with pytest.raises(ValueError, match="tracker"):
        heldout_eval.merge(parts, labels)
    with pytest.raises(ValueError, match="tracker"):
        heldout_eval.merge([dict(parts[0], tracker="hybrid"), parts[1]], labels)
    with pytest.raises(ValueError, match="tracker"):
        heldout_eval.merge([dict(parts[0], tracker="plume"), parts[1]], labels)


def test_compare_all_modes_replays_identical_scores_and_checks_prior_baselines():
    import numpy as np

    row = dict(clip="synthetic", label="smoke", single8_s="", multi8_s="6.0", hybrid8_s="6.0")
    samples = []
    for i in range(21):
        scores = np.zeros((45, 80), dtype=np.uint8)
        scores[2:18, 1:17] = 120
        scores[35-i//3:41, 52:58] = 110 if i % 2 else 245
        scores.setflags(write=False)
        samples.append((i / 3, (scores, False, 0, np.zeros((45, 80, 3), np.uint8))))
    result = compare_trackers.compare([(row, samples)], Params(), 8, 2)
    assert result["summary"]["single"]["missed"] == ["synthetic"]
    assert result["clips"][0]["multi"] == result["clips"][0]["hybrid"] == [6.0]
    boxes = result["clips"][0]["locations"]
    assert boxes["hybrid"][0]["evidence"] == "scores"
    assert boxes["plume"] == []  # The black preview gives no corroboration.
    with pytest.raises(ValueError, match="archived"):
        compare_trackers.compare([(dict(row, multi8_s=""), samples)], Params(), 8, 1)


def test_multi_region_override_must_be_explicit():
    assert eval_clips.split_params({})[1].MULTI_REGION is False
    assert eval_clips.split_params({"MULTI_REGION": 0})[1].MULTI_REGION is False
    assert eval_clips.split_params({"MULTI_REGION": 1})[1].MULTI_REGION is True
    assert eval_clips.split_params({"MULTI_REGION": "0.0"})[1].MULTI_REGION is False
    with pytest.raises(TypeError, match="MULTI_REGION"):
        ArmParams(MULTI_REGION="False")
    with pytest.raises(ValueError):
        eval_clips.split_params({"MULTI_REGION": 0.5})


@pytest.mark.parametrize("mode, flags", [("single", []), ("multi", ["--multi-region"]),
                                         ("hybrid", ["--hybrid"]), ("plume", ["--plume"])])
def test_public_cli_tags_tracker_and_passes_mode_to_each_clip(tmp_path, monkeypatch, mode, flags):
    calls = []

    def run_clip(row, tile, snapshots, *, multi_region, hybrid, plume, clips_dir):
        calls.append((row["clip"], tile, multi_region, hybrid, plume, clips_dir))
        return dict(clip=row["clip"], label=row["label"], alarms=[], seconds=10, tts=None)

    monkeypatch.setattr(heldout_eval, "run_clip", run_clip)
    out = tmp_path / "report.json"
    args = ["heldout_eval.py", "--tile", "16", "--only", "^furg/Car1$", "--clips", "cache", "--out", str(out)]
    monkeypatch.setattr("sys.argv", args + flags)
    heldout_eval.main()
    result = json.loads(out.read_text())
    assert result["tracker"] == mode
    assert "tts" not in result["clips"][0]
    assert (result["source"], result["split"]) == ("public", "regression")
    assert calls == [("furg/Car1", 16, mode == "multi", mode == "hybrid", mode == "plume", "cache")]


def test_merge_preserves_tracker_and_rejects_incompatible_inputs(tmp_path, monkeypatch):
    labels = tmp_path / "labels.csv"
    labels.write_text("clip,label,smoke_start_s,smoke_end_s,notes\na,other,,,\n")
    path, out = tmp_path / "part.json", tmp_path / "out.json"
    part = dict(source="custom", split="regression", tracker="multi", tile=16,
                clips=[dict(clip="a", label="other", alarms=[], seconds=1)])
    path.write_text(json.dumps(part))
    args = ["heldout_eval.py", "--labels", str(labels), "--merge", str(path), "--out", str(out)]
    monkeypatch.setattr("sys.argv", args)
    heldout_eval.main()
    result = json.loads(out.read_text())
    assert result["tile"] == 16 and result["tracker"] == "multi" and result["source"] == "custom"
    monkeypatch.setattr("sys.argv", args + ["--tile", "8"])
    with pytest.raises(SystemExit):
        heldout_eval.main()
    with pytest.raises(ValueError, match="dataset"):
        heldout_eval.merge([part, dict(part, source="fixed-camera", split="final")], [])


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
