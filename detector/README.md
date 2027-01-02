# detector/

The integer reference model scores tiles. The ARM-side region tracker and alert state machine turn those scores into events.

| File | Current role |
|---|---|
| `config.py` | Frozen `Params` dataclass (the HLS registers), geometry, range validation, and `ArmParams` for regions/state |
| `pipeline.py` | Source-time sampling, RGB preparation and shared engine, tracker and state-machine processing |
| `golden.py` | **The specification:** integer pixel features, tile means, score/gate logic, baseline updates and serialized state |
| `regions.py` | Smooths tile scores and tracks eligible 8-connected components. Candidates need persistence, growth or rise, and flicker. |
| `plume.py` | Checks RGB tile averages for a changing grey patch above a persistent flame-like source. |
| `verification.py` | Checks the RGB evidence behind a hybrid candidate in plume mode and refines its box. |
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

## Choosing a tracker

After smoothing and masking ignored tiles, the default tracker selects the largest
component with at least `MIN_TILES` tiles. Equal areas go to the first component
label. The track continues only while the selected bounding boxes overlap.
A larger, unrelated object can interrupt the six-second history and hide smoke.

Use `ArmParams(MULTI_REGION=True)` or `burnwatch.py --multi-region` to follow all
eligible components. This keeps the one-to-one matching from [PR #3](https://github.com/shiventaparia/Burnwatch-FPGA/pull/3).
It prefers the highest intersection over union, then the largest overlap and
the oldest track. The largest qualifying track supplies the alert box. Both
modes use the same thresholds, tile scores and camera-wide alert cooldown.

### Hybrid

Use `ArmParams(HYBRID=True)` or `burnwatch.py --hybrid`. This mode keeps
the same independent histories and one-to-one matching as multi-region.
It remembers how long each track has continuously been the largest. An
unrelated object taking the lead does not erase the smaller track's history.

1. Apply the existing six-second persistence, rise or growth, fluctuation
   and active-tile checks. Require at least four currently active tiles so
   the smoothing tail alone cannot trigger an alert.
2. Compare median area, top row and centroid between the early and late halves
   of the window. Require two observations per half and either 25% growth
   or a top edge that rises by at least one tile beyond any upward motion
   of the centroid. The latter check distinguishes upward expansion from a
   rigid object moving up or shrinking from the bottom. A real plume that
   drifts without expanding can also fail this check.
3. A track that led continuously for the full window can qualify here.
   For any other track, require a connected group of at least four tiles
   in its current footprint. Each tile must be active now and above the
   score threshold in at least half the samples in **each** half-window.
   Its average absolute score change must reach the flicker threshold in
   each half as well. This guards against isolated pixels or a late burst
   of motion borrowing persistence from an otherwise static object.

The two halves use source time. Gated frames provide no evidence. Smoothing
may bridge a brief occlusion. A disappearing component loses its history.
On splits, only one child can inherit a history. On merges, only one parent
survives. The score history is tied to fixed tile locations, so an object
crossing the same tiles can still contribute evidence. A confirmed dropped
frame clears all tracks. See the [regression results](../docs/regression/README.md#public-clips)
for the tradeoff on the public clips.

The tracker checks for a persistent source after applying the original geometry and flicker checks. At least `MIN_TILES` tiles in the current component must each fluctuate and be active in at least `MIN_ACTIVE_FRAC` of recent non-gated samples. This rejects an object that keeps moving across fresh tiles even if its bounding boxes overlap. Set `MIN_ACTIVE_FRAC=0` to replay the earlier rule. Setting `MIN_TURBULENCE=0` disables both fluctuation tests for geometry-only experiments.

### Plume

`ArmParams(PLUME=True)` or `burnwatch.py --plume` keeps hybrid tracking
and adds an independent RGB check. Smoke in front of an already dark wall
may barely affect the edge or mid-grey scores. In that case the extra
check can localize smoke even when no tile reaches the normal flag threshold.
The integer scorer, FPGA registers and alert cooldown stay unchanged.

1. Use the same decimated pixels at both input sizes. Average them into
   an 80 × 45 RGB preview. A gated frame, a confirmed dropped frame, a gap
   over one second or loss of the warm source clears the colour history.
2. Over the default six seconds, look for a connected orange-yellow core
   with bright, strongly coloured tiles. Its area and brightness must vary
   in **both** halves. This helps reject solid objects and signs.
3. Above that core, look for a connected, mostly grey patch that brightens
   and darkens in both halves. Discount frame-wide brightness changes,
   require neighbouring support and reject uniform pulsing. Allow lateral
   spread but require part of the patch to extend back over the source.
   Ignored tiles cannot support either part of the test.
4. Prefer the largest qualifying grey patch (`plume`). If that check
   fails, verify the hybrid candidates as described below.

#### Verifying a score candidate

The score check uses the same non-gated observations as the hybrid
tracker. It runs only after a track has passed the usual persistence,
growth and flicker checks. Gated frames supply no evidence. A confirmed
dropped frame discards both histories.

- **Moving source (`aligned`).** Look for a bright warm component that
  changes area and persists in both halves of the window. Reject large
  position jumps. Translate the grey tiles in each observation to line up
  the source centres before measuring change. A connected grey patch must
  remain near the source and change over time. The search widens with
  height and includes sideways spread near the upper edge of the frame.
  During a brief occlusion the previous centre can guide the search for
  up to half a second. The box still requires current grey pixels.
- **No matching source (`scores`).** A qualifying track can still trigger
  when it contains a smooth, changing 3 × 3 group of grey tiles. In at
  least three quarters of the observed transitions, fewer than 5% of tiles
  outside that track may change by more than 20 brightness levels. This
  rejects a moving background but can also miss smoke in busy scenes.

The alert mask and box describe the selected patch. The event score is
the mean raw tile score divided by 255. It can be zero and should never
be read as a probability.

The colour rules are heuristics. Reflections, displays, red clothing and
camera motion can resemble a changing source. Smoke without visible flame
still relies on verified hybrid tracking. An early false alarm can consume the
camera-wide cooldown and hide a later event. See the
[visual review](../docs/regression/README.md#plume-localization).

[`burnwatch.py`](../burnwatch.py) selects the software, HLS or AXI DMA engine. The [offline evaluator](../tools/eval_clips.py) and [replay viewer](../tools/replay_viewer.py) use the same pipeline. See the [board checks](../device/README.md) for hardware validation.
