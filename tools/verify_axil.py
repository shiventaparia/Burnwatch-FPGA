"""AXI4-Lite wrapper regression: golden frames, random registers, random stalls and faulty packets.

  python tools/verify_axil.py [--seeds 3] [--frames 24]
"""
import argparse
import random
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "runs" / "axil"


def registers(rng):
    """Random but legal values; returned as (dump_golden --param options, packed register words)."""
    p = dict(K_SLOW=rng.randint(1, 8), K_FAST=rng.randint(0, 4), W_EDGE=rng.randint(0, 255),
             W_GREY=rng.randint(0, 255), SCORE_SHIFT=rng.randint(4, 10), T_FLAG=rng.randint(10, 200),
             SAT_MAX=rng.randint(20, 200), SAT_TOL=rng.randint(0, 4000), T_GLOBAL=rng.randint(1000, 12000),
             GATE_TILES=rng.randint(200, 3000))
    words = dict(K=p["K_SLOW"] | p["K_FAST"] << 8,
                 W=p["W_EDGE"] | p["W_GREY"] << 8 | p["SCORE_SHIFT"] << 16,
                 T=p["T_FLAG"] | p["SAT_MAX"] << 8 | p["SAT_TOL"] << 16,
                 G=p["T_GLOBAL"] | p["GATE_TILES"] << 16)
    return [x for k, v in p.items() for x in ("--param", f"{k}={v}")], words


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=3)
    ap.add_argument("--frames", type=int, default=24)
    args = ap.parse_args()
    if args.seeds < 1 or not 21 <= args.frames <= 40:
        ap.error("Use at least one seed and 21 to 40 frames to include the lighting step at frame 20.")
    compiler = shutil.which("verilator") or shutil.which("verilator-cli")
    if not compiler:
        raise SystemExit("Install Verilator 5 with C++ and make, then retry.")
    WORK.mkdir(parents=True, exist_ok=True)
    sv = [f"overlays/rtl_sim/{n}.sv" for n in ("tile_engine", "burnwatch_axis", "burnwatch_axil", "tb_axil")]
    subprocess.run([compiler, "--lint-only", "-Werror-WIDTH", "--top-module", "burnwatch_top",
                    *sv[:-1], "overlays/rtl_sim/burnwatch_top.v"], cwd=ROOT, check=True)
    subprocess.run([compiler, "--binary", "--timing", "-Werror-WIDTH", "-j", "2", "--Mdir", str(WORK / "obj"),
                    "--top-module", "tb_axil", *sv], cwd=ROOT, check=True)
    totals = {}
    for seed in range(args.seeds):
        rng = random.Random(seed)
        options, words = [], dict(K=6, W=0x00080404, T=0x04002828, G=0x05A01800)
        if seed:                                   # seed 0 keeps the defaults
            options, words = registers(rng)
        name = f"axil-{seed}"
        subprocess.run([sys.executable, "tools/dump_golden.py", "--synthetic", "--name", name,
                        "--update-every", "3", "--reset-at", "0,13", "--out", str(WORK / "vectors"), *options],
                       cwd=ROOT, check=True)
        result = subprocess.run([str(WORK / "obj" / "Vtb_axil"), f"+VEC={WORK / 'vectors' / name}",
                                 f"+FRAMES={args.frames}", f"+SEED={seed}",
                                 *[f"+{k}={v:x}" for k, v in words.items()]],
                                cwd=ROOT, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        print(f"seed {seed}: {result.stdout}", flush=True)
        if result.returncode or f"AXIL PASS frames={args.frames}" not in result.stdout:
            raise SystemExit(f"seed {seed} failed")
        coverage = re.search(r"^COV (.+)$", result.stdout, re.MULTILINE)
        if not coverage:
            raise SystemExit(f"seed {seed} reported no coverage")
        for k, v in re.findall(r"(\w+)=(\d+)", coverage.group(1)):
            totals[k] = totals.get(k, 0) + int(v)
    required = ("gated", "reset", "noupdate", "early", "keep", "nolast", "gap", "stall",
                "irq_done", "irq_err", "abort", "irq_race_done", "irq_race_err", "irq_masked")
    missed = [k for k in required if not totals.get(k)]
    print("coverage:", totals)
    if missed:
        raise SystemExit(f"coverage holes: {missed}")


if __name__ == "__main__":
    main()
