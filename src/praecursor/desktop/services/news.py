"""News feed service wrapping cloud-first cache + provenance classification."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from praecursor.desktop.services.settings import cache_dir

_LOG = logging.getLogger("praecursor.desktop.news")


def safe_external_url(url: str | None) -> str | None:
    """Return url only if it is an http/https URL, else None."""
    if not url:
        return None
    try:
        parsed = urlparse(str(url).strip())
    except ValueError:
        return None
    if parsed.scheme in ("http", "https") and parsed.netloc:
        return parsed.geturl()
    return None


def contains_arabic(text: str | None) -> bool:
    """Detect whether text contains Arabic script characters for RTL layout selection."""
    if not text:
        return False
    return any("\u0600" <= ch <= "\u06FF" or "\u0750" <= ch <= "\u077F" for ch in text)


_SUMMARY_KIND_LABELS = {
    "extracted_facts": "Official notice facts",
    "official_excerpt": "Official notice excerpt",
    "official_title_only": "Official notice — title only",
    "personal_rss_excerpt": "Publisher excerpt — stored on this device",
    "personal_rss_headline": "Publisher headline — stored on this device",
    "cloud_topic_index": "Cloud topic / link index",
}


def classify_summary_origin(item: dict[str, Any]) -> str:
    """Classify news summary provenance directly from the producer's `summary_kind`."""
    kind = str(item.get("summary_kind") or "").strip().lower()
    if kind in _SUMMARY_KIND_LABELS:
        return _SUMMARY_KIND_LABELS[kind]
    if item.get("local_enriched"):
        if item.get("summary") or item.get("summary_ar"):
            return "Publisher excerpt — stored on this device"
        return "Publisher headline — stored on this device"
    if str(item.get("source") or "").lower() == "egx" or str(item.get("source_kind") or "").lower() == "official_disclosure":
        return "Official notice excerpt" if (item.get("summary") or item.get("summary_ar")) else "Official notice — title only"
    if item.get("url"):
        return "Cloud topic / link index"
    return "Summary unavailable"


class NewsDataService:
    """Fast cache read + off-thread NewsFeed refresh."""

    def __init__(self, cache_path: Path | None = None) -> None:
        self.cache_path = cache_path or (cache_dir() / "news_feed.json")
        self._feed = None

    def read_cached_only(self) -> dict[str, Any] | None:
        if not self.cache_path.is_file():
            return None
        try:
            from praecursor.collectors.news import MAX_SNAPSHOT, load_snapshot

            with self.cache_path.open("rb") as handle:
                raw = load_snapshot(handle.read(MAX_SNAPSHOT + 1))
        except Exception as exc:
            _LOG.warning("Cached news feed unreadable or invalid: %s", exc)
            return None
        data = dict(raw)
        data["status"] = "cached"
        return data

    def fetch_news(self, *, force: bool = False) -> dict[str, Any]:
        from praecursor.reporting.news import NewsFeed

        if self._feed is None or self._feed.cache != self.cache_path:
            self._feed = NewsFeed(self.cache_path)
        if force:
            with self._feed.lock:
                self._feed.next_check = 0
        payload = self._feed.read()
        _LOG.info(
            "News refresh complete (status=%s, items=%s)",
            payload.get("status"),
            len(payload.get("items") or []),
        )
        return payload

    def clear_cache(self) -> None:
        if self.cache_path.exists():
            self.cache_path.unlink(missing_ok=True)
        local_cache = self.cache_path.with_name("news-local-headlines.json")
        if local_cache.exists():
            local_cache.unlink(missing_ok=True)
        if self._feed is not None:
            with self._feed.lock:
                self._feed.snapshot = None
                self._feed.headlines = {}
                self._feed.headline_sources = {}
                self._feed.next_check = 0
