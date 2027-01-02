"""Check hybrid candidates against RGB observations from the same time window.

These checks cannot trigger an event independently. They run only in plume mode
after a score track qualifies and the standalone plume check finds no patch.
"""
from typing import NamedTuple

import cv2
import numpy as np

from detector.config import TILES_X, TILES_Y


class _Source(NamedTuple):
    x: int
    y: int
    size: int
    area: int
    peak: int
    vivid: bool


def _source(r, g, b, allowed):
    # Small sources can occupy only a few mixed-colour tiles. Group nearby
    # fragments, measuring colour and area only on the original pixels.
    warm = allowed & (r >= 160) & (r-g >= 40) & (g-b >= 10) & (r-b >= 80)
    if warm.sum() < 2:
        return None
    n, labels = cv2.connectedComponents(cv2.dilate(warm.astype(np.uint8), None))
    counts = np.bincount(labels[warm], minlength=n)
    label = int(counts.argmax())
    if counts[label] < 2:
        return None
    core = warm & (labels == label)
    x, y, w, h = cv2.boundingRect(core.astype(np.uint8))
    return _Source(x + w//2, y + h//2, max(5, h, (w+h)//2), int(counts[label]),
                   int(r[core].max()), bool(np.any((r-b)[core] >= 120)))


def _aligned_patch(sources, times, halves, grey, y, minimum):
    # Bridge one brief occlusion only for the search centre. No invented
    # colour or motion observations enter the evidence window.
    center = sources[-1]
    if center is None and times[-1] - times[-2] <= 0.5:
        center = sources[-2]
    if center is None:
        return None
    aligned = []
    previous = None
    for half in halves:
        valid = [i for i in half if sources[i] and sources[i].peak >= 180]
        if len(valid) < 0.6 * len(half):
            return None
        if np.median([sources[i].peak for i in valid]) < 220:
            return None
        if np.ptp([sources[i].area for i in valid]) < 2 or not any(sources[i].vivid for i in valid):
            return None
        for i in valid:
            s = sources[i]
            # Do not splice together distant objects on opposite sides
            # of a scene. Permit larger shifts across skipped frames.
            if previous is not None:
                before = sources[previous]
                distance = max(abs(s.x - before.x), abs(s.y - before.y))
                if distance > max(before.size, s.size) * 2 * max(1, times[i] - times[previous]):
                    return None
            previous = i
            shift = np.float32([[1, 0, center.x - s.x], [0, 1, center.y - s.y]])
            frame = np.where(grey[i], y[i], -1)
            aligned.append(cv2.warpAffine(frame, shift, (TILES_X, TILES_Y),
                                          flags=cv2.INTER_NEAREST, borderValue=-1))

    # Measure change relative to the source instead of treating a pan as
    # local smoke motion. Missing and saturated samples have value -1.
    stack = np.stack(aligned)
    valid = stack >= 0
    moving = (abs(np.diff(stack, axis=0)) >= 4) & valid[:-1] & valid[1:]
    patch = grey[-1] & (valid.mean(axis=0) >= 0.5) & (moving.sum(axis=0) >= 3)
    patch &= abs(y[-1] - cv2.blur(y[-1], (3, 3))) < 16
    # Expand the search cone with height. Using the centre allows a sideways
    # plume to remain visible when the flame extends beyond the top edge.
    dy = center.y - np.arange(TILES_Y)[:, None]
    dx = abs(np.arange(TILES_X) - center.x)
    radius = center.size
    patch &= (dy > 0) & (dy <= 3*radius) & (dx <= radius + dy//4)
    patch &= cv2.boxFilter(patch.astype(np.uint8), -1, (3, 3), normalize=False) >= 5
    _, labels, stats, _ = cv2.connectedComponentsWithStats(patch.astype(np.uint8))
    near = (dx <= radius) & (dy <= radius + 3)
    for i in np.argsort(-stats[1:, cv2.CC_STAT_AREA]) + 1:
        if stats[i, cv2.CC_STAT_AREA] < max(12, minimum):
            break
        if stats[i, cv2.CC_STAT_HEIGHT] >= 3 and np.any((labels == i) & near):
            return labels == i
    return None


def verify(history, candidates, ignores, cfg):
    """Return a source-relative patch or a verified score track, in that order."""
    mid = history[-1][0] - cfg.PERSIST_S / 2
    cut = sum(t < mid for t, _ in history)
    if min(cut, len(history) - cut) < 4:
        return None, None
    halves = (range(cut), range(cut, len(history)))
    allowed = np.ones((TILES_Y, TILES_X), bool)
    for mask, _ in ignores:
        allowed &= ~mask
    r, g, b = np.stack([rgb for _, rgb in history]).astype(np.int16).transpose(3, 0, 1, 2)
    y = (r + 2*g + b) // 4
    chroma = np.maximum(np.maximum(r, g), b) - np.minimum(np.minimum(r, g), b)
    # Allow a modest warm cast on dark smoke lit by flames.
    grey = allowed & ((chroma <= 40) | ((y < 100) & (chroma <= 64))) & (y > 12) & (y < 245)
    sources = [_source(*channels, allowed) for channels in zip(r, g, b)]
    patch = _aligned_patch(sources, [t for t, _ in history], halves, grey, y, cfg.MIN_TILES)
    if patch is not None:
        return patch, None

    # Smoke without a visible flame still qualifies. Require a persistent
    # smooth interior, changing in each half, against a mostly quiet scene.
    smooth = abs(y - np.stack([cv2.blur(frame, (3, 3)) for frame in y])) <= 8
    stable = grey[-1] & ((grey & smooth).mean(axis=0) >= 0.75)
    for half in halves:
        stable &= (abs(np.diff(y[half], axis=0)) >= 5).sum(axis=0) >= 3
    motion = abs(np.diff(y, axis=0)) > 20
    for region in candidates:
        if not cv2.erode((stable & region.mask).astype(np.uint8), None, borderValue=0).any():
            continue
        if region.mask.all():
            continue
        outside = motion[:, ~region.mask].mean(axis=1)
        if np.mean(outside < 0.05) >= 0.75:
            return None, region
    return None, None
