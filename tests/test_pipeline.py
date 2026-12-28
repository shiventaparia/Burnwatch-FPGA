import numpy as np
import pytest

from detector.config import ArmParams, Params
from detector.pipeline import Pipeline, Sampler, to_rgb


@pytest.mark.parametrize("fps", [0, -1, float("nan"), float("inf")])
def test_invalid_rate(fps):
    with pytest.raises(ValueError, match="Sampling rate"):
        Sampler(fps)


def test_rgb_mode_and_decimation():
    bgr = np.arange(6 * 8 * 3, dtype=np.uint8).reshape(6, 8, 3)
    assert np.array_equal(to_rgb(bgr, 16), bgr[:, :, ::-1])
    fast = to_rgb(bgr, 8)
    assert fast.flags.c_contiguous and np.array_equal(fast, bgr[::2, ::2, ::-1])
    with pytest.raises(ValueError, match="Tile size"):
        to_rgb(bgr, 12)


def test_sampler_rate_is_independent_of_source_rate_and_skips_stalls():
    for fps in (3, 10, 30):
        s = Sampler(3)
        assert sum(s.due(n / fps) for n in range(10 * fps)) == 30
    s = Sampler(3)
    assert [s.due(t) for t in (0.0, 5.0, 5.01, 5.34)] == [True, True, False, True]


class Engine:
    """Stands in for PlEngine: records the update flag."""
    tile = 16

    def __init__(self):
        self.updates = []

    def step(self, rgb, update_this_frame=True):
        self.updates.append(update_this_frame)
        return np.zeros((45, 80), np.uint8), False, 0


def test_engines_update_baseline_on_every_sampled_frame():
    engine = Engine()
    pipe = Pipeline(engine, Params(), ArmParams(), "gate", 0)
    for n in range(25):
        pipe.step(n / 3, None)
    assert engine.updates == [True] * 25
