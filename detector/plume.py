"""Optional RGB evidence of an evolving, nearly neutral plume above a flame-like source.

This operates on a separate 80 x 45 preview. The integer tile engine, thresholds
and score contract stay unchanged. Colour is a cue, never a temperature reading.
"""
from collections import deque
from typing import NamedTuple

import cv2
import numpy as np

from detector.config import TILES_X, TILES_Y


class _Sample(NamedTuple):
    t: float
    warm: np.ndarray
    neutral: np.ndarray
    luma: np.ndarray
    bright: np.ndarray
    median: np.int16


def preview(rgb):
    """Sample the same pixels in FULL and ARM-fast mode, then average each 8 x 8 tile."""
    if rgb.shape == (720, 1280, 3):
        rgb = cv2.resize(rgb, (640, 360), interpolation=cv2.INTER_NEAREST)
    if rgb.shape != (360, 640, 3) or rgb.dtype != np.uint8:
        raise ValueError("Expected an ARM-fast or FULL RGB frame")
    return cv2.resize(rgb, (TILES_X, TILES_Y), interpolation=cv2.INTER_AREA)


def _components(mask, minimum):
    n, labels, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8))
    for i in range(1, n):
        x, y, w, h, area = stats[i]
        if area >= minimum:
            yield labels == i, (x, y, w, h)


def _evolving_grey(half):
    # Keep low-chroma pixels. A single edge passing through or a one-way
    # lighting step cannot supply both brightening and darkening.
    neutral = np.stack([row.neutral for row in half])
    luma = np.stack([row.luma for row in half])
    raw = np.diff(luma, axis=0)
    exposure = np.diff([row.median for row in half])[:, None, None]
    # Count only the residual in the direction of the observed change.
    # Subtracting exposure alone can make a static border look turbulent.
    change = np.where(raw > 0, np.maximum(0, raw - np.maximum(0, exposure)),
                      np.minimum(0, raw - np.minimum(0, exposure)))
    change *= neutral[1:] & neutral[:-1]
    return ((neutral.mean(axis=0) >= 0.75)
            & (np.count_nonzero(abs(change) >= 2, axis=0) >= 3)
            & (np.maximum(change, 0).sum(axis=0) >= 6)
            & (np.maximum(-change, 0).sum(axis=0) >= 6))


def _source(halves, core, minimum):
    # The source must change both outline and brightness. A stationary
    # orange sign or a translating, solid rectangle is insufficient.
    near = cv2.dilate(core.astype(np.uint8), np.ones((5, 5), np.uint8)).astype(bool)
    for half in halves:
        if np.median([row.bright[core].sum() for row in half]) < minimum:
            return False
        hot = np.stack([row.warm[near] for row in half])
        if np.ptp(hot.sum(axis=1)) < minimum:
            return False
        luma = np.stack([row.luma[core] for row in half])
        if np.count_nonzero(np.ptp(luma, axis=0) >= 16) < minimum:
            return False
    return True


def _deforms(half, cloud):
    """Exclude a uniformly pulsing patch, even if its colour is grey."""
    luma = np.stack([row.luma[cloud] for row in half])
    delta = np.diff(luma, axis=0)
    return np.median(delta.std(axis=1)) >= 4


class PlumeEvidence:
    def __init__(self, cfg):
        self.duration = cfg.PERSIST_S
        self.minimum = max(4, cfg.MIN_TILES)
        self.samples = deque()

    def clear(self):
        self.samples.clear()

    def update(self, t, rgb, ignores):
        if rgb is None or rgb.shape != (TILES_Y, TILES_X, 3) or rgb.dtype != np.uint8:
            raise ValueError("Plume tracking requires an RGB tile preview")
        r, g, b = cv2.split(rgb.astype(np.int16))
        hot = (r > 180) & (r > g + 25) & (g > b + 25) & (g >= 75)
        peak = np.maximum(np.maximum(r, g), b)
        neutral = (peak - np.minimum(np.minimum(r, g), b) <= 40) & (peak < 240) & (peak >= 16)
        for mask, _ in ignores:
            neutral[mask] = hot[mask] = False
        if np.count_nonzero(hot) < self.minimum:
            self.clear()
            return None
        y = (r + 2*g + b) // 4
        bright = hot & (r >= 220) & (r - b >= 128)
        samples = self.samples
        if samples and (t <= samples[-1].t or t - samples[-1].t > 1):
            self.clear()
        samples.append(_Sample(t, hot, neutral, y, bright, np.int16(np.median(y))))
        # Allow for rounding at third-second boundaries with Unix timestamps.
        cutoff = t - self.duration + 1e-6
        while len(samples) > 1 and samples[1].t <= cutoff:
            samples.popleft()
        if samples[0].t > cutoff:
            return None
        mid = t - self.duration / 2
        halves = ([s for s in samples if s.t < mid], [s for s in samples if s.t >= mid])
        if min(map(len, halves)) < 4:
            return None
        stable = hot.copy()
        for half in halves:
            stable &= np.mean([s.warm for s in half], axis=0) >= 0.5
        grey = None
        best = None
        for core, (x, top, w, h) in _components(stable, self.minimum):
            if min(w, h) < 3 or not _source(halves, core, self.minimum):
                continue
            if grey is None:
                grey = neutral & _evolving_grey(halves[0]) & _evolving_grey(halves[1])
                grey &= cv2.boxFilter(grey.astype(np.uint8), -1, (3, 3), normalize=False) >= 5
            # Allow lateral drift across a sloping plume and a small gap for
            # the saturated fringe. Never include the source in the box.
            above = np.zeros_like(grey)
            area = np.s_[max(0, top - 3*max(w, h)):top, max(0, x-2*w):x+3*w]
            above[area] = grey[area]
            for cloud, (_, y0, width, height) in _components(above, 3*self.minimum):
                if height < 4 or width < 3 or y0 + height < top - 4:
                    continue
                if np.count_nonzero(cloud[max(0, top-8):top, x:x+w]) < self.minimum:
                    continue
                if all(_deforms(half, cloud) for half in halves) and (best is None or cloud.sum() > best.sum()):
                    best = cloud
        return best
