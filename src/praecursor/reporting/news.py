"""Serve the cloud index with a local fallback and personal RSS headline cache."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
from pathlib import Path
from threading import Lock
from time import monotonic
import xml.etree.ElementTree as ET

from praecursor.collectors.news import (
    MAX_ITEMS, MAX_SNAPSHOT, ORGANIZATIONS, RELEASE, STALE_AFTER,
    active_organizations, fetch, load_snapshot, read_source, timestamp, write_snapshot,
)

CACHE_SECONDS = 300


class NewsFeed:
    def __init__(self, cache):
        self.cache = Path(cache)
        self.personal_cache = self.cache.with_name("news-local-headlines.json")
        self.lock = Lock()
        self.next_check = 0
        self.snapshot = None
        self.unreachable = False
        self.headlines = {}
        self.headline_sources = {}

    def _load_personal_cache(self):
        if self.headlines or not self.personal_cache.is_file():
            return
        try:
            raw = json.loads(self.personal_cache.read_bytes()[:MAX_SNAPSHOT])
        except (OSError, ValueError):
            return
        if isinstance(raw, dict):
            for url, entry in raw.items():
                if isinstance(url, str) and isinstance(entry, dict) and isinstance(entry.get("title"), str):
                    self.headlines[url] = {
                        "title": entry["title"][:360],
                        "summary": entry.get("summary", "")[:320] if isinstance(entry.get("summary"), str) else "",
                        "summary_kind": entry.get("summary_kind", "personal_rss_headline") if isinstance(entry.get("summary_kind"), str) else "personal_rss_headline",
                    }

    def _save_personal_cache(self):
        try:
            bounded = dict(list(self.headlines.items())[-MAX_ITEMS:])
            write_snapshot(self.personal_cache, bounded)
        except OSError:
            pass

    def _refresh(self, now):
        self._load_personal_cache()
        with ThreadPoolExecutor(max_workers=3) as pool:
            requests = {name: pool.submit(read_source, name, now, personal=True)
                        for name in ("macro", "banking")}
            release = pool.submit(fetch, RELEASE, MAX_SNAPSHOT)
            try:
                state = load_snapshot(release.result())
            except (OSError, ValueError):
                self.unreachable = True
                if self.snapshot is None:
                    try:
                        with self.cache.open("rb") as saved:
                            self.snapshot = load_snapshot(saved.read(MAX_SNAPSHOT + 1))
                    except (OSError, ValueError):
                        pass
            else:
                self.snapshot = state
                self.unreachable = False
                try:
                    write_snapshot(self.cache, state)
                except OSError:
                    pass
            updated_personal = False
            for source, request in requests.items():
                try:
                    self.headline_sources[source] = {
                        item["url"]: {
                            "title": item["title"],
                            "summary": item.get("summary", ""),
                            "summary_kind": item.get("summary_kind", "personal_rss_headline"),
                        }
                        for item in request.result()
                    }
                    updated_personal = True
                except (OSError, ValueError, ET.ParseError):
                    continue
            current = {item["url"] for item in (self.snapshot or {}).get("items", [])}
            merged = self.headlines | {
                url: entry for feed in self.headline_sources.values() for url, entry in feed.items()
            }
            self.headlines = {url: entry for url, entry in merged.items() if url in current}
            if updated_personal and self.headlines:
                self._save_personal_cache()

    def _present_item(self, item):
        source = item["source"]
        base = dict(
            item,
            source_kind=item.get("source_kind") or ("official_disclosure" if source == "egx" else "editorial_news"),
            organization=item.get("organization") or ORGANIZATIONS.get(source, source),
            summary=item.get("summary", ""),
            summary_ar=item.get("summary_ar", ""),
            summary_kind=item.get("summary_kind") or ("official_title_only" if source == "egx" else "cloud_topic_index"),
        )
        local = self.headlines.get(item["url"])
        if local and source != "egx":
            base["title"] = local["title"]
            base["summary"] = local["summary"]
            base["summary_kind"] = local["summary_kind"]
            base["local_enriched"] = True
        else:
            base["local_enriched"] = False
        return base

    def read(self):
        now = datetime.now(timezone.utc)
        with self.lock:
            if monotonic() >= self.next_check:
                self._refresh(now)
                self.next_check = monotonic() + (60 if self.unreachable else CACHE_SECONDS)
            state = self.snapshot
            if not state:
                return dict(status="unavailable", generated_at=None, organizations=[], sources={}, items=[])
            stale = now - timestamp(state["generated_at"]) >= STALE_AFTER
            orgs = state.get("organizations") or active_organizations(state["sources"])
            return dict(
                state,
                status="stale" if stale else "cached" if self.unreachable else "ok",
                organizations=orgs,
                items=[self._present_item(item) for item in state["items"]],
            )
