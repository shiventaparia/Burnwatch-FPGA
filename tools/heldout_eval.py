"""Run the 32-clip public regression. These videos are separate from final field validation.

  python tools/fetch_public_clips.py
  python tools/heldout_eval.py --tile 8 --out runs/single8.json
  python tools/heldout_eval.py --tile 8 --multi-region --out runs/multi8.json
  python tools/heldout_eval.py --tile 8 --hybrid --out runs/hybrid8.json
  python tools/heldout_eval.py --tile 8 --plume --out runs/plume8.json

For misses the diagnostic stage describes the primary region. All tracked regions can trigger an alarm.
no_flagged_region -> not_persistent -> not_growing -> not_turbulent -> no_stable_source / unconfirmed -> alarm.
"""
import argparse
import json
import os
import re
import sys

import cv2

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from detector.config import ArmParams, Params  # noqa: E402
from detector.golden import TileEngine  # noqa: E402
from detector.pipeline import FPS, Pipeline  # noqa: E402
from tools.eval_clips import EPOCH, CameraMotion, classify_alarms, clip_frames, find_clip, read_labels  # noqa: E402
from tools.replay_viewer import render  # noqa: E402

STAGES = ("no_flagged_region", "not_persistent", "not_growing", "not_turbulent",
          "no_stable_source", "unconfirmed", "alarm")
PUBLIC_LABELS = os.path.join(ROOT, "testdata", "heldout_labels.csv")


def stage(tracker, cfg):
    r = tracker.region
    if r is None:
        return 0
    if r.history[-1][0] - r.first_t < cfg.PERSIST_S:
        return 1
    (_, area0, top0, cy0), (_, area, top, cy) = r.history[0], r.history[-1]
    if not (area >= area0 * (1 + cfg.GROW_FRAC) or top0 - top >= cfg.RISE_TILES or cy0 - cy > cfg.CENTROID_RISE):
        return 2
    if r.turbulence >= cfg.MIN_TURBULENCE and tracker.candidate() is None:
        return 5 if cfg.use_hybrid else 4
    return 3


def run_clip(row, tile, snapshots, *, multi_region=False, hybrid=False, plume=False, clips_dir=None):
    path = find_clip(row["clip"]) if clips_dir is None else find_clip(row["clip"], clips_dir)
    if path is None:
        raise SystemExit(f"missing {row['clip']}: run tools/fetch_public_clips.py")
    params, arm = Params(), ArmParams(MULTI_REGION=multi_region, HYBRID=hybrid, PLUME=plume)
    locations = []
    pipe = Pipeline(TileEngine(params, tile=tile), params, arm, "eval", EPOCH)
    best, alarms, raw_alarms, gated, n, t = 0, [], [], 0, 0, 0.0
    motion = CameraMotion()
    for t, rgb in clip_frames(path, FPS, tile):
        f = pipe.step(t, rgb)
        n += 1
        gated += f["gate"]
        if n % 3 == 0:
            motion.update(t, rgb if tile == 8 else rgb[::2, ::2])
        if not f["gate"]:
            best = max(best, stage(pipe.tracker, arm))
        if any(a["type"] == "upload" for a in f["actions"]):
            raw_alarms.append(t)
            alarms.append(round(t, 1))
            if f["region"] is not None:
                locations.append(dict(t=round(t, 3), bbox=f["region"].bbox, evidence=f["region"].evidence))
            best = len(STAGES) - 1
            if snapshots:
                os.makedirs(snapshots, exist_ok=True)
                filename = f"{row['clip'].replace('/', '_')}_{t:.1f}s.jpg"
                if not cv2.imwrite(os.path.join(snapshots, filename), render(f, params.T_FLAG)):
                    raise OSError(f"Could not save {filename}")
    name = "gated_out" if not alarms and gated > n / 2 else STAGES[best]
    result = {"clip": row["clip"], "label": row["label"], "seconds": round(t, 1), "alarms": alarms,
              "stage": name, "gated_frac": round(gated / n, 2), "motion": round(motion.median(), 1)}
    result["locations"] = locations
    verdict = classify_alarms(row, raw_alarms, t, require_window=False)
    if verdict["window"] is not None:
        result.update(
            window=[round(v, 1) for v in verdict["window"]],
            detected=verdict["detected"],
            false=len(verdict["false_alarms"]),
            tts=round(verdict["tts"], 1) if verdict["tts"] is not None else None,
        )
    return result


def summarise(results):
    smoke = [r for r in results if r["label"] == "smoke"]
    clean = [r for r in results if r["label"] != "smoke"]
    tp = sum(bool(r["detected"]) if "detected" in r else bool(r["alarms"]) for r in smoke)
    fp = sum(bool(r["alarms"]) for r in clean)
    delays = []
    for r in smoke:
        if "detected" in r:
            if r["detected"]:
                delays.append(round(r["window"][0] + r["tts"], 1) if r.get("window") is not None and r.get("tts") is not None else r["alarms"][0])
        elif r["alarms"]:
            delays.append(r["alarms"][0])
    delays.sort()
    hours = sum(r["seconds"] for r in clean) / 3600
    out = {"smoke_detected": f"{tp}/{len(smoke)}", "clean_clips_alarmed": f"{fp}/{len(clean)}",
           "precision": round(tp / (tp + fp), 2) if tp + fp else None, "recall": round(tp / len(smoke), 2) if smoke else None,
           "false_alarms_per_hour": round(sum(len(r["alarms"]) for r in clean) / hours, 1) if hours else None,
           "clean_minutes": round(hours * 60, 1), "alarm_times_s": delays}
    if any("window" in r for r in smoke):
        out["smoke_false_alarms"] = sum(r.get("false", 0) for r in smoke)
    return out


def merge(parts, labels):
    """Require matching modes and provenance, with each labelled clip present exactly once."""
    trackers = {part.get("tracker") for part in parts}
    if len(trackers) != 1 or not trackers <= {None, "unspecified", "single", "multi", "hybrid", "plume"}:
        raise ValueError("Parts must share one tracker mode")
    datasets = {(p.get("source"), p.get("split")) for p in parts}
    if len(datasets) != 1 or not datasets <= {(None, None), ("public", "regression"), ("custom", "regression")}:
        raise ValueError("Parts must come from the same regression dataset")
    tiles = {part["tile"] for part in parts}
    if len(tiles) != 1 or not tiles <= {8, 16}:
        raise ValueError("Parts must share one valid tile mode")
    unique = {}
    for part in parts:
        for result in part["clips"]:
            name = result["clip"]
            if name in unique:
                raise ValueError(f"Duplicate clip: {name}")
            unique[name] = result
    expected = [(r["clip"], r["label"]) for r in labels]
    if sorted((name, r["label"]) for name, r in unique.items()) != sorted(expected):
        raise ValueError("Parts must match every labelled clip exactly once")
    return tiles.pop(), [unique[name] for name, _ in expected]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--labels", default=PUBLIC_LABELS)
    ap.add_argument("--tile", type=int, choices=(8, 16), help="tile size (default 8, inferred for --merge)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--clips", help="alternate root for cached public videos")
    tracking = ap.add_mutually_exclusive_group()
    tracking.add_argument("--multi-region", action="store_true", help="track all eligible regions")
    tracking.add_argument("--hybrid", action="store_true", help="verify persistent sources on secondary tracks")
    tracking.add_argument("--plume", action="store_true", help="experimental hybrid plus RGB plume localization")
    ap.add_argument("--merge", nargs="+", help="combine the JSON results of chunked runs instead of running")
    ap.add_argument("--snapshots")
    ap.add_argument("--only", default="", help="only clips whose name matches this regular expression")
    args = ap.parse_args()
    labels = read_labels(args.labels)
    source = "public" if os.path.samefile(args.labels, PUBLIC_LABELS) else "custom"
    tracker = ArmParams(MULTI_REGION=args.multi_region, HYBRID=args.hybrid, PLUME=args.plume).tracker
    if args.merge:
        parts = []
        for path in args.merge:
            with open(path, encoding="utf-8") as part:
                parts.append(json.load(part))
        try:
            tile, results = merge(parts, labels)
            if args.tile is not None and args.tile != tile:
                ap.error("--tile does not match the input reports")
            if parts[0].get("source", source) != source:
                ap.error("input reports do not match the requested dataset")
            mode = parts[0].get("tracker", "unspecified")
            if (args.multi_region or args.hybrid or args.plume) and tracker != mode:
                ap.error("requested tracker does not match input reports")
            tracker = mode
        except ValueError as exc:
            ap.error(str(exc))
    else:
        tile, results = args.tile or 8, []
        for row in labels:
            if not re.search(args.only, row["clip"]):
                continue
            results.append(run_clip(row, tile, args.snapshots, multi_region=args.multi_region,
                                    hybrid=args.hybrid, plume=args.plume, clips_dir=args.clips))
            if source == "public":
                # Whole-clip labels cannot establish delay from smoke onset.
                results[-1].pop("tts", None)
            print(json.dumps(results[-1]), flush=True)
    if not results:
        ap.error("No clips matched")
    if source == "public" and args.merge:
        for result in results:
            result.pop("tts", None)
    summary = summarise(results)
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump({"source": source, "split": "regression", "tile": tile, "tracker": tracker,
                   "summary": summary, "clips": results}, f, indent=1)
        f.write("\n")
    print(json.dumps(summary))


if __name__ == "__main__":
    main()
