"""Kasa bulb groups, driven from a background asyncio loop.

The display loop is synchronous, so all bulb I/O runs on a private event loop
thread. Two backends share the group logic:

  local  python-kasa talking to each bulb on the LAN (fast, needs the bulbs to
         accept the account credentials locally)
  cloud  the TP-Link cloud, like the phone app (works whenever the app does)

One-time cloud login (handles MFA, saves a refresh token):
    ~/dev/venv/bin/python lights.py login
"""
import asyncio
import json
import logging
import os
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger(__name__)

CLOUD_STATE = Path.home() / ".config/usage_monitor/kasa_cloud.json"
SECRETS = Path.home() / ".config/usage_monitor/secrets.toml"


@dataclass
class Group:
    name: str
    bulbs: list = field(default_factory=list)  # Kasa aliases
    on: bool | None = None  # None = no member reachable
    pending: bool = False


class Lights:
    def __init__(self, backend, groups_cfg, on_change, poll_seconds=30):
        self.backend = backend
        self.groups_cfg = groups_cfg
        self.poll_seconds = poll_seconds
        self.on_change = on_change
        self.bulbs = {}  # alias.casefold() -> (alias, is_on | None)
        self.groups = []
        self.status = "connecting..."
        self._lock = threading.Lock()
        self._loop = asyncio.new_event_loop()
        threading.Thread(target=self._loop.run_forever, daemon=True).start()
        asyncio.run_coroutine_threadsafe(self._run(), self._loop)

    # -- called from the display thread ------------------------------------

    def snapshot(self):
        with self._lock:
            return [Group(g.name, g.bulbs, g.on, g.pending) for g in self.groups], self.status

    def toggle(self, index):
        with self._lock:
            if index >= len(self.groups) or self.groups[index].pending:
                return
            g = self.groups[index]
            target = not g.on
            g.on, g.pending = target, True  # optimistic; confirmed after the bulbs reply
        asyncio.run_coroutine_threadsafe(self._set(g, target), self._loop)

    # -- event loop side ---------------------------------------------------

    async def _run(self):
        self._io = asyncio.Lock()  # serialize polling and toggles
        while True:
            async with self._io:
                try:
                    self.bulbs = await self.backend.refresh()
                except Exception as e:
                    log.warning("lights refresh failed: %s", e)
                self._update_groups()
            self.on_change()
            await asyncio.sleep(self.poll_seconds)

    async def _set(self, group, target):
        async with self._io:
            members = [b for b in group.bulbs if b.casefold() in self.bulbs]
            try:
                self.bulbs.update(await self.backend.set(members, target))
            except Exception as e:
                log.warning("lights set %r failed: %s", group.name, e)
            with self._lock:
                group.pending = False
            self._update_groups()
        self.on_change()

    def _update_groups(self):
        with self._lock:
            old = {g.name: g for g in self.groups}
            if self.groups_cfg:
                cfg = [(g["name"], list(g.get("bulbs", []))) for g in self.groups_cfg]
            else:  # no groups configured: one button per bulb
                cfg = sorted((alias, [alias]) for alias, _ in self.bulbs.values())
            self.groups = []
            for name, bulbs in cfg:
                g = Group(name, bulbs)
                if name in old and old[name].pending:
                    g.on, g.pending = old[name].on, True
                else:
                    states = [self.bulbs[b.casefold()][1] for b in bulbs if b.casefold() in self.bulbs]
                    known = [s for s in states if s is not None]
                    g.on = any(known) if known else None
                self.groups.append(g)
            self.status = self.backend.status


# -- local backend (python-kasa) ----------------------------------------------


class LocalBackend:
    def __init__(self, hosts, username, password, poll_seconds=30):
        from kasa import Credentials

        self.hosts = list(hosts)
        self.creds = Credentials(username, password) if username else None
        self.poll_seconds = poll_seconds
        self.devices = {}  # host -> Device
        self._retry = {}  # host -> (next attempt time, backoff seconds)
        self.status = "connecting..."

    async def refresh(self):
        await self._connect_missing()
        devs = list(self.devices.values())
        results = await asyncio.gather(*(d.update() for d in devs), return_exceptions=True)
        for d, r in zip(devs, results):
            if isinstance(r, Exception):
                log.warning("kasa %s update failed: %s", d.host, r)
                self.devices.pop(d.host, None)  # reconnect next poll
        n = len(self.devices)
        self.status = ("" if n == len(self.hosts) else f"{n}/{len(self.hosts)} bulbs") if n else \
            "no bulbs reachable" + ("" if self.creds else " (no credentials)")
        return {(d.alias or "").casefold(): (d.alias, d.is_on) for d in self.devices.values()}

    async def set(self, aliases, on):
        wanted = {a.casefold() for a in aliases}
        devs = [d for d in self.devices.values() if (d.alias or "").casefold() in wanted]
        results = await asyncio.gather(*((d.turn_on() if on else d.turn_off()) for d in devs),
                                       return_exceptions=True)
        for d, r in zip(devs, results):
            if isinstance(r, Exception):
                log.warning("kasa %s turn_%s failed: %s", d.host, "on" if on else "off", r)
        await asyncio.gather(*(d.update() for d in devs), return_exceptions=True)
        return {(d.alias or "").casefold(): (d.alias, d.is_on) for d in devs}

    async def _connect_missing(self):
        from kasa import Discover

        async def connect(host):
            try:
                dev = await Discover.discover_single(host, credentials=self.creds, discovery_timeout=3, timeout=5)
                if dev:
                    await dev.update()
                    log.info("kasa %s: %r", host, dev.alias)
                    return host, dev
            except Exception as e:  # unreachable, bad creds, ...
                log.warning("kasa %s: %s", host, e)
            return host, None

        # Failed handshakes leak a session inside python-kasa, so back off per host.
        now = time.monotonic()
        missing = [h for h in self.hosts
                   if h not in self.devices and self._retry.get(h, (0, 0))[0] <= now]
        for host, dev in await asyncio.gather(*(connect(h) for h in missing)):
            if dev:
                self.devices[host] = dev
                self._retry.pop(host, None)
            else:
                backoff = min(self._retry.get(host, (0, self.poll_seconds / 2))[1] * 2, 600)
                self._retry[host] = (now + backoff, backoff)


# -- cloud backend (tplink-cloud-api) -----------------------------------------

LIGHTING = "smartlife.iot.smartbulb.lightingservice"
DEVICE_LIST_TTL = 600  # seconds between re-fetching the cloud device list


class CloudLoginError(Exception):
    pass


def _load_state():
    try:
        return json.loads(CLOUD_STATE.read_text())
    except (OSError, ValueError):
        return {}


def _save_state(state):
    CLOUD_STATE.parent.mkdir(parents=True, exist_ok=True)
    tmp = CLOUD_STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state))
    os.chmod(tmp, 0o600)
    tmp.replace(CLOUD_STATE)


def cloud_login(username, password, mfa_callback=None):
    """Full username/password login; saves tokens. Raises CloudLoginError."""
    from tplinkcloud.client import TPLinkApi

    state = _load_state()
    term_id = state.get("term_id") or str(uuid.uuid4())  # stable, so TP-Link sees one device
    api = TPLinkApi(cloud_type="kasa", term_id=term_id)

    def no_mfa(kind, who):
        raise CloudLoginError("MFA required: run `lights.py login` on the Pi")

    mfa_callback = mfa_callback or no_mfa
    result = api.login(username, password, mfa_callback=mfa_callback) or {}
    # The library compares error codes as ints but TP-Link sends strings, so its
    # own MFA branch never fires and errors come back as plain result dicts.
    if str(result.get("errorCode")) == "-20677":  # MFA on: ask TP-Link to email a code
        base = {"appType": api._app_type, "cloudUserName": username, "cloudPassword": password,
                "terminalUUID": term_id}
        sent = api._request_post_v2(api.host, "/api/v2/account/getEmailVC4TerminalMFA", base)
        if str(sent.error_code) != "0":
            raise CloudLoginError(f"couldn't send MFA email (code {sent.error_code})")
        code = mfa_callback("email", username)
        check = api._request_post_v2(api.host, "/api/v2/account/checkMFACodeAndLogin", {
            **base, "code": code, "MFAProcessId": result.get("MFAProcessId"), "MFAType": 1,
            "terminalBindEnabled": True, "refreshTokenNeeded": True,
        })
        result = check.result if isinstance(check.result, dict) else {}
        if str(check.error_code) != "0":
            result = {"errorCode": check.error_code, "errorMsg": getattr(check, "msg", None)}
    if not result.get("token"):
        raise CloudLoginError(f"{result.get('errorMsg') or 'login failed'} (code {result.get('errorCode')})")
    _save_state({"term_id": term_id, "host": api.host,
                 "token": result["token"], "refresh_token": result.get("refreshToken")})
    return api


class CloudBackend:
    def __init__(self):
        self.mgr = None
        self.devices = []  # tplinkcloud devices
        self.listed_at = 0.0
        self.login_failed = None  # don't retry bad credentials: TP-Link locks the account
        self.failed_token = None
        self.status = "connecting..."

    async def refresh(self):
        if self.login_failed and _load_state().get("token") != self.failed_token:  # `lights.py login` ran
            self.login_failed, self.mgr = None, None
        if self.login_failed:
            self.status = self.login_failed
            return {}
        try:
            await self._ensure_devices()
            states = await asyncio.gather(*(self._is_on(d) for d in self.devices))
        except CloudLoginError as e:
            self.failed_token = _load_state().get("token")
            self.login_failed = self.status = f"cloud: {e}"
            log.error("%s", self.status)
            return {}
        if self.devices and all(s is None for s in states):
            self.listed_at = 0  # token probably expired: re-list (refreshes the token) next poll
        bulbs = {d.get_alias().casefold(): (d.get_alias(), s) for d, s in zip(self.devices, states)}
        offline = sum(s is None for s in states)
        self.status = f"{offline} offline" if offline else ""
        return bulbs

    async def set(self, aliases, on):
        wanted = {a.casefold() for a in aliases}
        devs = [d for d in self.devices if d.get_alias().casefold() in wanted]
        req = {"on_off": 1 if on else 0, "transition_period": 0}
        results = await asyncio.gather(
            *(d._pass_through_request(LIGHTING, "transition_light_state", req) for d in devs),
            return_exceptions=True,
        )
        out = {}
        for d, r in zip(devs, results):
            if isinstance(r, Exception) or r is None:
                log.warning("cloud %r turn_%s failed: %s", d.get_alias(), "on" if on else "off", r)
                out[d.get_alias().casefold()] = (d.get_alias(), await self._is_on(d))
            else:
                out[d.get_alias().casefold()] = (d.get_alias(), bool(r.get("on_off")))  # type: ignore[union-attr]
        return out

    async def _is_on(self, dev):
        try:
            info = await dev._pass_through_request("system", "get_sysinfo", None)
        except Exception as e:
            log.warning("cloud %r: %s", dev.get_alias(), e)
            return None
        if not info:
            return None
        light = info.get("light_state")
        return bool(light.get("on_off")) if light else info.get("relay_state") == 1

    async def _ensure_devices(self):
        if self.mgr and self.devices and time.monotonic() - self.listed_at < DEVICE_LIST_TTL:
            return
        from tplinkcloud.exceptions import TPLinkTokenExpiredError

        if self.mgr is None:
            self.mgr = await asyncio.to_thread(self._make_manager)
        try:
            self.devices = await self.mgr.get_devices()  # refreshes an expired token itself
        except TPLinkTokenExpiredError:  # refresh token expired too
            _save_state({**_load_state(), "token": None, "refresh_token": None})
            raise CloudLoginError("session expired: run lights.py login") from None
        self.listed_at = time.monotonic()
        state = _load_state()
        if self.mgr.get_refresh_token() != state.get("refresh_token"):  # rotated: persist it
            _save_state({**state, "token": self.mgr.get_token(), "refresh_token": self.mgr.get_refresh_token()})
        log.info("cloud: %d devices: %s", len(self.devices), ", ".join(d.get_alias() for d in self.devices))

    def _make_manager(self):
        from tplinkcloud import TPLinkDeviceManager

        state = _load_state()
        if not state.get("token"):
            # Not auto-logging in: with MFA on, each attempt emails a code.
            raise CloudLoginError("not logged in: run lights.py login")
        mgr = TPLinkDeviceManager(prefetch=False, cache_devices=False, include_tapo=False,
                                  term_id=state["term_id"])
        mgr._kasa_api.host = state["host"]  # refresh_login posts to the regional server
        mgr.set_auth_token(state["token"])
        mgr.set_refresh_token(state.get("refresh_token"))
        return mgr


def make_lights(cfg, secrets, on_change):
    kasa_cfg, kasa_secrets = cfg.get("kasa", {}), secrets.get("kasa", {})
    user, pw = kasa_secrets.get("username") or None, kasa_secrets.get("password") or None
    poll = kasa_cfg.get("poll_seconds", 30)
    if kasa_cfg.get("mode", "local") == "cloud":
        backend = CloudBackend()
    else:
        backend = LocalBackend(kasa_cfg.get("hosts", []), user, pw, poll)
    return Lights(backend, cfg.get("groups", []), on_change, poll)


def _login_cli():
    """Interactive one-time cloud login on the Pi (prompts for an MFA code if needed)."""
    import tomllib

    try:
        kasa = tomllib.loads(SECRETS.read_text()).get("kasa", {})
    except OSError:
        kasa = {}
    import getpass

    user = kasa.get("username") or input("Kasa account email: ").strip()
    pw = kasa.get("password") or getpass.getpass("Password (hidden): ")
    try:
        cloud_login(user, pw, mfa_callback=lambda kind, who: input(f"Enter the code TP-Link emailed to {who}: ").strip())
    except Exception as e:  # CloudLoginError, or TPLinkAuthError from a wrong MFA code
        raise SystemExit(f"login failed: {e}")
    print(f"logged in; tokens saved to {CLOUD_STATE}")


if __name__ == "__main__":
    import sys

    if sys.argv[1:] == ["login"]:
        _login_cli()
    else:
        print(__doc__)
