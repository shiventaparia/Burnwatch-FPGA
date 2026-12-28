"""Turn per-frame tile scores into one tracked smoke region (ARM side, P3).

Floats are fine here: this never goes to HW. Time is always passed in (seconds); nothing here reads a clock.

Per processed frame (gated frames are skipped and change nothing):
  1. s = (1 - SMOOTH)*s + SMOOTH*scores                    temporal smoothing (default 0.6 / 0.4)
  2. mask = s >= T_FLAG, minus any ignore masks still active  (REJECTED cooldown)
  3. 8-connected components; keep the largest with >= MIN_TILES tiles
  4. Track it: the same region while its bbox overlaps the previous one, else a new region starts
  5. candidate() when it has lasted >= PERSIST_S and, over the last PERSIST_S seconds, it grew by GROW_FRAC
     of its area, or its top edge rose >= RISE_TILES, or its centroid rose. Rising or spreading is the cue.
     It must also be turbulent: the mean over its tiles and over the window of |score(t) - score(t-1)| is
     >= MIN_TURBULENCE. Smoke flickers; a reset ghost, a standing person or a static pattern does not, and a
     single step (something appearing once) adds little.
"""
from collections import deque

import cv2
import numpy as np

from detector.config import TILE_FULL, TILES_X, TILES_Y, ArmParams


class Region:
    """One tracked component. bbox_tiles = (x1, y1, x2, y2) in tiles, x2/y2 exclusive."""

    def __init__(self, t):
        self.first_t = t
        self.history = deque()          # (t, area, top_row, centroid_row)
        self.mask = None           # bool [45, 80]
        self.bbox_tiles = None
        self.score_mean = 0.0      # mean raw score (0..255) over the region's tiles, this frame
        self.turbulence = 0.0      # set by candidate(): mean frame-to-frame |score change| over the window

    @property
    def tiles(self):
        return int(self.mask.sum())

    @property
    def bbox(self):
        """[x1, y1, x2, y2] in full-res pixels (tiles * 16), x2/y2 exclusive."""
        return [int(v) * TILE_FULL for v in self.bbox_tiles]


def _overlap(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


class RegionTracker:
    def __init__(self, t_flag=40, cfg=None):
        self.t_flag = t_flag
        self.cfg = cfg if cfg is not None else ArmParams()
        self.s = np.zeros((TILES_Y, TILES_X), np.float32)
        self.ignores = []          # (bool mask [45, 80], until_t)
        self.region = None         # the tracked Region, or None when nothing qualifies this frame
        self.recent = deque()      # (t, raw scores) of the non-gated frames in the last PERSIST_S seconds

    def ignore(self, mask, until):
        """Ignore these tiles until time `until` (REJECTED cooldown)."""
        self.ignores.append((np.asarray(mask, bool).copy(), until))

    def break_track(self):
        """Discard partial temporal evidence after a lost frame. Keep any active ignore masks."""
        self.s.fill(0)
        self.region = None
        self.recent.clear()

    def update(self, scores, gate, t):
        """Feed one processed frame. Returns the tracked Region or None."""
        if gate:
            return self.region
        a = self.cfg.SMOOTH
        self.s = (1 - a) * self.s + a * scores.astype(np.float32)
        self.recent.append((t, scores.copy()))
        while self.recent[0][0] < t - self.cfg.PERSIST_S:
            self.recent.popleft()
        mask = self.s >= self.t_flag
        self.ignores = [(m, u) for m, u in self.ignores if t < u]
        for m, _ in self.ignores:
            mask &= ~m

        n, labels, stats, cents = cv2.connectedComponentsWithStats(mask.astype(np.uint8), connectivity=8)
        if n <= 1:
            self.region = None
            return None
        i = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
        area = int(stats[i, cv2.CC_STAT_AREA])
        if area < self.cfg.MIN_TILES:
            self.region = None
            return None
        x, y, w, h = (int(stats[i, k]) for k in (cv2.CC_STAT_LEFT, cv2.CC_STAT_TOP,
                                                 cv2.CC_STAT_WIDTH, cv2.CC_STAT_HEIGHT))
        bbox = (x, y, x + w, y + h)
        if self.region is None or not _overlap(self.region.bbox_tiles, bbox):
            self.region = Region(t)
        r = self.region
        r.mask = labels == i
        r.bbox_tiles = bbox
        r.score_mean = float(scores[r.mask].mean())
        r.history.append((t, area, y, float(cents[i][1])))
        while r.history[0][0] < t - self.cfg.PERSIST_S:
            r.history.popleft()
        return r

    def candidate(self):
        """The tracked region if it has persisted and is rising or spreading, else None."""
        r, c = self.region, self.cfg
        if r is None:
            return None
        t_now = r.history[-1][0]
        if t_now - r.first_t < c.PERSIST_S:
            return None
        start = r.history[0]
        _, area, top, cy = r.history[-1]
        _, area0, top0, cy0 = start
        grew = area >= area0 * (1 + c.GROW_FRAC)
        rose = top0 - top >= c.RISE_TILES or cy0 - cy > c.CENTROID_RISE
        if not (grew or rose):
            return None
        window = np.stack([s[r.mask] for _, s in self.recent]).astype(np.float32)
        variation = np.abs(np.diff(window, axis=0))
        r.turbulence = float(variation.mean()) if len(window) > 1 else 0.0
        if r.turbulence < c.MIN_TURBULENCE:
            return None
        # Overlapping bounding boxes can follow a passing object for seconds.
        # Require a persistent group of fluctuating tiles in the current region.
        if c.MIN_ACTIVE_FRAC and c.MIN_TURBULENCE:
            active = (window >= self.t_flag).mean(axis=0) >= c.MIN_ACTIVE_FRAC
            fluctuating = variation.mean(axis=0) >= c.MIN_TURBULENCE
            if np.count_nonzero(active & fluctuating) < c.MIN_TILES:
                return None
        return r
