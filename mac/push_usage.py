#!/usr/bin/env python3
"""Fetch Claude Code, Antigravity (Gemini), and ChatGPT (Codex) usage limits on this Mac and push them to the Pi.

Uses the logins Claude Code, Antigravity CLI (agy), and Codex CLI already have
here; no tokens leave the Mac, only percentages and reset times. Stdlib only.

    python3 push_usage.py            # fetch + push to the Pi
    python3 push_usage.py --print    # fetch + print, don't push
    python3 push_usage.py --dump     # also print the raw API responses

If a provider fails or changes its response shape, its row on the display shows
the error instead.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone

PI_HOST = "pi"
REMOTE_PATH = ".local/state/usage_monitor/usage.json"  # relative to the Pi user's home
CLAUDE_CACHE = os.path.expanduser("~/Library/Caches/usage-monitor-claude.json")
CLAUDE_MIN_INTERVAL = 300  # seconds; the usage endpoint 429s if polled every minute
GEMINI_CACHE = os.path.expanduser("~/Library/Caches/usage-monitor-gemini.json")
GEMINI_MIN_INTERVAL = 120  # seconds; avoid spawning agy every minute
CHATGPT_AUTH = os.path.expanduser("~/.codex/auth.json")
CHATGPT_CACHE = os.path.expanduser("~/Library/Caches/usage-monitor-chatgpt.json")
CHATGPT_MIN_INTERVAL = 180  # seconds


def http_json(url, headers):
    req = urllib.request.Request(url, headers={"Accept": "application/json", **headers})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"HTTP {e.code}") from None


def to_iso(value):
    """Accept ISO strings or unix seconds; return ISO 8601 UTC (or None)."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value, timezone.utc).isoformat()
    return str(value)


def cached_fetch(cache_path, min_interval, fetch, dump):
    """Rate-limited wrapper: query at most every min_interval, else reuse the
    last good result (also on errors, so a transient failure doesn't blank the display)."""
    cached = None
    try:
        with open(cache_path) as f:
            cached = json.load(f)
    except (OSError, ValueError):
        pass
    now = datetime.now().timestamp()
    if cached and not dump and now - cached["tried_at"] < min_interval:
        return cached["windows"]
    try:
        windows = fetch(dump)
    except Exception:
        if cached:
            cached["tried_at"] = now  # back off before retrying
            with open(cache_path, "w") as f:
                json.dump(cached, f)
            return cached["windows"]
        raise
    os.makedirs(os.path.dirname(cache_path), exist_ok=True)
    with open(cache_path, "w") as f:
        json.dump({"tried_at": now, "windows": windows}, f)
    return windows


def claude(dump):
    return cached_fetch(CLAUDE_CACHE, CLAUDE_MIN_INTERVAL, claude_fetch, dump)


def claude_fetch(dump):
    """Claude Code's /usage data: 5-hour and 7-day utilization."""
    raw = subprocess.run(
        ["security", "find-generic-password", "-s", "Claude Code-credentials", "-w"],
        capture_output=True, text=True,
    )
    if raw.returncode != 0:
        raise RuntimeError("no Claude Code login in keychain")
    token = json.loads(raw.stdout)["claudeAiOauth"]["accessToken"]
    data = http_json(
        "https://api.anthropic.com/api/oauth/usage",
        {"Authorization": f"Bearer {token}", "anthropic-beta": "oauth-2025-04-20",
         # this endpoint 429s unfamiliar User-Agents; it accepts Claude Code's
         "User-Agent": "claude-code/2.1.0"},
    )
    if dump:
        print("claude:", json.dumps(data, indent=2), file=sys.stderr)
    windows = []
    for key, label in (("five_hour", "5h"), ("seven_day", "wk")):
        w = data.get(key)
        if w:
            windows.append({"label": label, "used_pct": float(w.get("utilization") or 0),
                            "resets_at": to_iso(w.get("resets_at"))})
    return windows


def gemini(dump):
    return cached_fetch(GEMINI_CACHE, GEMINI_MIN_INTERVAL, gemini_fetch, dump)


def gemini_fetch(dump):
    """Antigravity CLI's /usage data for Gemini models: 5-hour and weekly utilization."""
    agy = os.environ.get("AGY_BIN") or shutil.which("agy") or os.path.expanduser("~/.local/bin/agy")
    if not os.path.isfile(agy):
        raise RuntimeError("agy CLI not found")
    res = subprocess.run(
        [agy, "-p", "/usage", "--output-format", "json"],
        capture_output=True, text=True, timeout=30,
    )
    if res.returncode != 0:
        lines = (res.stderr or res.stdout).strip().splitlines()
        raise RuntimeError(lines[-1] if lines else f"agy exit {res.returncode}")
    data = json.loads(res.stdout)
    if dump:
        print("gemini:", json.dumps(data, indent=2), file=sys.stderr)
    if data.get("status") != "SUCCESS":
        raise RuntimeError(data.get("error") or f"agy status {data.get('status')}")
    groups = ((data.get("command") or {}).get("data") or {}).get("groups") or []
    group = next((g for g in groups if "gemini" in (g.get("name") or "").lower()), None)
    if not group:
        raise RuntimeError("no Gemini quota group in agy /usage")
    by_window = {b.get("window"): b for b in group.get("buckets") or []}
    windows = []
    for key, label in (("5h", "5h"), ("weekly", "wk")):
        b = by_window.get(key)
        if not b:
            continue
        rem = b.get("remaining_fraction")
        used_pct = max(0.0, min(100.0, (1.0 - float(rem if rem is not None else 1.0)) * 100.0))
        reset = to_iso(b.get("reset_time"))
        if reset and reset.startswith("1970-01-01"):
            reset = None  # untouched buckets report unix epoch; leave countdown blank
        windows.append({"label": label, "used_pct": used_pct, "resets_at": reset})
    return windows


def chatgpt(dump):
    return cached_fetch(CHATGPT_CACHE, CHATGPT_MIN_INTERVAL, chatgpt_fetch, dump)


def chatgpt_fetch(dump):
    """ChatGPT / Codex usage limits: 5-hour (primary) and weekly (secondary) utilization."""
    try:
        with open(CHATGPT_AUTH) as f:
            auth = json.load(f)
    except (OSError, ValueError):
        raise RuntimeError("no Codex login in ~/.codex/auth.json") from None
    tokens = auth.get("tokens") or {}
    token = tokens.get("access_token")
    if not token:
        raise RuntimeError("no access_token in ~/.codex/auth.json")
    headers = {"Authorization": f"Bearer {token}", "User-Agent": "codex-cli/0.1"}
    if tokens.get("account_id"):
        headers["ChatGPT-Account-Id"] = tokens["account_id"]
    data = http_json("https://chatgpt.com/backend-api/wham/usage", headers)
    if dump:
        print("chatgpt:", json.dumps(data, indent=2), file=sys.stderr)
    rate_limit = data.get("rate_limit") or {}
    windows = []
    for key, default_label in (("primary_window", "5h"), ("secondary_window", "wk")):
        w = rate_limit.get(key)
        if not w:
            continue
        secs = w.get("limit_window_seconds")
        label = "5h" if secs == 18000 else "wk" if secs == 604800 else default_label
        used_pct = max(0.0, min(100.0, float(w.get("used_percent") or 0)))
        windows.append({"label": label, "used_pct": used_pct,
                        "resets_at": to_iso(w.get("reset_at"))})
    return windows


def collect(dump):
    providers = []
    for name, fetch in (("Claude", claude), ("Gemini", gemini), ("ChatGPT", chatgpt)):
        try:
            providers.append({"name": name, "error": None, "windows": fetch(dump)})
        except Exception as e:  # keep the other provider's data
            providers.append({"name": name, "error": str(e)[:80], "windows": []})
    return {"updated_at": datetime.now(timezone.utc).isoformat(), "providers": providers}


def push(payload):
    remote_dir = os.path.dirname(REMOTE_PATH)
    cmd = f"mkdir -p {remote_dir} && cat > {REMOTE_PATH}.tmp && mv {REMOTE_PATH}.tmp {REMOTE_PATH}"
    subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", PI_HOST, cmd],
                   input=json.dumps(payload).encode(), check=True, timeout=30)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--print", action="store_true", help="print instead of pushing")
    ap.add_argument("--dump", action="store_true", help="print raw API responses to stderr")
    args = ap.parse_args()
    payload = collect(args.dump)
    if args.print:
        print(json.dumps(payload, indent=2))
        return
    push(payload)
    errs = [p["name"] for p in payload["providers"] if p["error"]]
    print(f"{datetime.now():%H:%M:%S} pushed" + (f" (errors: {', '.join(errs)})" if errs else ""))


if __name__ == "__main__":
    main()
