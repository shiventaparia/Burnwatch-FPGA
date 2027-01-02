"""Generated RGB scenes with known source and cloud locations. No public videos."""
import json

import cv2
import numpy as np
import pytest

import burnwatch
from tools import compare_trackers
from detector.config import ArmParams, Params
from detector.golden import TileEngine
from detector.pipeline import Pipeline, engine_input
from detector.plume import preview
from detector.regions import RegionTracker
from tools.eval_clips import split_params


def scene(i, kind="cloud", x=35):
    """A changing warm patch below a faint travelling grey wave at a fixed site."""
    rgb = np.full((45, 80, 3), 128, np.uint8)
    if i < 0:
        return rgb
    r, c = np.indices((10, 10))
    intensity = 128 + np.rint(10 * np.sin((r + i) * 0.9 + c * 0.4))
    if kind == "uniform":
        intensity.fill(120 + 16 * (i % 2))
    elif kind == "translation":
        intensity = np.where((c >= i-8) & (c < i-3), 100, 128)
    elif kind == "late" and i < 11:
        intensity.fill(128)
    elif kind == "global":
        rgb.fill(120 + 16 * (i % 2))
        intensity.fill(rgb[0, 0, 0])
    elif kind == "source_only":
        intensity.fill(128)
    left = x + 16 if kind == "unrelated" else x
    rgb[12:22, left:left+10] = intensity[..., None]
    if kind == "colour":
        rgb[12:22, left:left+10, 0] = 255
    if kind != "no_source":
        phase = 0 if kind == "sign" else i % 2
        rgb[24:32, x+1:x+7+phase] = (245, 100 + 80*phase, 30)
    return rgb


def update(tracker, i, kind="cloud", gate=False, x=35):
    tracker.update(np.zeros((45, 80), np.uint8), gate, i / 3, scene(i, kind, x))
    return tracker.candidate()


@pytest.mark.parametrize("x", [0, 35, 70])
def test_anchored_cloud_has_its_own_box_even_with_no_flagged_tiles(x):
    tracker = RegionTracker(cfg=ArmParams(PLUME=True))
    for i in range(18):
        assert update(tracker, i, x=x) is None
    cloud = update(tracker, 18, x=x)
    assert cloud.bbox_tiles == (x, 12, x+10, 22)
    assert cloud.evidence == "plume" and cloud.score_mean == 0
    assert tracker.candidate() is cloud
    assert not tracker.regions  # RGB evidence never mutates the score tracks
    assert update(tracker, 19, "no_source", x=x) is None


@pytest.mark.parametrize("kind", ["no_source", "source_only", "sign", "translation", "uniform",
                                  "global", "late", "unrelated", "colour"])
def test_source_or_motion_alone_is_insufficient(kind):
    tracker = RegionTracker(cfg=ArmParams(PLUME=True))
    for i in range(22):
        assert update(tracker, i, kind) is None


@pytest.mark.parametrize("reason", ["gate", "dropped", "gap"])
def test_incomplete_rgb_window_cannot_survive_discontinuity(reason):
    tracker = RegionTracker(cfg=ArmParams(PLUME=True))
    for i in range(18):
        assert update(tracker, i) is None
    if reason == "gate":
        assert update(tracker, 18, gate=True) is None
    if reason == "dropped":
        tracker.break_track()
    start = 23 if reason == "gap" else 19
    for i in range(start, start+18):
        assert update(tracker, i) is None
    assert update(tracker, start+18).evidence == "plume"


def test_ignored_cloud_cannot_immediately_retrigger():
    tracker = RegionTracker(cfg=ArmParams(PLUME=True))
    for i in range(19):
        cloud = update(tracker, i)
    tracker.ignore(cloud.mask, 10)
    for i in range(19, 31):
        assert update(tracker, i) is None
    for i in range(31, 49):
        cloud = update(tracker, i)
    assert cloud is not None


def test_modes_and_preview_are_explicit():
    assert split_params({"PLUME": "1"})[1].tracker == "plume"
    for mode in ("MULTI_REGION", "HYBRID"):
        with pytest.raises(ValueError):
            ArmParams(PLUME=True, **{mode: True})
    with pytest.raises(TypeError):
        ArmParams(PLUME=1)
    with pytest.raises(ValueError, match="preview"):
        RegionTracker(cfg=ArmParams(PLUME=True)).update(np.zeros((45, 80)), False, 0)
    rgb = np.random.default_rng(10).integers(0, 256, (720, 1280, 3), dtype=np.uint8)
    assert np.array_equal(preview(rgb), preview(engine_input(rgb, 8)))


@pytest.mark.parametrize("tile", [8, 16])
def test_synthetic_onset_delay_and_alert_box(tile):
    p = Params()
    pipe = Pipeline(TileEngine(p, tile), p, ArmParams(PLUME=True), "eval", 1000)
    hits = []
    for i in range(25):
        rgb = cv2.resize(scene(i-5), (80*tile, 45*tile), interpolation=cv2.INTER_NEAREST)
        result = pipe.step(i / 3, rgb)
        if any(a["type"] == "upload" for a in result["actions"]):
            hits.append((i, result["region"].bbox, result["region"].evidence))
    assert hits == [(23, [560, 192, 720, 352], "plume")]  # 18 samples after onset, 6 seconds


def test_video_cli_records_plume_evidence_and_coordinates(monkeypatch, tmp_path):
    clip = tmp_path / "faint.avi"
    writer = cv2.VideoWriter(str(clip), cv2.VideoWriter_fourcc(*"MJPG"), 3, (1280, 720))
    try:
        assert writer.isOpened()
        for i in range(25):
            rgb = cv2.resize(scene(i-5), (1280, 720), interpolation=cv2.INTER_NEAREST)
            writer.write(cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR))
    finally:
        writer.release()
    monkeypatch.setattr("sys.argv", ["burnwatch.py", "--plume", "--video", str(clip),
                                     "--output", str(tmp_path)])
    burnwatch.main()
    record = json.loads(next(tmp_path.glob("*/events.jsonl")).read_text())
    assert record["tracker"] == record["evidence"] == "plume"
    assert record["bbox_pixels"] == [560, 192, 720, 352]
    assert record["elapsed_s"] == 7.667

    # Replay independently decoded inputs. Only the RGB path can see
    # this low-contrast patch against an initially mid-grey background.
    params = Params()
    samples = compare_trackers.score_clip(clip, params)
    for tile in (8, 16):
        row = {"clip": "faint", "label": "smoke", f"single{tile}_s": "",
               f"multi{tile}_s": "", f"hybrid{tile}_s": ""}
        result = compare_trackers.compare([(row, samples[tile])], params, tile, 1)
        assert result["clips"][0]["locations"]["plume"] == [
            dict(t=record["elapsed_s"], bbox=record["bbox_pixels"], evidence="plume")]
