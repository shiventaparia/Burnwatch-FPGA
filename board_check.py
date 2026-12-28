"""Replay BurnWatch vectors on a CPU or PYNQ and emit a JSON verification report."""
import argparse
import hashlib
import json
from pathlib import Path
from time import perf_counter

import numpy as np

from detector.config import IMG_H, IMG_W, REGISTER_FIELDS, SPEC_VERSION, TILE_FULL, Params
from detector.config import TILES_X, TILES_Y
from detector.golden import TileEngine
from tools.contracts import unpack_rgb_words


def records(path):
    for line in path.read_text().splitlines():
        line = line.partition("#")[0].strip()
        if line:
            yield line.split()


def read_plan(folder):
    config = {name: int(value) for name, value in records(folder / "params.txt")}
    required = dict(SPEC=SPEC_VERSION, IMG_W=IMG_W, IMG_H=IMG_H, TILE=TILE_FULL)
    if any(config.get(name) != value for name, value in required.items()):
        raise ValueError("Vector geometry or specification mismatch")
    rows = [tuple(map(int, row)) for row in records(folder / "expect.txt")]
    if not rows or len(rows) != config["FRAMES"] or rows[0][1] != 1:
        raise ValueError("Expected a complete plan starting with reset")
    for index, (frame, reset, update, gate, changed) in enumerate(rows):
        if frame != index or max(reset, update, gate) > 1 or min(reset, update, gate) < 0:
            raise ValueError(f"Invalid plan at frame {index}")
        if not 0 <= changed <= TILES_X * TILES_Y:
            raise ValueError(f"Bad changed count at frame {index}")
    return rows, Params(**{name: config[name] for name in REGISTER_FIELDS})


def check_frame(index, result, expected, gate, changed):
    scores, actual_gate, actual_changed = result
    if (actual_gate, actual_changed) != (gate, changed):
        raise ValueError(f"Frame {index}: gate/count {actual_gate}/{actual_changed}, expected {gate}/{changed}")
    if scores.shape != expected.shape or scores.dtype != np.uint8:
        raise ValueError(f"Frame {index}: invalid score array {scores.shape} {scores.dtype}")
    bad = np.argwhere(scores != expected)
    if len(bad):
        y, x = bad[0]
        raise ValueError(f"Frame {index}: {len(bad)} mismatches, first tile [{y},{x}] "
                         f"got {scores[y,x]}, expected {expected[y,x]}")


def replay(folder, engine, rows, report, hardware):
    digest = hashlib.sha256()
    for name in ("params.txt", "expect.txt"):
        digest.update((folder / name).read_bytes())
    count = 0
    timings = []
    for index, reset, update, gate, changed in rows:
        frame = (folder / f"frame_{index:04d}.bin").read_bytes()
        scores = (folder / f"scores_{index:04d}.bin").read_bytes()
        digest.update(frame)
        digest.update(scores)
        rgb = unpack_rgb_words(np.frombuffer(frame, dtype="<u4"))
        expected = np.frombuffer(scores, dtype=np.uint8).reshape(TILES_Y, TILES_X)
        if reset:
            engine.reset()
            count = 0
        count += 1
        start = perf_counter()
        result = engine.step(rgb, bool(update))
        timings.append(1000 * (perf_counter() - start))
        check_frame(index, result, expected, gate, changed)
        if hardware:
            observed = engine.ip.read(engine.frame_count_offset)
            if observed != count:
                raise ValueError(f"Frame {index}: counter {observed}, expected {count}")
        report["frames_checked"] += 1
    report.update(scores_checked=len(rows)*TILES_X*TILES_Y,
                  vector_sha256=digest.hexdigest(),
                  reset_frames=[row[0] for row in rows if row[1]],
                  gated_frames=[row[0] for row in rows if row[3]],
                  skipped_updates=sum(1 for row in rows if not row[2]),
                  step_ms_median=float(np.median(timings)),
                  step_ms_p95=float(np.percentile(timings, 95)),
                  step_ms=timings)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("vectors", type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--reference", action="store_true")
    mode.add_argument("--bit", type=Path, help="HLS overlay with memory-mapped frame buffers")
    mode.add_argument("--rtl-bit", type=Path, help="Handwritten RTL overlay with AXI DMA")
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    bitfile = args.rtl_bit or args.bit
    mode_name = "PYNQ RTL DMA" if args.rtl_bit else "PYNQ overlay" if args.bit else "CPU reference"
    report = dict(mode=mode_name, frames_checked=0, passed=False)
    try:
        rows, params = read_plan(args.vectors)
        if bitfile:
            if bitfile.suffix != ".bit":
                raise ValueError("Expected a .bit path alongside its .hwh")
            for suffix in ("bit", "hwh"):
                data = bitfile.with_suffix("." + suffix).read_bytes()
                report[suffix + "_sha256"] = hashlib.sha256(data).hexdigest()
            if args.rtl_bit:
                from device.axis_engine import AxisEngine
                engine = AxisEngine(bitfile, params)
            else:
                from device.pl_engine import PlEngine
                engine = PlEngine(bitfile, params)
        else:
            engine = TileEngine(params)
        try:
            replay(args.vectors, engine, rows, report, bool(bitfile))
        finally:
            if bitfile:
                engine.close()
        report["passed"] = True
    except Exception as exc:
        report["error"] = f"{type(exc).__name__}: {exc}"
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({k: v for k, v in report.items() if k != "step_ms"}, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
