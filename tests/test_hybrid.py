"""Synthetic score maps exercise the hybrid without using any public videos."""
import numpy as np
import pytest

from detector.config import ArmParams
from detector.regions import RegionTracker
from tools.eval_clips import split_params


def scene(i, *, flicker=True, hidden=False):
    scores = np.zeros((45, 80), dtype=np.uint8)
    # Large unrelated object, moving horizontally and staying larger throughout.
    x = (2 * i) % 25
    scores[1:16, x:x+16] = 145
    if not hidden:
        top = max(22, 35 - i // 3)
        scores[top:41, 52:58] = 245 if flicker and i % 2 else 105
    return scores


def feed(tracker, image, i):
    tracker.update(image, False, i / 3)
    hit = tracker.candidate()
    assert tracker.candidate() is hit  # repeated diagnostics must never advance evidence
    return hit


def test_smaller_source_survives_motion_and_short_occlusion():
    single = RegionTracker()
    hybrid = RegionTracker(cfg=ArmParams(HYBRID=True))
    hits = []
    for i in range(26):
        scores = scene(i, hidden=i == 11)
        assert feed(single, scores, i) is None
        hit = feed(hybrid, scores, i)
        if hit:
            assert hit.bbox_tiles[0] == 52 and hit.first_t == 0
            hits.append(i)
    assert hits and hits[0] == 18


@pytest.mark.parametrize("gap", ["drop", "occlusion"])
def test_lost_source_must_earn_persistence_again(gap):
    tracker = RegionTracker(cfg=ArmParams(HYBRID=True))
    for i in range(17):
        assert feed(tracker, scene(i), i) is None
    if gap == "drop":
        tracker.break_track()
    else:
        for i in range(17, 22):
            assert feed(tracker, scene(i, hidden=True), i) is None
    for i in range(22, 40):
        assert feed(tracker, scene(i), i) is None
    assert feed(tracker, scene(40), 40) is not None


def test_late_flicker_cannot_borrow_static_history():
    multi = RegionTracker(cfg=ArmParams(MULTI_REGION=True))
    hybrid = RegionTracker(cfg=ArmParams(HYBRID=True))
    for i in range(21):
        scores = scene(i, flicker=i >= 12)
        old = feed(multi, scores, i)
        assert feed(hybrid, scores, i) is None
    assert old is not None and old.bbox_tiles[0] == 52


def test_separate_flickering_pixels_cannot_pool_support():
    hybrid = RegionTracker(cfg=ArmParams(HYBRID=True, SMOOTH=1))
    multi = RegionTracker(cfg=ArmParams(MULTI_REGION=True, SMOOTH=1))
    for i in range(20):
        scores = scene(i, hidden=True)
        top = 34 - i // 6
        scores[top:40, 52:57] = 110
        scores[34:40:2, 52:57:2] = 255 if i % 2 else 50
        assert feed(hybrid, scores, i) is None
        old = feed(multi, scores, i)
    assert old is not None


def test_hybrid_override_is_explicit():
    assert split_params({"HYBRID": "1"})[1].tracker == "hybrid"
    with pytest.raises(ValueError):
        split_params({"HYBRID": 0.5})
    with pytest.raises(ValueError):
        ArmParams(HYBRID=True, MULTI_REGION=True)
    with pytest.raises(TypeError):
        ArmParams(HYBRID="False")


def test_single_endpoint_jump_cannot_manufacture_growth():
    tracker = RegionTracker(cfg=ArmParams(HYBRID=True, SMOOTH=1))
    for i in range(19):
        scores = np.zeros((45, 80), dtype=np.uint8)
        scores[10:20, 12:26 if i == 18 else 20] = 245 if i % 2 else 105
        assert feed(tracker, scores, i) is None


@pytest.mark.parametrize("rigid", [False, True])
@pytest.mark.parametrize("distractor", [False, True])
def test_centroid_rise_alone_cannot_turn_translation_or_shrinkage_into_smoke(rigid, distractor):
    hybrid = RegionTracker(cfg=ArmParams(HYBRID=True))
    multi = RegionTracker(cfg=ArmParams(MULTI_REGION=True))
    previous_alert = False
    for i in range(26):
        scores = np.zeros((45, 80), dtype=np.uint8)
        top = 15 - i // 4 if rigid else 15
        scores[top:34-i//4, 50:56] = 105 if i % 2 else 245
        if distractor:
            scores[10:30, 5:20] = 170
        previous_alert |= feed(multi, scores, i) is not None
        assert feed(hybrid, scores, i) is None
    assert previous_alert


def test_gated_interval_cannot_supply_observations_for_an_entire_half():
    tracker = RegionTracker(cfg=ArmParams(HYBRID=True))
    feed(tracker, scene(0), 0)
    for i in range(1, 14):
        tracker.update(scene(i), True, i / 3)
    for i in range(14, 19):
        assert feed(tracker, scene(i), i) is None
