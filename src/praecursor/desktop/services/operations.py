"""Read-only GitHub Actions cloud workflow run inspector for Operations."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from praecursor.desktop.services.settings import cache_dir
from praecursor.desktop.widgets.session_strip import format_cairo_stamp

_LOG = logging.getLogger("praecursor.desktop.operations")
REPO = "ahmedwalidd09/Praecursor-EGX"

WORKFLOW_CATALOG: tuple[dict[str, str], ...] = (
    {
        "file": "daily_scan.yml",
        "name": "Daily Scan & Snapshot",
        "schedule_cairo": "Sun–Thu 15:40, 16:40, 17:40 EET",
        "purpose": "Collect EGX daily OHLCV, score candidates, publish release DB & alert shortlist",
    },
    {
        "file": "model_learning.yml",
        "name": "Outcome Verification & Learning",
        "schedule_cairo": "Sun–Thu 16:35 & 18:10 EET",
        "purpose": "Evaluate target outcomes, update calibration, and publish validated models",
    },
    {
        "file": "disclosures.yml",
        "name": "EGX Disclosures Monitor",
        "schedule_cairo": "Every 15 min (Sun–Thu market hours)",
        "purpose": "Fetch exchange announcements and corporate filings",
    },
    {
        "file": "news.yml",
        "name": "News Feed Collector",
        "schedule_cairo": "Hourly + market close windows",
        "purpose": "Collect permitted Egyptian market RSS/regulator headlines for release asset",
    },
    {
        "file": "weekly_review.yml",
        "name": "Weekly Research & Indicator Study",
        "schedule_cairo": "Friday 19:00 EET",
        "purpose": "Run weekly performance attribution and versioned indicator study",
    },
    {
        "file": "automation_watchdog.yml",
        "name": "Cloud Automation Watchdog",
        "schedule_cairo": "Daily 19:15 EET",
        "purpose": "Verify daily cloud pipeline completion and freshness",
    },
    {
        "file": "desktop_checks.yml",
        "name": "Desktop Verification CI",
        "schedule_cairo": "On push / pull request",
        "purpose": "Run desktop unit/UI tests and Windows packaging verification",
    },
)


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

    def fetch_runs(self) -> dict[str, Any]:
        url = f"https://api.github.com/repos/{REPO}/actions/runs?per_page=50"
        req = Request(
            url,
            headers={
                "Accept": "application/vnd.github+json",
                "User-Agent": "Praecursor-EGX-Desktop",
            },
        )
        try:
            with urlopen(req, timeout=8) as resp:
                payload = json.loads(resp.read(512 * 1024).decode("utf-8", errors="replace"))
        except (HTTPError, URLError, TimeoutError, OSError, ValueError) as exc:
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

        rows = self._merge_runs(latest_by_file)
        result = {
            "status": "Live GitHub Actions",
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
    def _merge_runs(latest_by_file: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for entry in WORKFLOW_CATALOG:
            run = latest_by_file.get(entry["file"])
            if run:
                conclusion = run.get("conclusion") or run.get("status") or "unknown"
                started = format_cairo_stamp(run.get("run_started_at") or run.get("created_at"))
                run_id = str(run.get("id") or "—")
                run_url = str(run.get("html_url") or "")
            else:
                conclusion = "Not queried"
                started = "—"
                run_id = "—"
                run_url = f"https://github.com/{REPO}/actions/workflows/{entry['file']}"
            rows.append(
                {
                    "workflow": entry["name"],
                    "file": entry["file"],
                    "schedule": entry["schedule_cairo"],
                    "purpose": entry["purpose"],
                    "last_run": started,
                    "status": str(conclusion),
                    "run_id": run_id,
                    "url": run_url,
                }
            )
        return rows
