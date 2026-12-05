"""Cairo end-of-day policy and exchange closure overrides.

16:00 Cairo is a conservative publication cutoff, not a claimed exchange close.
Verified closure dates can be maintained in config/market_closures.json.
Historical evaluation uses observed market-wide sessions instead of guessing holidays.
"""
from datetime import datetime, date, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
import json

CAIRO = ZoneInfo("Africa/Cairo")
PUBLICATION_CUTOFF = time(16)
_CLOSURE_CACHE: dict[tuple[str, int, int], tuple[frozenset[str], dict]] = {}


def market_closures_path() -> Path:
    """Return the configured market closures manifest path."""
    return Path(__file__).resolve().parents[3] / "config" / "market_closures.json"


def _parse_market_closures(raw) -> tuple[frozenset[str], dict]:
    if isinstance(raw, list):
        entries = [{"date": item} if isinstance(item, str) else item for item in raw]
        meta = {"verified_through": None, "authoritative_source": None, "count": len(entries)}
    elif isinstance(raw, dict):
        entries = raw.get("closures")
        if not isinstance(entries, list):
            raise ValueError("market_closures.json object must contain a 'closures' list")
        meta = {
            "verified_through": raw.get("verified_through"),
            "authoritative_source": raw.get("authoritative_source"),
            "count": len(entries),
        }
    else:
        raise ValueError("market_closures.json must be a JSON list or manifest object")

    dates: set[str] = set()
    for entry in entries:
        raw_date = entry if isinstance(entry, str) else entry.get("date") if isinstance(entry, dict) else None
        if not isinstance(raw_date, str):
            raise ValueError(f"Invalid market closure entry: {entry!r}")
        parsed = date.fromisoformat(raw_date.strip())
        dates.add(parsed.isoformat())

    meta["count"] = len(dates)
    return frozenset(dates), meta


def _read_market_closures(path: Path | None = None) -> tuple[frozenset[str], dict]:
    target = path or market_closures_path()
    if not target.exists():
        return frozenset(), {"verified_through": None, "authoritative_source": None, "count": 0}
    stat = target.stat()
    cache_key = (str(target.resolve()), stat.st_mtime_ns, stat.st_size)
    cached = _CLOSURE_CACHE.get(cache_key)
    if cached is not None:
        return cached
    raw = json.loads(target.read_text(encoding="utf-8"))
    parsed = _parse_market_closures(raw)
    _CLOSURE_CACHE[cache_key] = parsed
    return parsed


def load_market_closures(path: Path | None = None) -> frozenset[str]:
    """Load validated ISO closure dates from config/market_closures.json."""
    dates, _ = _read_market_closures(path)
    return dates


def load_market_closure_metadata(path: Path | None = None) -> dict:
    """Return metadata (count, verified_through, authoritative_source) for configured closures."""
    _, meta = _read_market_closures(path)
    return dict(meta)


def is_session(day: date):
    closures = load_market_closures()
    return day.weekday() not in (4, 5) and day.isoformat() not in closures


def completed_session(now=None):
    now = (now or datetime.now(CAIRO)).astimezone(CAIRO)
    day = now.date()
    if now.time() < PUBLICATION_CUTOFF:
        day -= timedelta(days=1)
    while not is_session(day):
        day -= timedelta(days=1)
    return day


def next_session(day: date):
    day += timedelta(days=1)
    while not is_session(day):
        day += timedelta(days=1)
    return day


def add_sessions(anchor: date, count: int, *, closures: frozenset[str] | None = None) -> date:
    """Advance an anchor date by ``count`` EGX Sun-Thu trading sessions, skipping closures."""
    if isinstance(count, bool) or not isinstance(count, int) or count < 0:
        raise ValueError(f"count must be a non-negative integer, got {count!r}")
    if count == 0:
        return anchor
    active_closures = load_market_closures() if closures is None else closures
    day = anchor
    remaining = count
    while remaining > 0:
        day += timedelta(days=1)
        if day.weekday() not in (4, 5) and day.isoformat() not in active_closures:
            remaining -= 1
    return day


def session_horizon(feature_session: str, length: int):
    """Configured session dates after a saved feature date, in order."""
    day = date.fromisoformat(feature_session)
    dates = []
    for _ in range(length):
        day = next_session(day)
        dates.append(day.isoformat())
    return dates
