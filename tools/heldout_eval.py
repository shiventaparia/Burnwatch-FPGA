"""Evaluate, with unchanged parameters, on public clips that no threshold was chosen on.

  python tools/fetch_public_clips.py
  python tools/heldout_eval.py --tile 8 --out runs/heldout8.json
  python tools/heldout_eval.py --tile 16 --out runs/heldout16.json

For every clip it records the furthest stage any tracked region reached, so a miss can be attributed:
no_flagged_region -> not_persistent -> not_growing -> not_turbulent -> alarm (or gated_out: mostly global change).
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
from tools.eval_clips import EPOCH, camera_motion, clip_frames, find_clip, read_labels  # noqa: E402
from tools.replay_viewer import render  # noqa: E402

STAGES = ("no_flagged_region", "not_persistent", "not_growing", "not_turbulent", "alarm")


def stage(tracker, cfg):
    r = tracker.region
    if r is None:
        return 0
    if r.history[-1][0] - r.first_t < cfg.PERSIST_S:
        return 1
    (_, area0, top0, cy0), (_, area, top, cy) = r.history[0], r.history[-1]
    if not (area >= area0 * (1 + cfg.GROW_FRAC) or top0 - top >= cfg.RISE_TILES or cy0 - cy > cfg.CENTROID_RISE):
        return 2
    return 3


def run_clip(row, tile, snapshots):
    path = find_clip(row["clip"])
    if path is None:
        raise SystemExit(f"missing {row['clip']}: run tools/fetch_public_clips.py")
    params, arm = Params(), ArmParams()
    pipe = Pipeline(TileEngine(params, tile=tile), params, arm, "eval", EPOCH)
    best, alarms, gated, n, t, sparse = 0, [], 0, 0, 0.0, []
    for t, rgb in clip_frames(path, FPS, tile):
        f = pipe.step(t, rgb)
        n += 1
        gated += f["gate"]
        if n % 3 == 0:
            sparse.append((t, rgb if tile == 8 else rgb[::2, ::2]))
        if not f["gate"]:
            best = max(best, stage(pipe.tracker, arm))
        if any(a["type"] == "upload" for a in f["actions"]):
            alarms.append(round(t, 1))
            best = 4
            if snapshots:
                os.makedirs(snapshots, exist_ok=True)
                view = render(dict(f, rgb=rgb if tile == 8 else rgb[::2, ::2]), params.T_FLAG)
                cv2.imwrite(os.path.join(snapshots, row["clip"].replace("/", "_") + ".jpg"), view)
    name = "gated_out" if best < 4 and gated > n / 2 else STAGES[best]
    return {"clip": row["clip"], "label": row["label"], "seconds": round(t, 1), "alarms": alarms,
            "stage": name, "gated_frac": round(gated / max(n, 1), 2), "motion": round(camera_motion(sparse), 1)}


def summarise(results):
    smoke = [r for r in results if r["label"] == "smoke"]
    clean = [r for r in results if r["label"] != "smoke"]
    tp, fp = sum(bool(r["alarms"]) for r in smoke), sum(bool(r["alarms"]) for r in clean)
    delays = sorted(r["alarms"][0] for r in smoke if r["alarms"])
    hours = sum(r["seconds"] for r in clean) / 3600
    return {"smoke_detected": f"{tp}/{len(smoke)}", "clean_clips_alarmed": f"{fp}/{len(clean)}",
            "precision": round(tp / (tp + fp), 2) if tp + fp else None, "recall": round(tp / len(smoke), 2) if smoke else None,
            "false_alarms_per_hour": round(sum(len(r["alarms"]) for r in clean) / hours, 1) if hours else None,
            "clean_minutes": round(hours * 60, 1), "alarm_times_s": delays}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--labels", default=os.path.join(ROOT, "testdata", "heldout_labels.csv"))
    ap.add_argument("--tile", type=int, choices=(8, 16), default=8)
    ap.add_argument("--out", required=True)
    ap.add_argument("--merge", nargs="+", help="combine the JSON results of chunked runs instead of running")
    ap.add_argument("--snapshots")
    ap.add_argument("--only", default="", help="only clips whose name matches this regular expression")
    args = ap.parse_args()
    if args.merge:
        parts = [json.load(open(p, encoding="utf-8")) for p in args.merge]
        tiles = {p["tile"] for p in parts}
        unique = {}
        for c in (c for p in parts for c in p["clips"]):
            if unique.setdefault(c["clip"], c) != c:
                raise SystemExit("parts disagree on " + c["clip"])
        results = list(unique.values())
        expected = [r["clip"] for r in read_labels(args.labels)]
        if len(tiles) != 1 or sorted(c["clip"] for c in results) != sorted(expected):
            raise SystemExit("parts must share one tile mode and cover every clip exactly once")
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump({"tile": tiles.pop(), "summary": summarise(results), "clips": results}, f, indent=1)
        print(json.dumps(summarise(results)))
        return
    results = []
    for row in read_labels(args.labels):
        if not re.search(args.only, row["clip"]):
            continue
        results.append(run_clip(row, args.tile, args.snapshots))
        print(json.dumps(results[-1]), flush=True)
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump({"tile": args.tile, "summary": summarise(results), "clips": results}, f, indent=1)
    print(json.dumps(summarise(results)))


if __name__ == "__main__":
    main()
