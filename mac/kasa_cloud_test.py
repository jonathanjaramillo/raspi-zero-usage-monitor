#!/usr/bin/env python3
"""List Kasa devices via the TP-Link cloud (read-only). Prompts; nothing is saved.

    uv run --with tplink-cloud-api python3 mac/kasa_cloud_test.py
"""
import asyncio
import getpass

from tplinkcloud import TPLinkDeviceManager


async def main():
    email = input("Kasa / TP-Link account email: ").strip()
    password = getpass.getpass("Password (hidden): ")
    mgr = TPLinkDeviceManager(prefetch=False, cache_devices=False, include_tapo=False)
    result = mgr._kasa_api.login(
        email, password,
        mfa_callback=lambda kind, who: input(f"MFA code sent to {who} ({kind}): ").strip(),
    )
    if not (result or {}).get("token"):  # the library returns error dicts instead of raising
        print(f"login failed: {(result or {}).get('errorMsg')} (code {(result or {}).get('errorCode')}, "
              f"{(result or {}).get('remainAttempts')} attempts left before a lockout)")
        return
    mgr.set_auth_token(result["token"])
    mgr.set_refresh_token(result.get("refreshToken"))
    print("login OK")
    devices = await mgr.get_devices()
    print(f"{len(devices)} devices:")
    for d in devices:
        info = d.device_info
        try:
            sysinfo = await d._pass_through_request("system", "get_sysinfo", None) or {}
            light = sysinfo.get("light_state", {})
            state = "on" if light.get("on_off") else "off" if light else f"relay={sysinfo.get('relay_state')}"
        except Exception as e:
            state = f"? ({type(e).__name__})"
        print(f"  {info.alias!r:28} {info.device_model:12} online={info.status} {state}")


if __name__ == "__main__":
    asyncio.run(main())
