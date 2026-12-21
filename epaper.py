"""Waveshare 2.13" Touch e-Paper HAT: refresh policy and tap detection.

Images are 250x122 landscape PIL images; taps come back in the same coords.
"""
import importlib
import os
import sys
import time

sys.path.append(os.path.join(os.path.dirname(os.path.realpath(__file__)), "lib"))

W, H = 250, 122
TAP_GAP = 0.25  # seconds of silence before a touch report counts as a new tap


def touch_to_canvas(x, y):
    """Touch reports in the panel's native portrait frame (122x250)."""
    return min(max(W - 1 - y, 0), W - 1), min(max(x, 0), H - 1)


class EPaper:
    def __init__(self, version="v4", full_every=40):
        from TP_lib import epdconfig, gt1151

        self._epdconfig = epdconfig
        mod = importlib.import_module(f"TP_lib.epd2in13_{version.upper()}")
        self.epd = mod.EPD()  # must come first: sets the touch I2C address to 0x14
        self.gt = gt1151.GT1151()
        self.dev, self.old = gt1151.GT_Development(), gt1151.GT_Development()
        self.full_every = full_every
        self.partials = 0
        self.last_full = 0.0
        self._last_report = 0.0

    def start(self, img):
        self.epd.init(self.epd.FULL_UPDATE)
        self.gt.GT_Init()
        self.epd.Clear(0xFF)
        self.full(img)

    def full(self, img):
        """Flashing full refresh; clears partial-refresh ghosting."""
        e = self.epd
        e.init(e.FULL_UPDATE)
        e.displayPartBaseImage(e.getbuffer(img))
        e.init(e.PART_UPDATE)
        self.partials = 0
        self.last_full = time.monotonic()
        self._settle()

    def show(self, img):
        """Fast partial refresh, falling back to a full one every N updates."""
        if self.partials >= self.full_every:
            self.full(img)
            return
        self.epd.displayPartial_Wait(self.epd.getbuffer(img))
        self.partials += 1
        self._settle()

    def _settle(self):
        # A finger still down after a slow refresh is the same tap, not a new one.
        self._last_report = time.monotonic()

    def poll_tap(self):
        """Return (x, y) for a new tap, else None. Call every ~20ms."""
        if self.gt.digital_read(self.gt.INT) != 0:
            return None
        self.dev.Touch = 1
        self.gt.GT_Scan(self.dev, self.old)
        if not self.dev.TouchpointFlag:
            return None
        self.dev.TouchpointFlag = 0
        now = time.monotonic()
        is_new = now - self._last_report > TAP_GAP
        self._last_report = now
        return touch_to_canvas(self.dev.X[0], self.dev.Y[0]) if is_new else None

    def close(self):
        """Leave the last image on screen and power the panel down."""
        try:
            self.epd.sleep()
        finally:
            self._epdconfig.module_exit()
