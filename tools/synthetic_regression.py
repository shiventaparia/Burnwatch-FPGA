"""Generate labelled artificial video and replay it through both software scoring modes."""
import argparse
import json
from pathlib import Path
import sys

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from detector.config import ArmParams, IMG_H, IMG_W, Params  # noqa: E402
from detector.golden import TileEngine  # noqa: E402
from detector.pipeline import FPS, Pipeline  # noqa: E402
from detector.regions import RegionTracker  # noqa: E402
from tools.eval_clips import EPOCH, clip_frames  # noqa: E402

CASES = {"empty": False, "travelling": False, "short_flash": False, "rising_patch": True}
HYBRID_CASES = {**CASES, "distractor": True, "short_occlusion": True, "lost_source": False}
FRAMES = 36


def scene(name, i):
    """The two moving cases have identical brightness and upward edge speed."""
    frame = np.full((IMG_H, IMG_W, 3), 38, np.uint8)
    if i < 5 or name == "empty":
        return frame
    top = 560 - (i - 5) * 16
    if name == "short_flash":
        if i < 9:
            frame[400:512, 560:720] = 128
    else:
        bottom = top + 96 if name == "travelling" else 656
        visible = not ((name == "short_occlusion" and i == 13)
                       or (name == "lost_source" and 17 <= i < 24))
        if visible:
            frame[top:bottom, 560:720] = 65 if i % 2 else 128
        if name in ("distractor", "short_occlusion", "lost_source"):
            left = 16 + (i * 16) % 160
            frame[48:400, left:left+352] = 125
    return frame


def run(out, *, hybrid=False):
    out.mkdir(parents=True, exist_ok=True)
    records = []
    arm = ArmParams(HYBRID=hybrid)
    cases = HYBRID_CASES if hybrid else CASES
    for name, expected in cases.items():
        path = out / (name + ".avi")
        writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), FPS, (IMG_W, IMG_H))
        try:
            if not writer.isOpened():
                raise OSError(f"Cannot create {path}")
            for i in range(FRAMES):
                writer.write(scene(name, i))
        finally:
            writer.release()
        for tile in (8, 16):
            params = Params()
            pipe = Pipeline(TileEngine(params, tile=tile), params, arm, "synthetic", EPOCH)
            baseline = RegionTracker(params.T_FLAG, ArmParams(MIN_ACTIVE_FRAC=0))
            alarms, old_candidate, boxes = [], False, []
            for t, rgb in clip_frames(str(path), FPS, tile):
                f = pipe.step(t, rgb)
                baseline.update(f["scores"], f["gate"], EPOCH + t)
                if not f["gate"] and baseline.candidate() is not None:
                    old_candidate = True
                if any(a["type"] == "upload" for a in f["actions"]):
                    alarms.append(round(t, 3))
                    boxes.append(f["region"].bbox)
            ok = pipe.frame_no == FRAMES and len(alarms) == int(expected)
            if name == "travelling":
                ok = ok and old_candidate
            if hybrid and expected:
                ok = ok and all(box[0] >= 544 and box[2] <= 736 for box in boxes)
            records.append(dict(scene=name, tile=tile, frames=pipe.frame_no, expected_alarm=expected,
                                unguarded_candidate=old_candidate, alarms_s=alarms, passed=ok))
            if hybrid:
                records[-1].update(boxes=boxes, onset_s=round(5 / FPS, 3) if expected else None,
                                   delay_s=round(alarms[0] - 5 / FPS, 3) if alarms and expected else None)
    report = dict(source="synthetic", split="regression", fps=FPS, cases=records)
    if hybrid:
        report["tracker"] = arm.tracker
    (out / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf8")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hybrid", action="store_true", help="include distractors and occlusions")
    args = parser.parse_args()
    folder = ROOT / "runs" / "synthetic" / "regression"
    result = run(folder / "hybrid" if args.hybrid else folder, hybrid=args.hybrid)
    for case in result["cases"]:
        print(json.dumps(case))
    sys.exit(0 if all(case["passed"] for case in result["cases"]) else 1)
