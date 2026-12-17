"""Generate fresh fixtures and run the full SystemVerilog testbench with Verilator."""
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "runs" / "rtl"
SETS = {
    "synthetic": [],
    "synthetic-u3": ["--update-every", "3", "--reset-at", "0,30"],
    "synthetic-regs": ["--param", "K_SLOW=2", "--param", "K_FAST=3",
                       "--param", "W_EDGE=200", "--param", "W_GREY=17",
                       "--param", "SCORE_SHIFT=5", "--param", "T_FLAG=20",
                       "--param", "SAT_MAX=60", "--param", "SAT_TOL=300",
                       "--param", "T_GLOBAL=2000", "--param", "GATE_TILES=1000"],
}


def main():
    compiler = shutil.which("verilator") or shutil.which("verilator-cli")
    if not compiler:
        raise SystemExit("Install Verilator 5 with C++ and make, then retry.")
    WORK.mkdir(parents=True, exist_ok=True)
    report = WORK / "result.txt"
    if report.exists():
        report.unlink()
    for name, options in SETS.items():
        subprocess.run([sys.executable, "tools/dump_golden.py", "--synthetic", "--name", name,
                        "--out", str(WORK / "vectors"), *options], cwd=ROOT, check=True)
    (WORK / "bw_sim_paths.svh").write_text(
        '`define BW_VECTOR_ROOT "runs/rtl/vectors"\n'
        '`define BW_REPORT_PATH "runs/rtl/result.txt"\n')
    subprocess.run([compiler, "--binary", "--timing", "-Werror-WIDTH", "-j", "2",
                    "-DBW_EXTENDED", "-Iruns/rtl", "--Mdir", "runs/rtl/obj",
                    "--top-module", "tb_tile_engine", "overlays/rtl_sim/tile_engine.sv",
                    "overlays/rtl_sim/tb_tile_engine.sv"], cwd=ROOT, check=True)
    subprocess.run([str(WORK / "obj" / "Vtb_tile_engine")], cwd=ROOT, check=True)
    if "PASS frames=120 tile_scores=432000 mismatches=0 " not in report.read_text():
        raise SystemExit("Incomplete or failed RTL regression")

    subprocess.run([compiler, "--binary", "--timing", "-Werror-WIDTH", "-j", "2",
                    "--assert", "-Iruns/rtl", "--Mdir", "runs/rtl/axis_obj",
                    "--top-module", "tb_axis", "overlays/rtl_sim/tile_engine.sv",
                    "overlays/rtl_sim/burnwatch_axis.sv", "overlays/rtl_sim/tb_axis.sv"],
                   cwd=ROOT, check=True)
    result = subprocess.run([str(WORK / "axis_obj" / "Vtb_axis")], cwd=ROOT,
                            text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    print(result.stdout)
    result.check_returncode()
    if "AXIS PASS frames=40 scores=144000 " not in result.stdout:
        raise SystemExit("Incomplete AXI4-Stream regression")


if __name__ == "__main__":
    main()
