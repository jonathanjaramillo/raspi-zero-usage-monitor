#!/usr/bin/env python3
"""E-paper dashboard: Claude/Gemini/ChatGPT usage bars + Kasa light groups.

    ~/dev/venv/bin/python dashboard.py              # run on the Pi
    python3 dashboard.py --preview DIR              # render sample pages to PNGs, no hardware
"""
import argparse
import logging
import os
import signal
import sys
import threading
import time
import tomllib
from datetime import datetime, timedelta
from pathlib import Path

import ui
import usage

HERE = Path(__file__).resolve().parent
SECRETS = Path.home() / ".config/usage_monitor/secrets.toml"
MIN_REFRESH_GAP = 0.3  # seconds between partial refreshes
FULL_REFRESH_EVERY = 3600  # seconds; clears ghosting left by partial refreshes

log = logging.getLogger("dashboard")


def load_toml(path):
    try:
        with open(path, "rb") as f:
            return tomllib.load(f)
    except FileNotFoundError:
        return {}


def run(cfg, secrets):
    from epaper import EPaper
    from lights import make_lights

    dirty = threading.Event()
    lights = make_lights(cfg, secrets, on_change=dirty.set)
    hw = EPaper(cfg.get("epd", "v4"))
    page = "usage"
    usage_data, usage_mtime = usage.load(), usage.mtime()

    def frame():
        groups, status = lights.snapshot()
        return ui.render(page, usage_data, groups, status, datetime.now().astimezone())

    try:
        log.info("starting display (first full refresh takes a few seconds)")
        img = frame()
        hw.start(img)
        shown = img.tobytes()  # skip refreshes that wouldn't change a pixel
        last_refresh, last_minute, last_check = time.monotonic(), datetime.now().minute, 0.0
        while True:
            tap = hw.poll_tap()
            if tap:
                groups, _ = lights.snapshot()
                action = ui.hit(page, *tap, len(groups))
                log.info("tap %s -> %s", tap, action)
                if action and action[0] == "page" and action[1] != page:
                    page = action[1]
                    dirty.set()
                elif action and action[0] == "toggle":
                    lights.toggle(action[1])
                    dirty.set()

            now = time.monotonic()
            if now - last_check >= 1.0:
                last_check = now
                m = usage.mtime()
                if m != usage_mtime:
                    usage_data, usage_mtime = usage.load(), m
                    dirty.set()
                minute = datetime.now().minute
                if minute != last_minute and page == "usage":  # countdowns + "Xm ago"
                    dirty.set()
                last_minute = minute
                if hw.partials and now - hw.last_full >= FULL_REFRESH_EVERY:
                    img = frame()
                    hw.full(img)
                    shown = img.tobytes()
                    dirty.clear()

            if dirty.is_set() and now - last_refresh >= MIN_REFRESH_GAP:
                dirty.clear()
                img = frame()
                if img.tobytes() != shown:
                    hw.show(img)
                    shown = img.tobytes()
                    last_refresh = time.monotonic()

            time.sleep(0.02)
    except KeyboardInterrupt:
        log.info("exiting")
    finally:
        hw.close()


def preview(out_dir):
    from lights import Group

    now = datetime.now().astimezone()
    iso = lambda dt: dt.isoformat()
    data = {
        "updated_at": iso(now - timedelta(minutes=3)),
        "providers": [
            {"name": "Claude", "windows": [
                {"label": "5h", "used_pct": 62, "resets_at": iso(now + timedelta(hours=2, minutes=13))},
                {"label": "wk", "used_pct": 21, "resets_at": iso(now + timedelta(days=4, hours=3))},
            ]},
            {"name": "Gemini", "windows": [
                {"label": "5h", "used_pct": 8, "resets_at": iso(now + timedelta(minutes=47))},
                {"label": "wk", "used_pct": 93, "resets_at": iso(now + timedelta(days=1, hours=6))},
            ]},
            {"name": "ChatGPT", "windows": [
                {"label": "5h", "used_pct": 45, "resets_at": iso(now + timedelta(hours=1, minutes=5))},
                {"label": "wk", "used_pct": 100, "resets_at": iso(now + timedelta(days=5, hours=2))},
            ]},
        ],
    }
    groups = [Group("Living room", on=True), Group("Bedroom", on=False),
              Group("Kitchen", pending=True, on=True), Group("Office", on=None)]
    bulbs = [Group(n, on=i % 3 == 0) for i, n in enumerate(
        ["Couch lamp", "Floor lamp", "Bedside left", "Bedside right", "Kitchen pendant", "Desk", "Hallway"])]
    bulbs[4].pending = True
    os.makedirs(out_dir, exist_ok=True)
    for name, page, gs in [("usage", "usage", groups), ("lights", "lights", groups), ("lights7", "lights", bulbs)]:
        path = os.path.join(out_dir, f"preview_{name}.png")
        ui.render(page, data, gs, "", now).save(path)
        print(f"wrote {path}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=HERE / "config.toml")
    ap.add_argument("--preview", metavar="DIR", help="render sample pages to PNGs and exit")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args()
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s", stream=sys.stdout)
    if args.preview:
        preview(args.preview)
        return
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))  # systemd stop -> run finally
    run(load_toml(args.config), load_toml(SECRETS))


if __name__ == "__main__":
    main()
