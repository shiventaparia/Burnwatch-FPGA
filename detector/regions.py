"""Turn per-frame tile scores into tracked smoke regions (ARM side, P3).

Floats are fine here: this never goes to HW. Time is always passed in (seconds); nothing here reads a clock.

Per processed frame (gates pause score tracks and clear optional RGB evidence):
  1. s = (1 - SMOOTH)*s + SMOOTH*scores                    temporal smoothing (default 0.6 / 0.4)
  2. mask = s >= T_FLAG, minus any ignore masks still active  (REJECTED cooldown)
  3. By default track only the largest 8-connected component with >= MIN_TILES tiles.
     Continue its history while bounding boxes overlap. An unrelated larger blob can steal the track.
  4. MULTI_REGION and HYBRID match eligible components one-to-one by highest IoU.
     HYBRID requires sustained local evidence for tracks displaced by a larger object.
     PLUME runs HYBRID and also checks the RGB preview for source-associated smoke.
  5. In the absence of an RGB plume, candidate() returns the largest qualifying score track
     that has lasted >= PERSIST_S and, over the last
     PERSIST_S seconds, grew by GROW_FRAC of its area, or moved its top edge up >= RISE_TILES, or moved
     its centroid up. It must also be turbulent: the mean over its tiles and over the window of
     |score(t) - score(t-1)| is >= MIN_TURBULENCE. Smoke flickers; a reset ghost, a standing person or a
     static pattern does not, and a single step (something appearing once) adds little.
"""
from collections import deque
from statistics import median

import cv2
import numpy as np

from detector.config import TILE_FULL, TILES_X, TILES_Y, ArmParams
from detector.plume import PlumeEvidence
from detector.verification import verify


class Region:
    """One tracked component. bbox_tiles = (x1, y1, x2, y2) in tiles, x2/y2 exclusive."""

    def __init__(self, t):
        self.first_t = t
        self.evidence = "scores"
        self.leading_since = None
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


def _overlap_area(a, b):
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    return w * h if w > 0 and h > 0 else 0


def _iou(a, b):
    inter = _overlap_area(a, b)
    if inter == 0:
        return 0.0
    area_a = (a[2] - a[0]) * (a[3] - a[1])
    area_b = (b[2] - b[0]) * (b[3] - b[1])
    return inter / (area_a + area_b - inter)


def _rises_or_grows(start, end, cfg):
    area0, top0, cy0 = start
    area, top, cy = end
    return (area >= area0 * (1 + cfg.GROW_FRAC) or top0 - top >= cfg.RISE_TILES
            or cy0 - cy > cfg.CENTROID_RISE)


def _median_shape(rows):
    return tuple(median(row[i] for row in rows) for i in (1, 2, 3))


class RegionTracker:
    def __init__(self, t_flag=40, cfg=None):
        self.t_flag = t_flag
        self.cfg = cfg if cfg is not None else ArmParams()
        self.s = np.zeros((TILES_Y, TILES_X), np.float32)
        self.ignores = []          # (bool mask [45, 80], until_t)
        self.regions = []          # all active tracked Regions
        self.region = None         # primary tracked Region (largest, or qualifying candidate), or None
        self.recent = deque()      # (t, raw scores) of the non-gated frames in the last PERSIST_S seconds
        self.plume = PlumeEvidence(self.cfg) if self.cfg.PLUME else None
        self.cloud = None
        self.previews = deque()
        self.verified = None

    def ignore(self, mask, until):
        """Ignore these tiles until time `until` (REJECTED cooldown)."""
        self.ignores.append((np.asarray(mask, bool).copy(), until))

    def break_track(self):
        """Discard partial temporal evidence after a lost frame. Keep any active ignore masks."""
        self.s.fill(0)
        self.regions.clear()
        self.region = None
        self.recent.clear()
        self.cloud = None
        self.previews.clear()
        self.verified = None
        if self.plume is not None:
            self.plume.clear()

    def update(self, scores, gate, t, tile_rgb=None):
        """Feed one processed frame. Returns the primary tracked Region or None."""
        self.cloud = None
        self.verified = None
        if gate:
            if self.plume is not None:
                self.plume.clear()
            return self.region
        a = self.cfg.SMOOTH
        self.s = (1 - a) * self.s + a * scores.astype(np.float32)
        self.recent.append((t, scores.copy()))
        while self.recent[0][0] < t - self.cfg.PERSIST_S:
            self.recent.popleft()
        mask = self.s >= self.t_flag
        self.ignores = [(m, u) for m, u in self.ignores if t < u]
        if self.plume is not None:
            cloud = self.plume.update(t, tile_rgb, self.ignores)
            # Mirror the hybrid tracker's non-gated score history. This
            # window can only verify an already qualifying score track.
            self.previews.append((t, tile_rgb.copy()))
            while len(self.previews) > len(self.recent):
                self.previews.popleft()
            if cloud is not None:
                self.cloud = self._patch(cloud, self.plume.samples[0].t, "plume")
        for m, _ in self.ignores:
            mask &= ~m

        n, labels, stats, cents = cv2.connectedComponentsWithStats(mask.astype(np.uint8), connectivity=8)
        detected = []
        components = range(1, n)
        if self.cfg.tracker == "single" and n > 1:
            # Preserve the old first-label tie break before considering any track history.
            components = (1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA])),)
        for i in components:
            area = int(stats[i, cv2.CC_STAT_AREA])
            if area < self.cfg.MIN_TILES:
                continue
            x, y, w, h = (int(stats[i, k]) for k in (cv2.CC_STAT_LEFT, cv2.CC_STAT_TOP,
                                                     cv2.CC_STAT_WIDTH, cv2.CC_STAT_HEIGHT))
            detected.append((area, (x, y, x + w, y + h), labels == i, y, float(cents[i][1])))
        if not detected:
            self.regions = []
            self.region = None
            return None

        if self.cfg.tracker != "single":
            assignment = self._match_all(detected)
        elif self.region is not None and _overlap_area(self.region.bbox_tiles, detected[0][1]):
            assignment = {0: self.region}
        else:
            assignment = {}

        next_regions = []
        for det_i, (area, bbox, comp_mask, top, cy) in enumerate(detected):
            r = assignment.get(det_i) or Region(t)
            r.mask = comp_mask
            r.bbox_tiles = bbox
            r.score_mean = float(scores[comp_mask].mean())
            r.history.append((t, area, top, cy))
            while r.history[0][0] < t - self.cfg.PERSIST_S:
                r.history.popleft()
            next_regions.append(r)

        self.regions = next_regions
        self.region = max(self.regions, key=lambda r: (r.tiles, -r.first_t))
        if self.cfg.use_hybrid:
            # Record dominance before candidate() changes the displayed region.
            leader = max(self.regions, key=lambda r: r.history[-1][1])
            for r in self.regions:
                if r is not leader:
                    r.leading_since = None
                elif r.leading_since is None:
                    r.leading_since = t
        return self.region

    def _match_all(self, detected):
        # Greedy one-to-one matching by IoU (ties broken by overlap area, then oldest track).
        pairs = []
        for prev_i, prev in enumerate(self.regions):
            for det_i, (_, bbox, _, _, _) in enumerate(detected):
                inter = _overlap_area(prev.bbox_tiles, bbox)
                if inter > 0:
                    pairs.append((_iou(prev.bbox_tiles, bbox), inter, -prev.first_t, prev_i, det_i))
        pairs.sort(reverse=True)
        matched_prev, matched_det, assignment = set(), set(), {}
        for _, _, _, prev_i, det_i in pairs:
            if prev_i not in matched_prev and det_i not in matched_det:
                matched_prev.add(prev_i)
                matched_det.add(det_i)
                assignment[det_i] = self.regions[prev_i]
        return assignment

    def _qualifies(self, r):
        c = self.cfg
        t_now = r.history[-1][0]
        if t_now - r.first_t < c.PERSIST_S:
            return False
        if not _rises_or_grows(r.history[0][1:], r.history[-1][1:], c):
            return False
        window = np.stack([s[r.mask] for _, s in self.recent]).astype(np.float32)
        variation = np.abs(np.diff(window, axis=0))
        r.turbulence = float(variation.mean()) if len(window) > 1 else 0.0
        if r.turbulence < c.MIN_TURBULENCE:
            return False
        # Overlapping bounding boxes can follow a passing object for seconds.
        # Require a persistent group of fluctuating tiles in the current region.
        if c.MIN_ACTIVE_FRAC and c.MIN_TURBULENCE:
            active = (window >= self.t_flag).mean(axis=0) >= c.MIN_ACTIVE_FRAC
            fluctuating = variation.mean(axis=0) >= c.MIN_TURBULENCE
            if np.count_nonzero(active & fluctuating) < c.MIN_TILES:
                return False
        return not c.use_hybrid or self._consistent_track(r, window)

    def _consistent_track(self, r, window):
        """Verify the direction over time, then check interrupted tracks for a local source."""
        c = self.cfg
        now = r.history[-1][0]
        mid = now - c.PERSIST_S / 2
        history = list(r.history)
        cut = sum(row[0] < mid for row in history)
        if min(cut, len(history) - cut) < 2:
            return False
        # Smoothing can leave an occluded region active. Require fresh evidence.
        support = window[-1] >= self.t_flag
        if np.count_nonzero(support) < c.MIN_TILES:
            return False
        # Horizontal translation can grow the smoothed trailing edge for one frame.
        # Require growth or rise between typical positions in the two halves too.
        area0, top0, cy0 = _median_shape(history[:cut])
        area, top, cy = _median_shape(history[cut:])
        # A rigid object carries its centroid with its top. A contracting object
        # can lift its centroid without ever moving its top edge.
        # A fractional lead can be just the smoothed trailing edge of a rigid object.
        expands_up = top0 - top - max(0, cy0 - cy) >= c.RISE_TILES
        if not (area >= area0 * (1 + c.GROW_FRAC) or expands_up):
            return False
        if r.leading_since is not None and now - r.leading_since >= c.PERSIST_S:
            return True

        # A smaller source needs the same neighbouring tiles to flicker in both halves.
        for part in (window[:cut], window[cut:]):
            support &= (part >= self.t_flag).mean(axis=0) >= c.MIN_ACTIVE_FRAC
            support &= np.abs(np.diff(part, axis=0)).mean(axis=0) >= c.MIN_TURBULENCE
        if np.count_nonzero(support) < c.MIN_TILES:
            return False
        local = np.zeros_like(r.mask, dtype=np.uint8)
        local[r.mask] = support
        _, _, stats, _ = cv2.connectedComponentsWithStats(local, connectivity=8)
        return bool(np.any(stats[1:, cv2.CC_STAT_AREA] >= c.MIN_TILES))

    def _patch(self, mask, start, evidence):
        x, y, w, h = cv2.boundingRect(mask.astype(np.uint8))
        region = Region(start)
        region.evidence = evidence
        region.mask = mask
        region.bbox_tiles = (x, y, x + w, y + h)
        region.score_mean = float(self.recent[-1][1][mask].mean())
        return region

    def candidate(self):
        """In plume mode verify score candidates when the independent RGB check misses."""
        if self.cloud is not None:
            return self.cloud
        qualifying = [r for r in self.regions if self._qualifies(r)]
        if not qualifying:
            return None
        qualifying.sort(key=lambda r: (r.tiles, -r.first_t), reverse=True)
        best = qualifying[0]
        if self.plume is not None:
            if self.verified is None:
                self.verified = verify(self.previews, qualifying, self.ignores, self.cfg)
            patch, best = self.verified
            if patch is not None:
                self.cloud = self._patch(patch, self.previews[0][0], "aligned")
                return self.cloud
            if best is None:
                return None
        self.region = best
        return best
