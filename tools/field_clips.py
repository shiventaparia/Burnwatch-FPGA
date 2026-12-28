"""Record silent fixed-camera clips and keep tuning and final sessions separate."""
import argparse
import csv
from dataclasses import asdict
import hashlib
import json
import math
from pathlib import Path
import re
import sys
import time
from uuid import uuid4

import cv2

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from detector.config import ArmParams, IMG_W, IMG_H, Params  # noqa: E402
from detector.pipeline import FPS, Sampler  # noqa: E402
from tools.camfeed import letterbox  # noqa: E402
from tools.contracts import LABEL_COLUMNS, LABELS  # noqa: E402
from tools.eval_clips import clip_frames, evaluate, read_labels, split_params, summary  # noqa: E402

SPLITS = ("tune", "regression", "final")


def record_video(path, camera, seconds):
    """Sample at detector cadence. Discard interrupted captures instead of compressing gaps."""
    cap = cv2.VideoCapture(camera)
    out = None
    try:
        if not cap.isOpened():
            raise OSError("Cannot open camera")
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, IMG_W)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, IMG_H)
        out = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), FPS, (IMG_W, IMG_H))
        if not out.isOpened():
            raise OSError("Cannot open MJPEG video writer")
        sampler, count, start = Sampler(), 0, None
        while count < round(seconds * FPS):
            ok, bgr = cap.read()
            if not ok:
                raise OSError("Camera stopped delivering frames")
            now = time.monotonic()
            if start is None:
                start = now
            elapsed = now - start
            if elapsed >= (count + 1) / FPS:
                raise OSError("Missed a sample. Check the camera and record again.")
            if sampler.due(elapsed):
                out.write(letterbox(bgr))
                count += 1
    finally:
        cap.release()
        if out is not None:
            out.release()


def verify_recording(path, seconds):
    """VideoWriter can silently drop writes, so decode the file before accepting it."""
    video = cv2.VideoCapture(str(path))
    try:
        if not video.isOpened() or not math.isclose(video.get(cv2.CAP_PROP_FPS), FPS):
            raise OSError("Cannot verify recording at the expected frame rate")
        for _ in range(round(seconds * FPS)):
            ok, frame = video.read()
            if not ok or frame.shape != (IMG_H, IMG_W, 3):
                raise OSError("Incomplete recording. Check the camera and free disk space.")
        if video.grab():
            raise OSError("Unexpected extra frames in recording")
    finally:
        video.release()


def record(root, args):
    if not re.fullmatch(r"[A-Za-z0-9_-]+", args.session) or args.seconds <= 0:
        raise ValueError("Use a simple session name and a positive duration")
    if args.label == "smoke":
        if args.onset is not None and not 0 <= args.onset < args.seconds:
            raise ValueError("Supply the observed smoke onset in seconds within the recording")
    elif args.onset is not None:
        raise ValueError("Only smoke clips have an onset")
    folder = root / args.split
    if (root / "final" / "report.json").exists():
        raise ValueError("Completed dataset. Use a new root for a new experiment.")
    if any((root / other / args.session).exists() for other in SPLITS if other != args.split):
        raise ValueError("Use a different recording session for each split")
    clip = f"{args.session}/{uuid4().hex}"
    path = folder / (clip + ".avi")
    path.parent.mkdir(exist_ok=True, parents=True)
    temp = path.with_suffix(".part.avi")
    try:
        print(f"Recording {args.seconds}s without audio on camera {args.camera}", flush=True)
        record_video(temp, args.camera, args.seconds)
        verify_recording(temp, args.seconds)
        temp.replace(path)
    finally:
        if temp.exists():
            temp.unlink()
    with (folder / "labels.csv").open("a", encoding="utf8", newline="") as f:
        writer = csv.writer(f)
        if f.tell() == 0:
            writer.writerow(LABEL_COLUMNS)
        writer.writerow([clip, args.label, args.onset, "", "fixed camera / " + args.split])
    print(path)


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def inventory(folder):
    rows = read_labels(folder / "labels.csv")
    if not rows:
        raise ValueError("No labelled clips")
    files = {}
    for row in rows:
        name = row["clip"]
        start, end = row["smoke_start_s"], row["smoke_end_s"]
        if row["label"] == "smoke":
            if not start or not 0 <= float(start) < math.inf:
                raise ValueError(f"{name}: enter a valid smoke onset in labels.csv before scoring")
            if end and not float(start) <= float(end) < math.inf:
                raise ValueError(f"{name}: invalid smoke end time")
        elif start or end:
            raise ValueError(f"{name}: only smoke clips can have smoke times")
        if not re.fullmatch(r"[A-Za-z0-9_-]+/[A-Za-z0-9_-]+", name):
            raise ValueError("Expected session/name in labels.csv")
        path = folder / (name + ".avi")
        if folder.resolve() not in path.resolve().parents:
            raise ValueError("Clip is outside the selected split")
        sha = digest(path)
        if sha in files:
            raise ValueError("Duplicate video within the same split")
        files[sha] = name
    return rows, files


def source_digest():
    """Identify the exact detector and evaluation code, including local edits."""
    repo = Path(__file__).resolve().parents[1]
    paths = sorted((repo / "detector").glob("*.py"))
    paths += [repo / "tools" / name for name in ("eval_clips.py", "camfeed.py", "field_clips.py")]
    h = hashlib.sha256()
    for path in paths:
        h.update(path.name.encode("utf8") + b"\0")
        h.update(path.read_text(encoding="utf8").encode("utf8") + b"\0")
    return h.hexdigest()


def score(root, split, overrides=None):
    """Tuning never opens final labels or media. Later stages reuse the saved settings."""
    folder = root / split
    report = folder / "report.json"
    if (root / "final" / "report.json").exists():
        raise ValueError("Final results already exist. Use a new root for a new experiment.")
    code = source_digest()
    if split == "tune":
        params, arm = split_params(overrides or {})
    else:
        if overrides:
            raise ValueError("Only tune accepts overrides")
        tuned = json.loads((root / "tune" / "report.json").read_text(encoding="utf8"))
        if tuned.get("source_sha256") != code:
            raise ValueError("Detector or evaluation code changed. Refresh the tuning report first.")
        params, arm = Params(**tuned["params"]), ArmParams(**tuned["arm"])
        tune_rows, files = inventory(root / "tune")
        if files != tuned["sha256"] or tune_rows != tuned["labels"]:
            raise ValueError("Tuning data changed. Refresh the tuning report first.")

    rows, files = inventory(folder)
    sessions = {name.split("/")[0].casefold() for name in files.values()}
    for earlier in SPLITS[:SPLITS.index(split)]:
        if earlier == "regression" and not (root / earlier / "labels.csv").exists():
            continue
        previous = tuned["sha256"] if earlier == "tune" else inventory(root / earlier)[1]
        if files.keys() & previous.keys():
            raise ValueError(f"Duplicate video from {earlier}")
        if sessions & {name.split("/")[0].casefold() for name in previous.values()}:
            raise ValueError(f"Recording session overlaps {earlier}")
    if split == "final" and len({r["label"] == "smoke" for r in rows}) != 2:
        raise ValueError("Final validation requires both smoke and non-smoke footage")

    data = dict(source="fixed-camera", split=split, source_sha256=code, params=asdict(params), arm=asdict(arm),
                sha256=files, labels=rows, summary={}, clips={})
    for tile in (8, 16):
        results = []
        for row in rows:
            path = folder / (row["clip"] + ".avi")
            frames = clip_frames(str(path), FPS, tile)
            result = evaluate(row, frames, params, arm, tile=tile)
            if result["window"] and result["window"][0] > result["length"]:
                raise ValueError(f"{row['clip']}: smoke starts after the last sample")
            results.append(result)
        data["summary"][str(tile)] = summary(results)
        data["clips"][str(tile)] = results
    encoded = json.dumps(data, indent=2, allow_nan=False)
    with report.open("x" if split == "final" else "w", encoding="utf8") as f:
        f.write(encoded + "\n")
    return data["summary"]


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", type=Path, default=Path.home() / ".burnwatch" / "field")
    commands = ap.add_subparsers(dest="command", required=True)
    rec = commands.add_parser("record")
    rec.add_argument("--split", choices=SPLITS, required=True)
    rec.add_argument("--session", required=True)
    rec.add_argument("--camera", type=int, default=0)
    rec.add_argument("--seconds", type=int, default=30)
    rec.add_argument("--label", choices=LABELS, required=True)
    rec.add_argument("--onset", type=float)
    tune = commands.add_parser("tune")
    tune.add_argument("--set", nargs="+", default=[], metavar="NAME=VALUE")
    commands.add_parser("regression")
    commands.add_parser("final")
    args = ap.parse_args()
    try:
        if args.command == "record":
            record(args.root, args)
        else:
            overrides = dict(s.split("=", 1) for s in getattr(args, "set", []))
            print(json.dumps(score(args.root, args.command, overrides), indent=2))
    except (ValueError, OSError) as exc:
        ap.error(str(exc))


if __name__ == "__main__":
    main()
