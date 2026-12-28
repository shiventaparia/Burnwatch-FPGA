"""Generate labelled artificial video and replay it through both software scoring modes."""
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
        frame[top:bottom, 560:720] = 65 if i % 2 else 128
    return frame


def run(out):
    out.mkdir(parents=True, exist_ok=True)
    records = []
    for name, expected in CASES.items():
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
            pipe = Pipeline(TileEngine(params, tile=tile), params, ArmParams(), "synthetic", EPOCH)
            baseline = RegionTracker(params.T_FLAG, ArmParams(MIN_ACTIVE_FRAC=0))
            alarms, old_candidate = [], False
            for t, rgb in clip_frames(str(path), FPS, tile):
                f = pipe.step(t, rgb)
                baseline.update(f["scores"], f["gate"], EPOCH + t)
                if not f["gate"] and baseline.candidate() is not None:
                    old_candidate = True
                if any(a["type"] == "upload" for a in f["actions"]):
                    alarms.append(round(t, 3))
            ok = pipe.frame_no == FRAMES and len(alarms) == int(expected)
            if name == "travelling":
                ok = ok and old_candidate
            records.append(dict(scene=name, tile=tile, frames=pipe.frame_no, expected_alarm=expected,
                                unguarded_candidate=old_candidate, alarms_s=alarms, passed=ok))
    report = dict(source="synthetic", split="regression", fps=FPS, cases=records)
    (out / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf8")
    return report


if __name__ == "__main__":
    result = run(ROOT / "runs" / "synthetic" / "regression")
    for case in result["cases"]:
        print(json.dumps(case))
    sys.exit(0 if all(case["passed"] for case in result["cases"]) else 1)
