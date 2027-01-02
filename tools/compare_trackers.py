"""Compare the four ARM trackers on identical public video samples and tile scores.

    python tools/compare_trackers.py --out runs/trackers.json

Scoring and preview preparation are shared. Each mode runs its own tracker and state machine.
No cloud verdicts are injected, so scoring never depends on the alert history.
"""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import statistics
import sys
import time

import cv2

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from detector.config import ArmParams, Params  # noqa: E402
from detector.golden import TileEngine  # noqa: E402
from detector.plume import preview  # noqa: E402
from detector.pipeline import FPS, Pipeline, engine_input  # noqa: E402
from tools.eval_clips import CLIPS, EPOCH, clip_frames, find_clip, read_labels  # noqa: E402
from tools.heldout_eval import PUBLIC_LABELS, summarise  # noqa: E402

MODES = (ArmParams(), ArmParams(MULTI_REGION=True), ArmParams(HYBRID=True), ArmParams(PLUME=True))
MANIFEST = ROOT / "docs" / "regression" / "trackers.csv"


def score_clip(path, params):
    """One fixed-cadence decode, separate golden models for the two input sizes."""
    engines = {tile: TileEngine(params, tile) for tile in (8, 16)}
    samples = {tile: [] for tile in engines}
    for i, (t, rgb) in enumerate(clip_frames(str(path), FPS, 16)):
        tiles = preview(rgb)
        for tile, engine in engines.items():
            scores = engine.step(engine_input(rgb, tile), i % params.UPDATE_EVERY_ARM == 0)
            samples[tile].append((t, (*scores, tiles)))
    return samples


class ReplayScores:
    """Pipeline adapter for frames that have already passed through the scorer."""

    def reset(self):
        raise RuntimeError("A verdict requested rebaselining. Precomputed scores cannot be reused.")


def replay(data, params, arm):
    clips = []
    for row, samples in data:
        pipe = Pipeline(ReplayScores(), params, arm, "eval", EPOCH)
        alarms, locations = [], []
        for t, scores in samples:
            frame = pipe.step_scored(t, *scores)
            if any(action["type"] == "upload" for action in frame["actions"]):
                alarms.append(round(t, 1))
                region = frame["region"]
                locations.append(dict(t=round(t, 3), bbox=region.bbox, evidence=region.evidence))
        clips.append(dict(clip=row["clip"], label=row["label"], seconds=round(samples[-1][0], 1),
                          alarms=alarms, locations=locations))
    return clips


def compare(data, params, tile, repeats):
    """Measure process CPU over a complete pass, rotating which mode runs first."""
    count = sum(len(samples) for _, samples in data)
    timings = {arm.tracker: [] for arm in MODES}
    results = {}
    for i in range(repeats):
        start = i % len(MODES)
        for arm in MODES[start:] + MODES[:start]:
            mode = arm.tracker
            before = time.process_time_ns()
            clips = replay(data, params, arm)
            timings[mode].append((time.process_time_ns() - before) / count / 1e6)
            if mode in results and clips != results[mode]:
                raise ValueError("Different decisions on identical samples")
            results[mode] = clips
    summary = {}
    for mode, clips in results.items():
        if mode != "plume":
            for (row, _), clip in zip(data, clips):
                expected = [float(t) for t in row[f"{mode}{tile}_s"].split()]
                if expected != clip["alarms"]:
                    raise ValueError(f"{row['clip']}: {mode} {tile} differs from the archived run")
        summary[mode] = dict(summarise(clips),
                             missed=[c["clip"] for c in clips if c["label"] == "smoke" and not c["alarms"]],
                             false_alarms=sum(len(c["alarms"]) for c in clips if c["label"] != "smoke"),
                             cpu_ms_per_sample=round(statistics.median(timings[mode]), 4))
    rows = [dict(clip=row["clip"], label=row["label"],
                 locations={mode: clips[i]["locations"] for mode, clips in results.items()},
                 **{mode: clips[i]["alarms"] for mode, clips in results.items()})
            for i, (row, _) in enumerate(data)]
    return dict(samples=count, summary=summary, clips=rows)


def preview_cost(frames, repeats):
    """Time preview creation separately on a small batch of decoded frames."""
    times = []
    for _ in range(repeats):
        before = time.process_time_ns()
        for i in range(1024):
            preview(frames[i % len(frames)])
        times.append((time.process_time_ns() - before) / 1024 / 1e6)
    return round(statistics.median(times), 4)


def write_locations(report, path):
    """Emit one row per alert. Coordinates refer to the full letterboxed frame."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf8") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(("clip", "tile", "tracker", "seconds", "left", "top", "right", "bottom", "evidence"))
        for tile, result in report["tiles"].items():
            for clip in result["clips"]:
                for mode, alerts in clip["locations"].items():
                    for alert in alerts:
                        writer.writerow((clip["clip"], tile, mode, alert["t"], *alert["bbox"], alert["evidence"]))


def benchmark(clips_dir, repeats):
    params = Params()
    data = {8: [], 16: []}
    preview_frames = {8: [], 16: []}
    labels = read_labels(PUBLIC_LABELS)
    with MANIFEST.open(newline="", encoding="utf8") as stream:
        rows = list(csv.DictReader(stream))
    if [(r["clip"], r["label"]) for r in rows] != [(r["clip"], r["label"]) for r in labels]:
        raise ValueError("Public labels and regression manifest disagree")
    for row in rows:
        name = row["clip"]
        path = find_clip(name, clips_dir)
        if not path:
            raise FileNotFoundError(f"Missing {name}. Run tools/fetch_public_clips.py first.")
        with open(path, "rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if digest != row["sha256"]:
            raise ValueError(f"{name}: unexpected public video hash")
        if len(preview_frames[16]) < 8:
            frames = clip_frames(str(path), FPS, 16)
            try:
                _, frame = next(frames)
                for tile in preview_frames:
                    preview_frames[tile].append(engine_input(frame, tile))
            finally:
                frames.close()
        for tile, samples in score_clip(path, params).items():
            if len(samples) != int(row["samples"]) or round(samples[-1][0], 1) != float(row["seconds"]):
                raise ValueError(f"{name}: unexpected sample count or duration")
            data[tile].append((row, samples))
        print(name, flush=True)
    return dict(source="public", split="regression", fps=FPS, repeats=repeats,
                preview_ms_per_sample={str(t): preview_cost(batch, repeats) for t, batch in preview_frames.items()},
                tiles={str(t): compare(samples, params, t, repeats) for t, samples in data.items()})


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--clips", default=CLIPS)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--locations", type=Path, help="optional CSV of alert times, boxes and evidence")
    ap.add_argument("--repeats", type=int, default=4)
    args = ap.parse_args()
    if args.repeats < 1:
        ap.error("--repeats must be positive")
    cv2.setNumThreads(1)
    report = benchmark(args.clips, args.repeats)
    if args.locations:
        write_locations(report, args.locations)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=1) + "\n", encoding="utf8")
    for tile, result in report["tiles"].items():
        print(tile, json.dumps(result["summary"]))


if __name__ == "__main__":
    main()
