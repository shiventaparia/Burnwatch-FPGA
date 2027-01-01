"""Tests for detector/regions.py: smoothing, components, tracking, candidate rules, ignore masks."""
import os
import sys

import numpy as np
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from detector.config import ArmParams  # noqa: E402
from detector.regions import RegionTracker  # noqa: E402

DT = 1 / 3   # ~3 fps, as on the ARM
GEOM = ArmParams(MIN_TURBULENCE=0)   # the geometric rules alone; test_turbulence covers the flicker rule


def frame(*boxes, value=200):
    """uint8 [45, 80] scores with `value` inside each (ty0, ty1, tx0, tx1) box, end-exclusive."""
    s = np.zeros((45, 80), np.uint8)
    for ty0, ty1, tx0, tx1 in boxes:
        s[ty0:ty1, tx0:tx1] = value
    return s


def run(tracker, frames, t0=0.0):
    t = t0
    for f in frames:
        tracker.update(f, False, t)
        t += DT
    return t - DT


def test_single_frame_spike_is_smoothed_away():
    tr = RegionTracker(t_flag=40)
    assert tr.update(frame((10, 14, 10, 14), value=90), False, 0.0) is None   # 0.4 * 90 = 36 < 40
    assert tr.update(frame(), False, DT) is None


def test_region_bbox_tiles_and_score():
    tr = RegionTracker(t_flag=40)
    r = tr.update(frame((10, 14, 20, 23)), False, 0.0)     # 0.4 * 200 = 80 >= 40
    assert r.tiles == 12 and r.bbox_tiles == (20, 10, 23, 14)
    assert r.bbox == [320, 160, 368, 224]                   # full-res pixels, multiples of 16
    assert r.score_mean == 200


def test_small_components_are_dropped_and_largest_kept():
    tr = RegionTracker(t_flag=40)
    assert tr.update(frame((5, 6, 5, 8)), False, 0.0) is None            # 3 tiles < MIN_TILES
    r = tr.update(frame((5, 6, 5, 8), (30, 33, 40, 44)), False, DT)       # the 3-tile blob and a 12-tile one
    assert r.bbox_tiles == (40, 30, 44, 33)


def test_gated_frame_changes_nothing():
    tr = RegionTracker(t_flag=40)
    r = tr.update(frame((10, 14, 20, 24)), False, 0.0)
    s = tr.s.copy()
    assert tr.update(frame(), True, DT) is r
    assert np.array_equal(tr.s, s) and len(r.history) == 1


def test_static_region_is_not_a_candidate():
    tr = RegionTracker(t_flag=40)
    run(tr, [frame((20, 25, 30, 35))] * 40)                 # 13 s, same blob
    assert tr.region is not None and tr.candidate() is None


def test_growing_region_becomes_candidate_only_after_persist():
    tr = RegionTracker(t_flag=40, cfg=GEOM)
    frames = [frame((20, 25, 30, 32 + i // 3)) for i in range(40)]      # widens by a tile a second
    t = 0.0
    for f in frames:
        tr.update(f, False, t)
        if t < ArmParams().PERSIST_S:
            assert tr.candidate() is None
        t += DT
    assert tr.candidate() is tr.region


def test_rising_top_edge_is_a_candidate():
    tr = RegionTracker(t_flag=40, cfg=ArmParams(GROW_FRAC=10, CENTROID_RISE=100, MIN_TURBULENCE=0))   # top edge only
    frames = [frame((30 - i // 4, 34 - i // 4, 30, 34)) for i in range(30)]        # same size, moving up
    run(tr, frames)
    assert tr.candidate() is not None


def test_moving_away_starts_a_new_region():
    tr = RegionTracker(t_flag=40)
    t = run(tr, [frame((20, 25, 30, 35))] * 25)
    first = tr.region
    tr.update(frame(), False, t + DT)                       # still smoothed above threshold for a frame or two
    for k in range(2, 6):
        tr.update(frame((5, 10, 60, 65)), False, t + k * DT)
    assert tr.region is not first and tr.region.first_t > first.first_t


def test_ignore_mask_expires():
    tr = RegionTracker(t_flag=40)
    m = np.zeros((45, 80), bool)
    m[10:20, 10:20] = True
    tr.ignore(m, until=5.0)
    assert tr.update(frame((12, 16, 12, 16)), False, 0.0) is None
    assert tr.update(frame((12, 16, 12, 16)), False, 5.0) is not None


def test_turbulence_separates_flicker_from_a_steady_blob():
    """Same growing blob twice: steady scores (a reset ghost, a standing person) vs flickering ones (smoke)."""
    rng = np.random.default_rng(0)
    steady, smoke = RegionTracker(t_flag=40), RegionTracker(t_flag=40)
    for i in range(40):
        f = frame((20, 25, 30, 32 + i // 3))
        steady.update(f, False, i * DT)
        flick = np.where(f > 0, rng.integers(120, 256, f.shape), 0).astype(np.uint8)
        smoke.update(flick, False, i * DT)
    assert steady.candidate() is None
    assert smoke.candidate() is not None and smoke.region.turbulence >= ArmParams().MIN_TURBULENCE


def test_long_running_region_keeps_only_the_detection_window():
    tracker = RegionTracker()
    scores = np.full((45, 80), 180, dtype=np.uint8)
    for second in range(90):
        region = tracker.update(scores, False, second)
    assert region.first_t == 0
    assert len(region.history) == 7
    assert region.history[0][0] == 83
    assert tracker.candidate() is None


def test_travelling_flicker_cannot_borrow_persistence_from_previous_positions():
    original = RegionTracker(cfg=ArmParams(MIN_ACTIVE_FRAC=0))
    guarded = RegionTracker()
    for i in range(21):
        image = frame((35-i, 41-i, 30, 36))
        image[image > 0] = 255 if i % 2 else 80
        for tracker in (original, guarded):
            tracker.update(image, False, i * DT)
    assert original.candidate() is not None
    assert guarded.candidate() is None


def test_flickering_source_can_spread_without_losing_its_anchor():
    tracker = RegionTracker()
    for i in range(21):
        image = frame((35-i, 41, 30, 36))
        image[image > 0] = 255 if i % 2 else 80
        tracker.update(image, False, i * DT)
    assert tracker.candidate() is not None


def test_periodic_larger_distractor_steals_only_the_default_track():
    single = RegionTracker()
    tracker = RegionTracker(cfg=ArmParams(MULTI_REGION=True))
    candidate = None
    for i in range(24):
        smoke_box = (35 - i // 2, 41, 30, 36)
        boxes = [smoke_box]
        if i % 9 == 0 and i > 0:
            boxes.append((2, 12, 2, 12))  # 100-tile unrelated static blob every 3 s
        image = frame(*boxes)
        # Keep the smoke flickering while the distractor stays steady.
        smoke_slice = image[smoke_box[0]:smoke_box[1], smoke_box[2]:smoke_box[3]]
        smoke_slice[:] = 255 if i % 2 else 80
        single.update(image, False, i * DT)
        assert len(single.regions) <= 1
        assert single.candidate() is None
        tracker.update(image, False, i * DT)
        if i == 9:
            assert single.region.bbox_tiles == (2, 2, 12, 12)
            assert len(tracker.regions) == 2
        hit = tracker.candidate()
        if hit is not None:
            candidate = hit
    assert candidate is not None
    assert abs(candidate.first_t - DT) < 1e-9  # frame 0 raw=80 smooths to 32 < T_FLAG
    assert candidate.bbox_tiles[0] == 30 and candidate.bbox_tiles[2] == 36


def test_default_tie_follows_first_label_even_when_later_label_has_history():
    tracker = RegionTracker(cfg=ArmParams(SMOOTH=1))
    first = (2, 6, 2, 6)
    second = (20, 24, 20, 24)
    tracker.update(frame(second), False, 0)
    region = tracker.update(frame(first, second), False, 1)
    assert region.bbox_tiles == (2, 2, 6, 6)
    assert region.first_t == 1
    assert tracker.regions == [region]


@pytest.mark.parametrize("mode", ["MULTI_REGION", "HYBRID"])
def test_multi_region_gate_and_drop_preserve_then_clear_all_tracks(mode):
    tracker = RegionTracker(cfg=ArmParams(**{mode: True}))
    primary = tracker.update(frame((2, 6, 2, 6), (15, 20, 15, 20)), False, 0)
    assert tracker.update(frame(), True, 1) is primary
    assert len(tracker.regions) == 2
    tracker.break_track()
    assert tracker.regions == [] and tracker.region is None
    assert tracker.candidate() is None


@pytest.mark.parametrize("mode", ["MULTI_REGION", "HYBRID"])
def test_multi_region_split_and_merge_assign_each_history_once(mode):
    tracker = RegionTracker(cfg=ArmParams(SMOOTH=1, **{mode: True}))
    whole = (5, 10, 2, 14)
    left, right = (5, 10, 2, 5), (5, 10, 8, 14)
    parent = tracker.update(frame(whole), False, 0)
    tracker.update(frame(left, right), False, 1)
    assert len(tracker.regions) == 2
    assert parent.bbox_tiles == (8, 5, 14, 10)
    child, = [r for r in tracker.regions if r is not parent]
    assert child.first_t == 1
    assert tracker.update(frame(whole), False, 2) is parent
    assert tracker.regions == [parent] and len(parent.history) == 3


def test_default_filters_ignored_tiles_before_picking_largest():
    tracker = RegionTracker(cfg=ArmParams(SMOOTH=1))
    large, small = (1, 12, 1, 12), (20, 24, 20, 24)
    tracker.ignore(frame(large), until=2)
    assert tracker.update(frame(large, small), False, 1).bbox_tiles == (20, 20, 24, 24)
    assert tracker.update(frame(large, small), False, 2).first_t == 2
