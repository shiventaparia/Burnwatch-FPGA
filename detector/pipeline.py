"""The one ARM-side pipeline: tile engine -> RegionTracker -> StateMachine.

Used by burnwatch.py (live), tools/eval_clips.py and tools/replay_viewer.py, so what is evaluated is what runs.

The tracker and the flicker threshold compare consecutive processed frames, so frames must reach step() at a fixed
rate: pass source timestamps through a Sampler first.
"""
import math

import cv2
import numpy as np

from detector.regions import RegionTracker
from detector.plume import preview
from detector.state import StateMachine

FPS = 3.0


class Sampler:
    """Choose about `fps` frames per second of source time, by timestamp."""

    def __init__(self, fps=FPS):
        if not math.isfinite(fps) or fps <= 0:
            raise ValueError("Sampling rate must be finite and positive")
        self.period = 1 / fps
        self.next_t = 0.0

    def due(self, t):
        if t + 1e-9 < self.next_t:
            return False
        self.next_t += self.period
        if self.next_t <= t:        # the source stalled: don't process a burst to catch up
            self.next_t = t + self.period
        return True


def engine_input(rgb, tile):
    """Turn a 1280x720 RGB frame into the engine's input: FULL (tile 16) or ARM-fast (tile 8)."""
    if tile == 16:
        return rgb
    if tile == 8:
        return np.ascontiguousarray(rgb[::2, ::2])
    raise ValueError("Tile size must be 8 or 16")


def to_rgb(bgr_720p, tile):
    return engine_input(cv2.cvtColor(bgr_720p, cv2.COLOR_BGR2RGB), tile)


class Pipeline:
    """Run a CPU, HLS or RTL engine. The epoch maps source time zero to Unix event timestamps."""

    def __init__(self, engine, params, arm, camera, epoch):
        self.engine, self.params, self.epoch = engine, params, epoch
        self.tracker = RegionTracker(params.T_FLAG, arm)
        self.machine = StateMachine(camera, arm, rearm_unanswered=True)
        self.frame_no = 0

    def step(self, t, rgb):
        """Process one sampled frame. Returns everything a caller may want to log or draw."""
        # Both engines are fed at the same rate, so both use the sampled-rate cadence, not UPDATE_EVERY_PL.
        update = self.frame_no % self.params.UPDATE_EVERY_ARM == 0
        scores, gate, changed = self.engine.step(rgb, update)
        tile_rgb = preview(rgb) if self.tracker.cfg.PLUME and not gate else None
        result = self.step_scored(t, scores, gate, changed, tile_rgb)
        result["rgb"] = rgb
        return result

    def step_scored(self, t, scores, gate, changed, tile_rgb=None):
        """Shared post-scoring path for live frames and fixed-input regression replay."""
        self.frame_no += 1
        now = self.epoch + t
        region = self.tracker.update(scores, gate, now, tile_rgb)
        candidate = None if gate else self.tracker.candidate()
        if candidate is not None:
            region = candidate
        actions = self.machine.step(now, candidate, region is not None)
        for a in actions:
            if a["type"] == "ignore":
                self.tracker.ignore(a["mask"], a["until"])
            elif a["type"] == "rebaseline":
                self.engine.reset()
        return {"t": t, "scores": scores, "gate": gate, "changed": changed,
                "region": region, "state": self.machine.state, "actions": actions}
