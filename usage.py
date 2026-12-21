"""Read the usage.json pushed from the Mac (see mac/push_usage.py).

Schema:
    {"updated_at": ISO8601,
     "providers": [{"name": "Claude", "error": str|null,
                    "windows": [{"label": "5h"|"wk", "used_pct": 0-100,
                                 "resets_at": ISO8601|null}, ...]}, ...]}
"""
import json
from datetime import datetime
from pathlib import Path

USAGE_PATH = Path.home() / ".local/state/usage_monitor/usage.json"
STALE_AFTER = 5 * 60  # seconds; the Mac pushes every minute while awake
WINDOW_SECS = {"5h": 5 * 3600, "wk": 7 * 86400}


def load(path=USAGE_PATH):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return None


def mtime(path=USAGE_PATH):
    try:
        return Path(path).stat().st_mtime
    except OSError:
        return 0.0


def parse_time(iso):
    if not iso:
        return None
    try:
        return datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone()
    except ValueError:
        return None


def fmt_reset(iso, now):
    """'47m' / '3h12m' within a day, else weekday + hour like 'Thu 9am'."""
    t = parse_time(iso)
    if t is None:
        return ""
    secs = (t - now).total_seconds()
    if secs <= 0:
        return "now"
    if secs < 3600:
        return f"{int(secs // 60)}m"
    if secs < 86400:
        return f"{int(secs // 3600)}h{int(secs % 3600 // 60):02d}m"
    hour = t.strftime("%I%p").lstrip("0").lower()
    return f"{t.strftime('%a')} {hour}"


def elapsed_frac(label, iso, now):
    """Return 0.0..1.0 fraction elapsed in the window, or None if unknown."""
    total = WINDOW_SECS.get(label)
    t = parse_time(iso)
    if not total or t is None:
        return None
    rem = (t - now).total_seconds()
    return max(0.0, min(1.0, 1.0 - rem / total))


def fmt_age(iso, now):
    """Return (text, is_stale) for the updated_at timestamp."""
    t = parse_time(iso)
    if t is None:
        return "no data", True
    secs = max(0, (now - t).total_seconds())
    if secs < 90:
        text = "just now"
    elif secs < 3600:
        text = f"{int(secs // 60)}m ago"
    else:
        text = f"{int(secs // 3600)}h ago"
    return text, secs > STALE_AFTER
