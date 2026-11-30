from datetime import datetime, timedelta, timezone
import json

from fastapi.testclient import TestClient
import pytest

from praecursor.collectors import news
from praecursor.reporting import news as view

NOW = datetime(2026, 11, 16, 12, tzinfo=timezone.utc)
RSS = b"""<?xml version="1.0" encoding="utf-8"?>
<rss xmlns:atom="http://www.w3.org/2005/Atom" version="2.0"><channel>
<item><title>Central bank publishes statement &amp; market update</title>
<description>Central bank publishes statement &amp; market update</description>
<link>http://arabfinance.com/en/news/newdetails/49711?utm_source=rss</link>
<atom:updated>2026-11-16T09:00:00+02:00</atom:updated></item>
<item><title>Invalid link</title><link>https://arabfinance.com@localhost/en/news/newdetails/9</link></item>
<item><title>Future date</title><link>https://arabfinance.com/en/news/newdetails/49712</link>
<pubDate>Tue, 17 Nov 2026 00:00:00 GMT</pubDate></item>
</channel></rss>"""


def only_rss(name, now):
    if name == "egx":
        raise TimeoutError
    return list(news.rss_items(RSS, name, now))


def test_cloud_index_deduplicates_retains_and_tracks_revisions():
    state = news.collect({}, NOW, loader=only_rss)
    assert len(state["items"]) == 1
    assert state["organizations"] == ["Arab Finance"]
    item = state["items"][0]
    assert item["source"] == "macro"
    assert item["source_kind"] == "editorial_news"
    assert item["organization"] == "Arab Finance"
    assert item["summary_kind"] == "cloud_topic_index"
    assert item["summary"] == ""
    assert item["url"] == "https://www.arabfinance.com/en/news/newdetails/49711"
    assert item["title"] == "Central bank"
    assert item["published_at"] is None
    assert item["source_updated_at"] == "2026-11-16T07:00:00+00:00"

    def outage(source, now):
        raise TimeoutError

    later = NOW + timedelta(hours=6)
    fallback = news.collect(state, later, loader=outage)
    assert fallback["items"] == [item]
    assert fallback["organizations"] == []
    assert fallback["sources"]["macro"]["status"] == "unavailable"
    assert fallback["sources"]["macro"]["last_success_at"] == NOW.isoformat()

    def revised(source, now):
        return list(news.rss_items(RSS.replace(b"Central bank", b"Inflation"), source, now)) if source == "macro" else []

    revised_state = news.collect(fallback, later, loader=revised)
    assert revised_state["items"][0]["title"] == "Inflation"
    assert revised_state["items"][0]["first_seen_at"] == NOW.isoformat()
    assert revised_state["items"][0]["revised_at"] == later.isoformat()


def test_official_news_extracts_factual_summaries_and_excerpts(monkeypatch):
    row = {"code": 14, "dateStamp": "2026-11-16T08:00:00", "heading": "ABC.ABC COMI.CA Dividend",
           "headingArabic": "إفصاح", "content": "<b>Details</b>", "contentArabic": "تفاصيل التوزيع"}
    monkeypatch.setattr(news, "parse_homepage", lambda data: [
        ("financialStatements", row), ("disclosureNews", row),
    ])
    item, = news.official_items(b"", NOW)
    assert item["symbols"] == ["COMI"]
    assert item["title_ar"] == "إفصاح"
    assert item["summary"] == "Details"
    assert item["summary_ar"] == "تفاصيل التوزيع"
    assert item["summary_kind"] == "official_excerpt"
    assert item["source_kind"] == "official_disclosure"
    assert item["organization"] == "Egyptian Exchange"
    assert item["category"] == "Dividends"
    assert item["published_at"] == "2026-11-16T06:00:00+00:00"
    assert "newsCode=14" in item["url"]

    fin_row = {
        "code": 25,
        "dateStamp": "2026-11-16T08:00:00",
        "heading": "Example (COMI.CA) Reports its Financial Results",
        "headingArabic": "نتائج",
        "content": (
            "Company Name: Example ISIN Code: EGS000000001 Currency: Egyptian Pound "
            "F/S (Consolidated) Period: From 01/01/2026 to 30/09/2026 "
            "Net Profit: 45,909,721 Net Comparative Profit: 30,100,000"
        ),
        "contentArabic": "",
    }
    monkeypatch.setattr(news, "parse_homepage", lambda data: [("disclosureNews", fin_row)])
    fin_item, = news.official_items(b"", NOW)
    assert fin_item["summary_kind"] == "extracted_facts"
    assert "Consolidated (2026-01-01 to 2026-09-30)" in fin_item["summary"]
    assert "Currency: EGP" in fin_item["summary"]
    assert "45,909,721" in fin_item["summary"]


def test_egx_crossposts_consolidate_without_merging_distinct_scopes(monkeypatch):
    row = dict(code=20, dateStamp="2026-11-16T08:00:00",
               heading="Example (COMI.CA) Reports its Financial Results (Consolidated)",
               headingArabic="شركة مساهمة (COMI.CA)",
               content="Consolidated release")
    statement = dict(row, code=19)
    standalone = dict(row, code=18, heading=row["heading"].replace("Consolidated", "Standalone"))
    records = [("financialStatements", statement)]
    monkeypatch.setattr(news, "parse_homepage", lambda data: records)

    def loader(source, now):
        return list(news.official_items(b"", now)) if source == "egx" else []

    previous = news.collect({}, NOW, loader=loader)
    records += [("disclosureNews", row), ("financialStatements", standalone)]
    refreshed = news.collect(previous, NOW + timedelta(hours=1), loader=loader)
    assert {item["title"] for item in refreshed["items"]} == {row["heading"], standalone["heading"]}
    primary = next(item for item in refreshed["items"] if item["title"] == row["heading"])
    assert primary["category"] == "Financial results"
    assert "newsCode=20" in primary["url"]
    assert primary["first_seen_at"] == NOW.isoformat()
    assert all("aliases" not in item for item in refreshed["items"])

    # Revising an EGX summary updates revised_at while keeping first_seen_at.
    row["content"] = "Updated consolidated release"
    later = NOW + timedelta(hours=2)
    revised = news.collect(refreshed, later, loader=loader)
    updated_primary = next(item for item in revised["items"] if item["title"] == row["heading"])
    assert updated_primary["summary"] == "Updated consolidated release"
    assert updated_primary["first_seen_at"] == NOW.isoformat()
    assert updated_primary["revised_at"] == later.isoformat()


def test_rejects_untrusted_index_links_and_feed_declarations():
    state = news.collect({}, NOW, loader=only_rss)
    state["items"][0]["url"] = "https://www.arabfinance.com@localhost/article"
    with pytest.raises(ValueError, match="Unexpected news link"):
        news.load_snapshot(json.dumps(state).encode())
    with pytest.raises(ValueError, match="Unexpected feed declaration"):
        list(news.rss_items(b"<!DOCTYPE rss><rss><channel/></rss>", "macro", NOW))


def test_backwards_compatible_with_legacy_link_only_snapshot():
    legacy = {
        "version": 1,
        "generated_at": NOW.isoformat(),
        "sources": {
            "egx": {"label": "Egyptian Exchange", "status": "ok"},
            "macro": {"label": "Arab Finance · Macroeconomy", "status": "ok"},
            "banking": {"label": "Arab Finance · Finance and banking", "status": "ok"},
        },
        "items": [{
            "source": "macro",
            "title": "Central bank",
            "title_ar": "",
            "url": "https://www.arabfinance.com/en/news/newdetails/49711",
            "category": "Macroeconomy",
            "symbols": [],
            "published_at": None,
            "source_updated_at": NOW.isoformat(),
            "first_seen_at": NOW.isoformat(),
            "last_seen_at": NOW.isoformat(),
            "revised_at": None,
        }],
    }
    loaded = news.load_snapshot(json.dumps(legacy).encode())
    assert len(loaded["items"]) == 1
    assert news.active_organizations(loaded["sources"]) == ["Arab Finance", "Egyptian Exchange"]


def test_dashboard_serves_cached_state_and_retains_personal_headlines_locally(monkeypatch, tmp_path):
    from praecursor.cli import dashboard

    class FrozenClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW

    monkeypatch.setattr(view, "datetime", FrozenClock)
    state = news.collect({}, NOW, loader=only_rss)
    cache = tmp_path / "news.json"
    news.write_snapshot(cache, state)

    def offline(*args):
        raise TimeoutError

    def personal(source, now, *, personal):
        return list(news.rss_items(RSS, source, now, personal=personal))

    monkeypatch.setattr(view, "fetch", offline)
    monkeypatch.setattr(view, "read_source", personal)
    feed = view.NewsFeed(cache)
    monkeypatch.setattr(dashboard, "news_feed", feed)
    client = TestClient(dashboard.app)
    monkeypatch.setattr(dashboard, "is_machine_whitelisted", lambda: False)
    assert client.get("/api/news").status_code == 403

    monkeypatch.setattr(dashboard, "is_machine_whitelisted", lambda: True)
    assert 'href="/dashboard/news">News</a>' in client.get("/dashboard").text
    assert "Market news" in client.get("/dashboard/news").text
    response = client.get("/api/news")
    assert response.headers["Cache-Control"] == "no-store"
    payload = response.json()
    assert payload["status"] == "cached"
    assert payload["organizations"] == ["Arab Finance"]
    assert payload["items"][0]["title"].startswith("Central bank publishes")
    assert payload["items"][0]["local_enriched"] is True
    assert payload["items"][0]["summary_kind"] == "personal_rss_headline"
    assert news.load_snapshot(cache.read_bytes())["items"][0]["title"] == "Central bank"

    # Personal cache persists headline on restart even if live RSS later drops the item.
    monkeypatch.setattr(view, "read_source", lambda *a, **k: (_ for _ in ()).throw(TimeoutError))
    restarted = view.NewsFeed(cache)
    restarted_payload = restarted.read()
    assert restarted_payload["items"][0]["title"].startswith("Central bank publishes")
