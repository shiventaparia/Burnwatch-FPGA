# Reproducible environments

Use a separate virtual environment for each row. Run the commands from the project root.

| Purpose | Install command |
|---|---|
| Local video and capture | `python -m pip install -r requirements/video.txt` |
| Full laptop suite and Linux CI | `python -m pip install -r requirements-laptop.txt -c requirements/ci-constraints.txt` |
| Linux RTL simulation | `python -m pip install -r requirements/rtl.txt` |
| Yosys and Z3 | `python -m pip install -r requirements/formal.txt` |
| AWS setup scripts | `python -m pip install -r cloud/requirements.txt` |
| Optional PYNQ uploads | `python -m pip install -r requirements-device.txt` |

The [workflow](../.github/workflows/rtl.yml) pins Ubuntu 26.04, CPython 3.12.16,
and GitHub Actions by commit. The Python package versions come from the
[successful baseline run](https://github.com/shiventaparia/Burnwatch-FPGA/actions/runs/52264308727).
Use one OpenCV package per environment. The RTL environment uses the headless build.
The PYNQ image supplies NumPy, OpenCV and the board libraries. Its optional
pure-Python dependencies target Python 3.10. Lambda uses the runtime SDK.

For upgrades, change direct pins and constraints together, install in a fresh
environment, run `python -m pip check` and verify all regression jobs before merging.
The runner image, vendor tools and managed SDKs can still change independently.
