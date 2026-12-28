# Public held-out clips

32 clips that no threshold was chosen on. Parameters unchanged. Smoke clips: FURG (CC0). Others: FURG non-fire,
Intel sample videos (CC BY 4.0), OpenCV vtest. Raw results: tile8.json, tile16.json.

| | 8x8 (live software) | 16x16 (FPGA) |
|---|---|---|
| Smoke clips alarmed | 6/8 | 5/8 |
| Non-smoke clips alarmed | 7/24 | 5/24 |
| Clip precision / recall | 0.46 / 0.75 | 0.50 / 0.62 |
| False alarms per hour (35.5 min) | 11.8 | 8.4 |
| Fixed-camera smoke clips alarmed (5: Car1 and the two handheld clips excluded) | 4/5 | 3/5 |
| Intel + vtest non-smoke alarmed (28.9 min) | 3/18 | 2/18 |

8x8 alarm boxes, judged by eye: clearly on smoke in car2, car3, house6; partly in case2_house and winnebago;
not on smoke in case2_car. So 3 of the 5 fixed-camera smoke clips are correct alarms.

Misses (furthest stage reached): Car1 not persistent; house5 not turbulent; car2 (16x16 only) not persistent.
False alarms passed every gate. The four FURG ones are moving-camera clips.

## Limits
- Labels were assigned from four frames per clip, before running the detector. They need a second pair of eyes.
- No smoke onset times: alarm times are from clip start, so detection delay is NOT measured.
- Small set, and the smoke clips are mostly news or demo footage, not CCTV.
- Tuning on any of these clips ends their held-out status.
- The original 28-clip FIRESENSE/incense evaluation was NOT re-run: its videos were not available.

## Reproduce
    python tools/fetch_public_clips.py
    python tools/heldout_eval.py --tile 8 --out runs/heldout8.json
    python tools/heldout_eval.py --tile 16 --out runs/heldout16.json
