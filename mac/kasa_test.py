#!/usr/bin/env python3
"""Check Kasa credentials against the bulbs from this Mac. Prompts; nothing is saved.

Tries both KLAP auth schemes (v1 = md5, v2 = sha256) and a lowercased email,
since the bulbs' discovery info may not match what their firmware accepts.

    uv run --with python-kasa python3 mac/kasa_test.py [host]
"""
import asyncio
import getpass
import logging
import sys
import tomllib
from pathlib import Path

from kasa import Credentials, Device, DeviceConfig
from kasa.deviceconfig import DeviceConnectionParameters, DeviceEncryptionType, DeviceFamily

CONFIG = Path(__file__).resolve().parent.parent / "config.toml"
logging.getLogger("asyncio").setLevel(logging.CRITICAL)  # hide aiohttp "Unclosed session" noise


async def attempt(host, creds, login_version):
    params = DeviceConnectionParameters(DeviceFamily.IotSmartBulb, DeviceEncryptionType.Klap, login_version)
    cfg = DeviceConfig(host=host, credentials=creds, connection_type=params, timeout=5)
    dev = None
    try:
        dev = await Device.connect(config=cfg)
        return f"OK  {dev.alias!r} ({dev.model}) {'on' if dev.is_on else 'off'}"
    except Exception as e:
        return f"FAIL {type(e).__name__}"
    finally:
        if dev:
            await dev.disconnect()


async def main():
    hosts = sys.argv[1:] or tomllib.loads(CONFIG.read_text())["kasa"]["hosts"][:1]
    email = input("Kasa / TP-Link account email: ").strip()
    password = getpass.getpass("Password (hidden): ")
    print(f"password length {len(password)}, leading/trailing spaces: {password != password.strip()}")
    emails = dict.fromkeys([email, email.lower()])
    for host in hosts:
        for e in emails:
            for lv in (2, 1):
                result = await attempt(host, Credentials(e, password), lv)
                print(f"  {host}  klap v{lv}  {'lowercase ' if e != email else ''}email: {result}")


if __name__ == "__main__":
    asyncio.run(main())
