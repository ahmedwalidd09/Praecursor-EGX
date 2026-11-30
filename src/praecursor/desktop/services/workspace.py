"""Read-only workspace snapshot service with fast cache loading and background sync."""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from praecursor.core.sessions import completed_session
from praecursor.desktop.services.settings import cache_dir, repo_root_if_present

_LOG = logging.getLogger("praecursor.desktop.workspace")


def _extract_projected_snapshot(state: dict[str, Any], *, cached: bool) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    expected = completed_session(now).isoformat()
    data = state.get("data") or {}
    stale = (
        state.get("feature_session") != expected
        or str(data.get("price_session") or "") < expected
    )
    return dict(
        data,
        expected_session=expected,
        source_mode="Cached cloud snapshot" if cached else "Cloud snapshot",
        snapshot_at=state.get("generated_at"),
        run_id=state.get("run_id"),
        feature_session=state.get("feature_session"),
        verified_through=state.get("verified_through"),
        verification_updated_at=state.get("verification_updated_at"),
        selection_policy=state.get("selection_policy"),
        plan_versions=state.get("plan_versions", {}),
        partial_failures=state.get("partial_failures", []),
        stale=stale,
    )


class WorkspaceDataService:
    """Thread-safe wrapper over WorkspaceFeed + fast startup cache reads."""

    def __init__(self, cache_path: Path | None = None, local_db: Path | None = None) -> None:
        self.cache_path = cache_path or (cache_dir() / "workspace_snapshot.json")
        self._local_db = local_db
        self._feed = None

    def _resolve_local_db(self) -> Path | None:
        if self._local_db is not None:
            return self._local_db if self._local_db.exists() else None
        if os.environ.get("PRAECURSOR_DISABLE_LOCAL_DB") == "1":
            return None
        root = repo_root_if_present()
        if root is not None:
            candidate = root / "database" / "praecursor.db"
            if candidate.exists():
                return candidate
        return None

    def read_cached_only(self) -> dict[str, Any] | None:
        """Fast synchronous cache read on startup without importing pandas/sklearn or touching network."""
        if not self.cache_path.is_file():
            return None
        try:
            raw = json.loads(self.cache_path.read_text(encoding="utf-8"))
        except Exception as exc:
            _LOG.warning("Cached workspace snapshot unreadable: %s", exc)
            return None
        if not isinstance(raw, dict) or not isinstance(raw.get("data"), dict):
            return None
        return _extract_projected_snapshot(raw, cached=True)

    def fetch_snapshot(self, *, force: bool = False) -> dict[str, Any]:
        """Synchronize cloud snapshot via WorkspaceFeed in a background worker thread."""
        from praecursor.reporting.workspace_snapshot import WorkspaceFeed

        if self._feed is None or self._feed.cache_path != self.cache_path:
            self._feed = WorkspaceFeed(self.cache_path)
        if force:
            with self._feed.lock:
                self._feed.next_check = 0
        local_db = self._resolve_local_db()
        snapshot = self._feed.read(local_database=local_db)
        _LOG.info(
            "Workspace refresh complete (source=%s, signals=%s, stale=%s)",
            snapshot.get("source_mode"),
            len(snapshot.get("signals") or []),
            snapshot.get("stale"),
        )
        return snapshot

    def clear_cache(self) -> None:
        """Remove cached snapshot JSON safely."""
        if self.cache_path.exists():
            self.cache_path.unlink(missing_ok=True)
        if self._feed is not None:
            with self._feed.lock:
                self._feed.state = None
                self._feed.next_check = 0
