"""PYNQ driver for the handwritten core: AXI4-Lite registers (burnwatch_axil) plus one AXI DMA.

Same interface as golden.TileEngine and PlEngine. NOT yet run on hardware. Register map: overlays/rtl_sim/AXIS.md.
"""
import time

import numpy as np

from detector.config import IMG_H, IMG_W, TILE_FULL, TILES_X, TILES_Y
from tools.contracts import pack_rgb_words

CTRL, STATUS, IRQ_STATUS, FLAGS, KSHIFT, WEIGHTS, THRESH, GATE, CHANGED = (
    0x00, 0x04, 0x0C, 0x10, 0x14, 0x18, 0x1C, 0x20, 0x24)
START, CLEAR_ERROR, ABORT_INPUT = 1, 2, 4      # CTRL
IDLE, DONE, ERROR, GATED = 1, 2, 4, 8          # STATUS
VERSION_REG, VERSION = 0x2C, 0x42570002
MM2S_DMACR, S2MM_DMACR, DMA_RESET = 0x00, 0x30, 4
TIMEOUT_S = 5


class InputFrameDropped(TimeoutError):
    """The input stalled twice, but DMA and the scoring core are ready for a new frame."""


def register_words(p):
    return {KSHIFT: p.K_SLOW | p.K_FAST << 8,
            WEIGHTS: p.W_EDGE | p.W_GREY << 8 | p.SCORE_SHIFT << 16,
            THRESH: p.T_FLAG | p.SAT_MAX << 8 | p.SAT_TOL << 16,
            GATE: p.T_GLOBAL | p.GATE_TILES << 16}


def _wait(condition, what):
    deadline = time.monotonic() + TIMEOUT_S
    while not condition():
        if time.monotonic() >= deadline:
            raise TimeoutError(f"{what}. Reload the overlay (this loses the learned baselines).")
        time.sleep(.0005)


class AxisEngine:
    tile = TILE_FULL
    frame_count_offset = 0x28

    def __init__(self, bitfile, params, overlay=None, allocate=None):
        if overlay is None:
            from pynq import Overlay, allocate
            overlay = Overlay(str(bitfile))
        self.overlay = overlay
        self.ip, self.dma = overlay.burnwatch_0, overlay.axi_dma_0
        if self.ip.read(VERSION_REG) != VERSION:
            raise RuntimeError("overlay does not contain the expected BurnWatch register map")
        for offset, value in register_words(params).items():
            self.ip.write(offset, value)
        self.frame = allocate(shape=(IMG_H*IMG_W,), dtype="uint32")
        try:
            self.scores = allocate(shape=(TILES_Y, TILES_X), dtype="uint8")
        except Exception:
            self.frame.freebuffer()
            raise
        self.reset_pending, self.active = True, False

    def reset(self):
        self.reset_pending = True

    def step(self, rgb, update_this_frame=True):
        if self.active:
            raise RuntimeError("Unfinished DMA transfer. Reload the overlay before reusing buffers.")
        if self.frame is None:
            raise RuntimeError("AxisEngine is closed")
        if rgb.shape != (IMG_H, IMG_W, 3):
            raise ValueError(f"Expected a {IMG_H}x{IMG_W} RGB frame")
        self.frame[:] = pack_rgb_words(rgb)
        self.frame.flush()
        flags = int(self.reset_pending) | int(update_this_frame) << 1
        # One retry of the same packed input is safe only when the core
        # acknowledged a drop before baseline writeback started.
        for attempt in range(2):
            status, timed_out = self._transfer(flags)
            if not status & ERROR:
                break
            self._recover()
            if not timed_out:
                raise RuntimeError("AXI protocol error: frame dropped, baselines kept")
            if attempt:
                raise InputFrameDropped("Pixel input stalled twice. Frame dropped, baselines kept.")
        _wait(lambda: self.dma.sendchannel.idle and self.dma.recvchannel.idle, "DMA timed out after scoring")
        self.active = False
        self.reset_pending = False
        self.scores.invalidate()
        # Detach the result from PYNQ's Buffer subclass and its DMA allocation.
        return np.array(self.scores, copy=True), bool(status & GATED), self.ip.read(CHANGED) & 0xfff

    def _transfer(self, flags):
        self.ip.write(FLAGS, flags)
        self.ip.write(IRQ_STATUS, 3)
        self.active = True
        self.dma.recvchannel.transfer(self.scores)     # arm the receiver before any input
        self.ip.write(CTRL, START)
        self.dma.sendchannel.transfer(self.frame)
        def finished():
            return self.ip.read(STATUS) & (DONE | ERROR)

        try:
            _wait(finished, "Core timed out")
        except TimeoutError:
            self.ip.write(CTRL, ABORT_INPUT)
            # The last pixel could already have been accepted. In that case
            # ABORT is ignored and we must consume DONE, never replay the frame.
            _wait(finished, "No abort acknowledgement or completed frame")
            return self.ip.read(STATUS), True
        return self.ip.read(STATUS), False

    def _recover(self):
        for register in (MM2S_DMACR, S2MM_DMACR):     # DMA first, so no stale beats reach the core
            self.dma.write(register, DMA_RESET)
            _wait(lambda: not self.dma.read(register) & DMA_RESET, "DMA reset timed out")
        self.dma.sendchannel.start()
        self.dma.recvchannel.start()
        self.ip.write(CTRL, CLEAR_ERROR)
        self.ip.write(IRQ_STATUS, 3)
        _wait(lambda: self.ip.read(STATUS) & (IDLE | ERROR | DONE) == IDLE, "Core did not re-arm")
        self.active = False

    def close(self):
        if not self.active and self.frame is not None:
            self.scores.freebuffer()
            self.frame.freebuffer()
            self.frame = self.scores = None
