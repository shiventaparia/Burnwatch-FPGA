# detector/

The integer reference model scores tiles. The ARM-side region tracker and alert state machine turn those scores into events.

| File | Current role |
|---|---|
| `config.py` | Frozen `Params` dataclass (the HLS registers), geometry, range validation, and `ArmParams` for regions/state |
| `pipeline.py` | Source-time sampling, RGB preparation and shared engine, tracker and state-machine processing |
| `golden.py` | **The specification:** integer pixel features, tile means, score/gate logic, baseline updates and serialized state |
| `regions.py` | `RegionTracker`: smooths scores, tracks all 8-connected flagged components with >= `MIN_TILES` tiles, and reports a candidate when it persists, rises or spreads, and flickers (smoke is turbulent; ghosts and standing people are not) |
| `state.py` | `StateMachine`: CLEAR / SUSPECT / CONFIRMED / REJECTED; returns actions (upload, ignore, rebaseline, verdict_timeout) and never executes them |
| `__init__.py` | Package marker |

`golden.py` supports:

- FULL mode: `uint8[720, 1280, 3]`, 16×16 tiles;
- ARM-fast reference mode: caller decimates to `uint8[360, 640, 3]`, 8×8 tiles;
- the same 45×80 score grid in both modes;
- reset-before-score semantics;
- `K_FAST = 0` snap re-baselining after a gated frame;
- flagged-tile baseline freeze;
- deterministic Q8 baseline state for RTL/vector comparison.

`regions.py` and `state.py` run in software. Time is passed in so tests can use a fake clock.

The tracker checks for a persistent source after applying the original geometry and flicker checks. At least `MIN_TILES` tiles in the current component must each fluctuate and be active in at least `MIN_ACTIVE_FRAC` of recent non-gated samples. This rejects an object that keeps moving across fresh tiles even if its bounding boxes overlap. Set `MIN_ACTIVE_FRAC=0` to replay the earlier rule. Setting `MIN_TURBULENCE=0` disables both fluctuation tests for geometry-only experiments.

[`burnwatch.py`](../burnwatch.py) selects the software, HLS or AXI DMA engine. The [offline evaluator](../tools/eval_clips.py) and [replay viewer](../tools/replay_viewer.py) use the same pipeline. See the [board checks](../device/README.md) for hardware validation.
