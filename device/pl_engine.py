"""Memory-mapped driver for the BurnWatch 32-bit HLS control interface."""
import time

from detector.config import IMG_H, IMG_W, TILE_FULL, TILES_X, TILES_Y
from tools.contracts import pack_rgb_words


class PlEngine:
    tile = TILE_FULL    # the overlay takes full 1280x720 frames
    frame_count_offset = 0xA0

    def __init__(self, bitfile, params):
        from pynq import Overlay, allocate
        self.overlay = Overlay(str(bitfile))
        self.ip = self.overlay.tile_engine_0
        self.frame = allocate(shape=(IMG_H*IMG_W,), dtype="uint32")
        self.scores = allocate(shape=(TILES_Y,TILES_X), dtype="uint8")
        self.ip.write(0x10, self.frame.physical_address)
        self.ip.write(0x18, self.scores.physical_address)
        for index, value in enumerate(params.registers().values()):
            self.ip.write(0x30 + index*8, value)
        self.reset_pending = True
        self.active = False

    def reset(self):
        self.reset_pending = True

    def step(self, rgb, update_this_frame=True):
        self.frame[:] = pack_rgb_words(rgb)
        self.frame.flush()
        self.ip.write(0x20, int(self.reset_pending))
        self.ip.write(0x28, int(update_this_frame))
        self.active = True
        self.ip.write(0, 1)
        deadline = time.monotonic()+5
        while not self.ip.read(0) & 2:
            if time.monotonic() >= deadline:
                raise TimeoutError("Tile engine timed out. Reload the overlay before reusing DMA memory.")
            time.sleep(.0005)
        self.active = False
        self.reset_pending = False
        self.scores.invalidate()
        return self.scores.copy(), bool(self.ip.read(0x80)&1), self.ip.read(0x90)&0xfff

    def close(self):
        if not self.active:
            self.scores.freebuffer()
            self.frame.freebuffer()
