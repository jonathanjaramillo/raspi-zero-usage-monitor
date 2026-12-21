#!/usr/bin/env python3
"""Screen + touch demo for the Waveshare 2.13" Touch e-Paper HAT.

Draws a landscape UI (250x122). Tap anywhere in the left pad to leave a dot;
the readout shows the last touch. Buttons on the right: CLEAR wipes the pad,
FULL does a full (flashing) refresh to remove partial-refresh ghosting.

    python3 demo.py                 # run on the Pi
    python3 demo.py --epd v3        # older panel revision
    python3 demo.py --preview out.png   # render one frame, no hardware
"""
import argparse
import importlib
import os
import sys
import time

from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.append(os.path.join(HERE, "lib"))

W, H = 250, 122  # landscape canvas
FULL_REFRESH_EVERY = 40  # partial refreshes before a forced full refresh
MIN_REFRESH_GAP = 0.3  # seconds; batch touches between partial refreshes

font = ImageFont.truetype(os.path.join(HERE, "assets", "Roboto-Bold.ttf"), 14)
small = ImageFont.truetype(os.path.join(HERE, "assets", "Roboto-Regular.ttf"), 11)

PAD = (2, 22, 168, H - 3)  # drawing area
BUTTONS = {
    "CLEAR": (174, 26, W - 3, 70),
    "FULL": (174, 76, W - 3, H - 3),
}


def touch_to_canvas(x, y):
    """Touch reports in the panel's native portrait frame (122x250)."""
    lx = min(max(W - 1 - y, 0), W - 1)
    ly = min(max(x, 0), H - 1)
    return lx, ly


def inside(box, x, y):
    return box[0] <= x <= box[2] and box[1] <= y <= box[3]


class Demo:
    def __init__(self):
        self.dots = []
        self.taps = 0
        self.last = None  # (x, y, size)

    def render(self):
        img = Image.new("1", (W, H), 255)
        d = ImageDraw.Draw(img)
        d.text((4, 2), "Touch demo", font=font, fill=0)
        if self.last:
            x, y, s = self.last
            info = f"#{self.taps}  x={x} y={y} s={s}"
        else:
            info = "tap the screen"
        d.text((100, 5), info, font=small, fill=0)
        d.line((0, 20, W, 20), fill=0)

        d.rectangle(PAD, outline=0)
        for x, y in self.dots:
            d.ellipse((x - 3, y - 3, x + 3, y + 3), fill=0)

        for label, box in BUTTONS.items():
            d.rounded_rectangle(box, radius=6, outline=0, width=2)
            cx, cy = (box[0] + box[2]) // 2, (box[1] + box[3]) // 2
            d.text((cx, cy), label, font=font, fill=0, anchor="mm")
        return img

    def on_touch(self, x, y, s):
        """Returns 'full' if a full refresh was requested."""
        self.taps += 1
        self.last = (x, y, s)
        print(f"touch #{self.taps}: x={x} y={y} size={s}", flush=True)
        if inside(BUTTONS["CLEAR"], x, y):
            self.dots.clear()
        elif inside(BUTTONS["FULL"], x, y):
            return "full"
        elif inside(PAD, x, y):
            self.dots.append((x, y))
        return None


def run(epd_version):
    from TP_lib import epdconfig, gt1151

    epd_mod = importlib.import_module(f"TP_lib.epd2in13_{epd_version.upper()}")
    epd = epd_mod.EPD()  # must come first: sets the touch I2C address to 0x14
    gt = gt1151.GT1151()
    dev, old = gt1151.GT_Development(), gt1151.GT_Development()
    demo = Demo()

    def full_refresh():
        epd.init(epd.FULL_UPDATE)
        epd.displayPartBaseImage(epd.getbuffer(demo.render()))
        epd.init(epd.PART_UPDATE)

    try:
        print("init display (full clear takes a few seconds)...", flush=True)
        epd.init(epd.FULL_UPDATE)
        gt.GT_Init()
        epd.Clear(0xFF)
        full_refresh()
        print("ready - tap the screen. Ctrl-C to quit.", flush=True)

        dirty, partials, last_refresh = False, 0, 0.0
        want_full = False
        while True:
            if gt.digital_read(gt.INT) == 0:
                dev.Touch = 1
                gt.GT_Scan(dev, old)
                if dev.TouchpointFlag and (dev.X[0], dev.Y[0]) != (old.X[0], old.Y[0]):
                    dev.TouchpointFlag = 0
                    x, y = touch_to_canvas(dev.X[0], dev.Y[0])
                    if demo.on_touch(x, y, dev.S[0]) == "full":
                        want_full = True
                    dirty = True

            now = time.monotonic()
            if dirty and now - last_refresh >= MIN_REFRESH_GAP:
                if want_full or partials >= FULL_REFRESH_EVERY:
                    full_refresh()
                    partials, want_full = 0, False
                else:
                    epd.displayPartial_Wait(epd.getbuffer(demo.render()))
                    partials += 1
                dirty, last_refresh = False, time.monotonic()

            time.sleep(0.01)
    except KeyboardInterrupt:
        print("\nexiting", flush=True)
    finally:
        try:
            epd.init(epd.FULL_UPDATE)
            epd.Clear(0xFF)
            epd.sleep()
        finally:
            epdconfig.module_exit()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--epd", default="v4", choices=["v3", "v4"], help="panel revision")
    ap.add_argument("--preview", metavar="PNG", help="render a sample frame and exit")
    args = ap.parse_args()

    if args.preview:
        demo = Demo()
        for pt in [(30, 50), (80, 90), (140, 40)]:
            demo.on_touch(*pt, 20)
        demo.render().save(args.preview)
        print(f"wrote {args.preview}")
        return
    run(args.epd)


if __name__ == "__main__":
    main()
