"""Read-only GitHub Actions cloud workflow run inspector for Operations."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

from praecursor.desktop.services.settings import cache_dir
from praecursor.desktop.widgets.session_strip import format_cairo_stamp

_LOG = logging.getLogger("praecursor.desktop.operations")
REPO = "ahmedwalidd09/Praecursor-EGX"
CAIRO = ZoneInfo("Africa/Cairo")
_DOW_NAMES = ("Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat")

WORKFLOW_CATALOG: tuple[dict[str, Any], ...] = (
    {
        "file": "daily_scan.yml",
        "name": "Daily Scan & Snapshot",
        "crons": ("30 18 * * 6,0,1,2,3",),
        "event_label": "Sat–Wed 18:30 UTC",
        "purpose": "Collect EGX daily OHLCV, score candidates, publish release DB & alert shortlist",
    },
    {
        "file": "model_learning.yml",
        "name": "Outcome Verification & Learning",
        "crons": ("15 17 * * 0-4",),
        "event_label": "Sun–Thu 17:15 UTC",
        "purpose": "Evaluate target outcomes, update calibration, and publish validated models",
    },
    {
        "file": "disclosures.yml",
        "name": "EGX Disclosures Monitor",
        "crons": ("12 6-17 * * 0-4",),
        "event_label": "Sun–Thu :12 past 06–17 UTC",
        "purpose": "Fetch exchange announcements and corporate filings",
    },
    {
        "file": "news.yml",
        "name": "News Feed Collector",
        "crons": ("20 6,12,18 * * *",),
        "event_label": "Daily 06:20, 12:20, 18:20 UTC",
        "purpose": "Collect permitted Egyptian market RSS/regulator headlines for release asset",
    },
    {
        "file": "weekly_review.yml",
        "name": "Weekly Research & Indicator Study",
        "crons": ("15 20 * * 4", "15 8 * * 5"),
        "event_label": "Thu 20:15 UTC & Fri 08:15 UTC",
        "purpose": "Run weekly performance attribution and versioned indicator study",
    },
    {
        "file": "automation_watchdog.yml",
        "name": "Cloud Automation Watchdog",
        "crons": ("45 21-23 * * *",),
        "event_label": "Daily 21:45–23:45 UTC",
        "purpose": "Verify daily cloud pipeline completion and freshness",
    },
    {
        "file": "desktop_checks.yml",
        "name": "Desktop Verification CI",
        "crons": (),
        "event_label": "On push / pull request",
        "purpose": "Run desktop unit/UI tests and Windows packaging verification",
    },
)


def _expand_cron_field(expr: str, minimum: int, maximum: int) -> set[int]:
    if expr.strip() == "*":
        return set(range(minimum, maximum + 1))
    values: set[int] = set()
    for part in expr.split(","):
        part = part.strip()
        if not part:
            continue
        step = 1
        if "/" in part:
            part, step_s = part.split("/", 1)
            step = max(1, int(step_s))
        if part == "*":
            lo, hi = minimum, maximum
        elif "-" in part:
            lo_s, hi_s = part.split("-", 1)
            lo, hi = int(lo_s), int(hi_s)
        else:
            lo = hi = int(part)
        for v in range(lo, hi + 1, step):
            if minimum <= v <= maximum:
                values.add(v)
    return values


def parse_utc_cron(cron_expr: str) -> tuple[set[int], set[int], set[int]]:
    """Parse minute, hour, and GitHub-style day-of-week (0=Sun..6=Sat) from a 5-field UTC cron."""
    fields = cron_expr.split()
    if len(fields) != 5:
        raise ValueError(f"Expected 5-field cron, got: {cron_expr!r}")
    minutes = _expand_cron_field(fields[0], 0, 59)
    hours = _expand_cron_field(fields[1], 0, 23)
    dows_raw = _expand_cron_field(fields[4], 0, 7)
    dows = {(0 if d == 7 else d) for d in dows_raw}
    return minutes, hours, dows


def next_cairo_occurrence(crons: tuple[str, ...], ref_utc: datetime | None = None) -> datetime | None:
    """Return the next scheduled UTC cron fire time converted accurately to Africa/Cairo."""
    if not crons:
        return None
    now = (ref_utc or datetime.now(timezone.utc)).astimezone(timezone.utc)
    start_hour = now.replace(minute=0, second=0, microsecond=0)
    parsed = [parse_utc_cron(expr) for expr in crons]
    best: datetime | None = None
    for minutes, hours, dows in parsed:
        for hour_offset in range(0, 24 * 8):
            cand_hour = start_hour + timedelta(hours=hour_offset)
            cron_dow = (cand_hour.weekday() + 1) % 7
            if cand_hour.hour not in hours or cron_dow not in dows:
                continue
            for minute in sorted(minutes):
                cand_utc = cand_hour.replace(minute=minute)
                if cand_utc >= now:
                    if best is None or cand_utc < best:
                        best = cand_utc
                    break
            if best is not None and cand_hour > best:
                break
    return best.astimezone(CAIRO) if best is not None else None


def format_cairo_schedule_window(crons: tuple[str, ...], ref_utc: datetime | None = None) -> str:
    """Describe scheduled target windows in Africa/Cairo for the reference date's DST offset."""
    if not crons:
        return "On push / pull request (CI)"
    ref = (ref_utc or datetime.now(timezone.utc)).astimezone(timezone.utc)
    day_start = ref.replace(hour=0, minute=0, second=0, microsecond=0)
    slots: list[str] = []
    cairo_dows: list[str] = []
    tz_tag = ref.astimezone(CAIRO).tzname() or "Cairo"
    for expr in crons:
        minutes, hours, dows = parse_utc_cron(expr)
        sorted_m = sorted(minutes)
        sorted_h = sorted(hours)
        # Convert representative UTC slots on the next matching day(s) to Africa/Cairo
        sample_days = []
        for dow in sorted(dows):
            cur_dow = (day_start.weekday() + 1) % 7
            delta = (dow - cur_dow) % 7
            sample_days.append(day_start + timedelta(days=delta))
        if not sample_days:
            continue
        rep_day = sample_days[0]
        if len(sorted_h) > 3 and len(sorted_m) == 1:
            first_c = rep_day.replace(hour=sorted_h[0], minute=sorted_m[0]).astimezone(CAIRO)
            last_c = rep_day.replace(hour=sorted_h[-1], minute=sorted_m[0]).astimezone(CAIRO)
            slots.append(f":{sorted_m[0]:02d} hourly {first_c.strftime('%H:%M')}–{last_c.strftime('%H:%M')}")
        else:
            for h in sorted_h:
                for m in sorted_m:
                    c_dt = rep_day.replace(hour=h, minute=m).astimezone(CAIRO)
                    slots.append(c_dt.strftime("%H:%M"))
        # Determine Cairo day names including any midnight rollover
        for d in sample_days:
            for h in (sorted_h[0], sorted_h[-1]):
                c_dt = d.replace(hour=h, minute=sorted_m[0]).astimezone(CAIRO)
                name = _DOW_NAMES[(c_dt.weekday() + 1) % 7]
                if name not in cairo_dows:
                    cairo_dows.append(name)
    days_txt = "Daily" if len(cairo_dows) == 7 else ", ".join(cairo_dows)
    return f"{days_txt} {', '.join(slots)} {tz_tag} (target window)"


class OperationsService:
    """Fetch public GitHub Actions workflow statuses without mutating remote state."""

    def __init__(self, cache_path: Path | None = None) -> None:
        self.cache_path = cache_path or (cache_dir() / "operations_runs.json")

    def read_cached_only(self) -> dict[str, Any]:
        if self.cache_path.is_file():
            try:
                raw = json.loads(self.cache_path.read_text(encoding="utf-8"))
                if isinstance(raw, dict) and isinstance(raw.get("rows"), list):
                    return dict(raw, status="Cached workflow runs")
            except Exception:
                pass
        return {
            "status": "Schedule reference (offline / unqueried)",
            "rows": self._merge_runs({}),
            "error": None,
        }

    def _github_json(self, url: str, max_bytes: int) -> dict[str, Any]:
        req = Request(
            url,
            headers={
                "Accept": "application/vnd.github+json",
                "User-Agent": "Praecursor-EGX-Desktop",
            },
        )
        with urlopen(req, timeout=10) as resp:
            raw = resp.read(max_bytes + 1)
        if len(raw) > max_bytes:
            raise ValueError(f"GitHub Actions API response exceeded {max_bytes} bytes")
        return json.loads(raw.decode("utf-8", errors="replace"))

    def fetch_runs(self) -> dict[str, Any]:
        url = f"https://api.github.com/repos/{REPO}/actions/runs?per_page=40"
        try:
            payload = self._github_json(url, 2 * 1024 * 1024)
        except (HTTPError, URLError, TimeoutError, OSError, ValueError, json.JSONDecodeError) as exc:
            _LOG.info("Operations GitHub API unavailable (%s); returning cached/schedule metadata.", exc)
            cached = self.read_cached_only()
            cached["error"] = f"GitHub Actions API unavailable: {exc}"
            return cached

        latest_by_file: dict[str, dict[str, Any]] = {}
        for run in payload.get("workflow_runs") or []:
            path = str(run.get("path") or "")
            filename = path.rsplit("/", 1)[-1]
            if filename and filename not in latest_by_file:
                latest_by_file[filename] = run

        # Query per-workflow latest run if omitted from recent 40 global runs
        for entry in WORKFLOW_CATALOG:
            wf_file = entry["file"]
            if wf_file in latest_by_file:
                continue
            try:
                wf_payload = self._github_json(
                    f"https://api.github.com/repos/{REPO}/actions/workflows/{wf_file}/runs?per_page=1",
                    256 * 1024,
                )
                runs = wf_payload.get("workflow_runs") or []
                if runs:
                    latest_by_file[wf_file] = runs[0]
            except (HTTPError, URLError, TimeoutError, OSError, ValueError, json.JSONDecodeError):
                continue

        rows = self._merge_runs(latest_by_file)
        result = {
            "status": "Live GitHub Actions",
            "queried_at": datetime.now(timezone.utc).isoformat(),
            "rows": rows,
            "error": None,
        }
        try:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            self.cache_path.write_text(json.dumps(result, indent=2), encoding="utf-8")
        except OSError:
            pass
        return result

    @staticmethod
    def _merge_runs(
        latest_by_file: dict[str, dict[str, Any]],
        *,
        ref_utc: datetime | None = None,
    ) -> list[dict[str, Any]]:
        now_utc = ref_utc or datetime.now(timezone.utc)
        rows: list[dict[str, Any]] = []
        for entry in WORKFLOW_CATALOG:
            crons = tuple(entry.get("crons") or ())
            next_dt = next_cairo_occurrence(crons, now_utc)
            next_txt = (
                f"{next_dt.strftime('%d %b %Y %H:%M')} {next_dt.tzname() or 'Cairo'}"
                if next_dt is not None
                else "Event-driven"
            )
            run = latest_by_file.get(entry["file"])
            if run:
                conclusion = run.get("conclusion") or run.get("status") or "unknown"
                started = format_cairo_stamp(run.get("run_started_at") or run.get("created_at"))
                run_id = str(run.get("id") or "—")
                head_sha = str(run.get("head_sha") or "")[:7] or "—"
                run_url = str(run.get("html_url") or "")
            else:
                conclusion = "Unknown"
                started = "—"
                run_id = "—"
                head_sha = "—"
                run_url = f"https://github.com/{REPO}/actions/workflows/{entry['file']}"
            rows.append(
                {
                    "workflow": entry["name"],
                    "file": entry["file"],
                    "schedule": format_cairo_schedule_window(crons, now_utc),
                    "next_due": next_txt,
                    "purpose": entry["purpose"],
                    "last_run": started,
                    "status": str(conclusion),
                    "run_id": run_id,
                    "commit": head_sha,
                    "url": run_url,
                }
            )
        return rows
