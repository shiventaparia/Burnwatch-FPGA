"""Exercise acquisition with a camera double only. No device or field data is accessed."""
import csv
import json
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

from tools import field_clips as field


def row(root, split, name, payload, label="empty"):
    folder = root / split
    path = folder / (name + ".avi")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    with (folder / "labels.csv").open("a", newline="", encoding="utf8") as stream:
        writer = csv.writer(stream)
        if stream.tell() == 0:
            writer.writerow(field.LABEL_COLUMNS)
        writer.writerow([name, label, "0" if label == "smoke" else "", "", "test"])


def test_recorder_samples_cam_and_closes_it_without_audio(monkeypatch, tmp_path):
    camera = Mock()
    camera.read.return_value = True, np.full((180, 320, 3), 42, np.uint8)
    open_file = field.cv2.VideoCapture
    monkeypatch.setattr(field.cv2, "VideoCapture", lambda src: camera if src == 0 else open_file(src))
    clock = iter([2, 2.2, 2.4, 2.7])
    monkeypatch.setattr(field, "time", SimpleNamespace(monotonic=lambda: next(clock)))
    args = SimpleNamespace(session="desk", camera=0, split="tune", label="empty", onset=None, seconds=1)
    field.record(tmp_path, args)
    camera.release.assert_called_once()
    monkeypatch.undo()
    rows, files = field.inventory(tmp_path / "tune")
    assert len(files) == 1 and rows[0]["label"] == "empty"
    path = tmp_path / "tune" / (rows[0]["clip"] + ".avi")
    assert len(list(field.clip_frames(str(path), field.FPS))) == 3
    args.split = "final"
    with pytest.raises(ValueError, match="different recording session"):
        field.record(tmp_path, args)


def test_incomplete_file_never_enters_manifest(monkeypatch, tmp_path):
    def truncated(path, camera, seconds):
        writer = field.cv2.VideoWriter(str(path), field.cv2.VideoWriter_fourcc(*"MJPG"),
                                       field.FPS, (field.IMG_W, field.IMG_H))
        writer.write(np.zeros((field.IMG_H, field.IMG_W, 3), np.uint8))
        writer.release()

    monkeypatch.setattr(field, "record_video", truncated)
    args = SimpleNamespace(session="day1", camera=0, split="tune", label="smoke", onset=None, seconds=1)
    with pytest.raises(OSError, match="Incomplete recording"):
        field.record(tmp_path, args)
    assert not list(tmp_path.rglob("*.avi")) and not list(tmp_path.rglob("labels.csv"))


def test_partial_capture_never_enters_manifest(monkeypatch, tmp_path):
    camera = Mock()
    camera.read.return_value = False, None
    monkeypatch.setattr(field.cv2, "VideoCapture", lambda index: camera)
    args = SimpleNamespace(session="desk", camera=0, split="regression", label="smoke", onset=1, seconds=5)
    with pytest.raises(OSError, match="stopped"):
        field.record(tmp_path, args)
    camera.release.assert_called_once()
    assert not list(tmp_path.rglob("*.avi")) and not list(tmp_path.rglob("labels.csv"))


@pytest.fixture
def prepared(tmp_path, monkeypatch):
    row(tmp_path, "tune", "day1/clear", b"first")
    row(tmp_path, "tune", "day1/plume", b"second", "smoke")
    # Deliberately unusable held-out file. Tuning must not try to read it.
    (tmp_path / "final").mkdir()
    (tmp_path / "final" / "labels.csv").write_bytes(b"\xff")
    def frames(path, fps, tile):
        yield 0, np.full((45*tile, 80*tile, 3), 50, np.uint8)
    monkeypatch.setattr(field, "clip_frames", frames)
    field.score(tmp_path, "tune", {"MIN_TILES": "7"})
    (tmp_path / "final" / "labels.csv").unlink()
    return tmp_path


@pytest.mark.parametrize("name, data, message", [
    ("day2/copy", b"first", "Duplicate video"), ("day1/new", b"new", "overlaps")])
def test_separate_sessions_and_no_identical_video(prepared, name, data, message):
    row(prepared, "final", name, data)
    with pytest.raises(ValueError, match=message):
        field.score(prepared, "final")
    assert not (prepared / "final" / "report.json").exists()


@pytest.mark.parametrize("mode", ["MULTI_REGION", "HYBRID", "PLUME"])
def test_final_is_one_pass_in_both_modes_with_saved_settings(prepared, mode):
    field.score(prepared, "tune", {"MIN_TILES": "7", mode: "1"})
    row(prepared, "final", "day2/clear", b"third")
    with pytest.raises(ValueError, match="both smoke and non-smoke"):
        field.score(prepared, "final")
    row(prepared, "final", "day2/smoke", b"fourth", "smoke")
    with pytest.raises(ValueError, match="Only tune"):
        field.score(prepared, "final", {"MIN_TILES": "4"})
    assert set(field.score(prepared, "final")) == {"8", "16"}
    report = json.loads((prepared / "final" / "report.json").read_text())
    assert report["split"] == "final" and report["arm"]["MIN_TILES"] == 7
    assert report["arm"][mode] is True
    with pytest.raises(ValueError, match="already exist"):
        field.score(prepared, "final")


def test_regression_does_not_read_final_and_cannot_be_reused(prepared):
    row(prepared, "regression", "day2/moving", b"motion")
    field.score(prepared, "regression")
    row(prepared, "final", "day3/duplicate", b"motion")
    with pytest.raises(ValueError, match="Duplicate video from regression"):
        field.score(prepared, "final")


def test_changed_tuning_manifest_invalidates_settings(prepared):
    row(prepared, "tune", "day1/more", b"new recording")
    with pytest.raises(ValueError, match="Tuning data changed"):
        field.score(prepared, "final")


def test_changed_detector_blocks_final_before_opening_it(prepared, monkeypatch):
    monkeypatch.setattr(field, "source_digest", lambda: "changed")
    with pytest.raises(ValueError, match="code changed"):
        field.score(prepared, "final")


@pytest.mark.parametrize("start, message", [("", "valid smoke onset"), ("1", "after the last sample")])
def test_unlabelled_or_out_of_range_onset_is_not_a_miss(prepared, start, message):
    labels = prepared / "tune" / "labels.csv"
    labels.write_text(labels.read_text().replace("smoke,0,", f"smoke,{start},"))
    with pytest.raises(ValueError, match=message):
        field.score(prepared, "tune")
