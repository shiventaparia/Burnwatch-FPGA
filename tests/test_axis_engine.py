"""Driver sequencing against a fake overlay whose 'core' is the golden model. No hardware involved."""
from types import SimpleNamespace

import numpy as np
import pytest

from detector.config import Params
from detector.golden import TileEngine
from device import axis_engine as ax
from tools.contracts import unpack_rgb_words


class Buffer(np.ndarray):
    def flush(self): pass
    def invalidate(self): pass
    def freebuffer(self): pass


def allocate(shape, dtype):
    return np.zeros(shape, dtype).view(Buffer)


class Fake:
    def __init__(self):
        self.model, self.regs, self.status, self.fail = TileEngine(), {}, ax.IDLE, False
        self.log, self.out = [], None
        channel = lambda send: SimpleNamespace(idle=True, start=lambda: self.log.append("start"),
                                               transfer=self.send if send else self.arm)
        self.axi_dma_0 = SimpleNamespace(sendchannel=channel(True), recvchannel=channel(False),
                                         write=lambda a, v: self.log.append("dma_reset"), read=lambda a: 0)
        self.burnwatch_0 = SimpleNamespace(read=self.read, write=self.write)

    def read(self, a):
        return {ax.VERSION_REG: ax.VERSION, ax.STATUS: self.status}.get(a, self.regs.get(a, 0))

    def write(self, a, v):
        if a == ax.CTRL and v & ax.CLEAR_ERROR:
            self.status = ax.IDLE
            self.log.append("clear")
        elif a == ax.CTRL:
            assert self.out is not None, "start before the receiver was armed"
        else:
            self.regs[a] = v

    def arm(self, buf):
        self.out = buf

    def send(self, buf):
        if self.fail:
            self.status = ax.ERROR
            return
        flags = self.regs[ax.FLAGS]
        if flags & 1:
            self.model.reset()
        scores, gate, changed = self.model.step(unpack_rgb_words(buf), bool(flags & 2))
        self.out[:] = scores
        self.regs[ax.CHANGED] = changed
        self.status = ax.IDLE | ax.DONE | (ax.GATED if gate else 0)


def frames():
    rng = np.random.default_rng(1)
    base = rng.integers(0, 256, (720, 1280, 3), np.uint8)
    for n in range(4):
        f = base.copy()
        f[200:300, 300:500] = 128 if n else f[200:300, 300:500]
        yield f


def test_matches_golden_and_recovers_without_losing_baselines():
    fake = Fake()
    engine = ax.AxisEngine("x.bit", Params(), overlay=fake, allocate=allocate)
    assert fake.regs == {ax.KSHIFT: 0x0006, ax.WEIGHTS: 0x00080404, ax.THRESH: 0x04002828, ax.GATE: 0x05A01800}
    golden = TileEngine()
    for n, rgb in enumerate(frames()):
        if n == 2:
            fake.fail = True
            with pytest.raises(RuntimeError, match="baselines kept"):
                engine.step(rgb)
            fake.fail = False
            assert fake.log == ["dma_reset", "dma_reset", "start", "start", "clear"]
        scores, gate, changed = engine.step(rgb)
        assert type(scores) is np.ndarray
        assert not np.shares_memory(scores, engine.scores)
        want = golden.step(rgb)
        assert np.array_equal(scores, want[0]) and (gate, changed) == want[1:]
        assert fake.regs[ax.FLAGS] & 1 == (n == 0)      # no reset after the fault


def test_timeout_prevents_reuse_of_in_flight_buffers(monkeypatch):
    fake = Fake()
    engine = ax.AxisEngine("x.bit", Params(), overlay=fake, allocate=allocate)
    fake.axi_dma_0.sendchannel.transfer = lambda buf: None
    monkeypatch.setattr(ax, "TIMEOUT_S", 0)
    rgb = np.zeros((720, 1280, 3), np.uint8)
    with pytest.raises(TimeoutError, match="Core timed out"):
        engine.step(rgb)
    engine.close()
    assert engine.active and engine.frame is not None
    with pytest.raises(RuntimeError, match="Unfinished DMA"):
        engine.step(rgb)


def test_wrong_frame_geometry_and_double_close():
    engine = ax.AxisEngine("x.bit", Params(), overlay=Fake(), allocate=allocate)
    with pytest.raises(ValueError, match="RGB frame"):
        engine.step(np.zeros((1280, 720, 3), np.uint8))
    engine.close()
    engine.close()
    with pytest.raises(RuntimeError, match="closed"):
        engine.step(None)
