from datetime import date, datetime, timezone

import pytest

from praecursor.collectors.collection_result import CollectionResult
from praecursor.consensus.price_consensus import PriceConsensusEngine, SourcePrice
from praecursor.core.price_bar import PriceBar
from praecursor.data import data_manager
from praecursor.data.data_manager import DataManager
from praecursor.storage.price_cache import PriceCache


SYMBOL = "TEST"
SESSION = date(2026, 12, 16)
NOW = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)
BAR = PriceBar(datetime(2026, 12, 16), 10, 11, 9, 10.5, 1000)


class FrozenDateTime(datetime):
    @classmethod
    def now(cls, tz=None):
        return NOW if tz else NOW.replace(tzinfo=None)


class OfflineSource:
    def __init__(self, name, result=None):
        self.name = name
        self.result = result
        self.calls = 0

    def fetch_history(self, symbol, start_date, end_date):
        self.calls += 1
        return self.result or CollectionResult(symbol, self.name, [BAR])


def saved_result(source, currency, *, collected_at=None):
    return CollectionResult(
        SYMBOL,
        source,
        [BAR],
        collected_at=collected_at or datetime(2026, 12, 16, 17, tzinfo=timezone.utc),
        quote_currency=currency,
        reference_url=f"https://example.test/{source}/{SYMBOL}",
    )


def manager(cache, source, monkeypatch):
    monkeypatch.setattr(data_manager, "completed_session", lambda: SESSION)
    monkeypatch.setattr(data_manager, "datetime", FrozenDateTime)
    return DataManager([source], minimum_bars=1, price_cache=cache)


def test_cache_miss_fetches_source_and_preserves_source_currency(tmp_path, monkeypatch):
    cache = PriceCache(tmp_path / "cache.db")
    source = OfflineSource("stockanalysis", saved_result("stockanalysis", "USD"))

    result = manager(cache, source, monkeypatch).fetch_history(SYMBOL, SESSION, SESSION)

    assert source.calls == 1
    assert result.quote_currency == "USD"
    assert cache.get_source_quote_currency(SYMBOL, "stockanalysis", as_of=NOW) == "USD"


def test_finalized_cache_hit_rehydrates_exact_source_currency_without_writes(tmp_path, monkeypatch):
    cache = PriceCache(tmp_path / "cache.db")
    cache.save(saved_result("stockanalysis", "USD"))
    source = OfflineSource("stockanalysis")
    before = cache.get_last_collection_time(SYMBOL, source.name)
    with cache._connect() as connection:
        observations_before = connection.execute(
            "SELECT count(*) FROM instrument_observations"
        ).fetchone()[0]

    result = manager(cache, source, monkeypatch).fetch_history(SYMBOL, SESSION, SESSION)

    assert source.calls == 0
    assert result.quote_currency == "USD"
    assert result.collected_at == before
    with cache._connect() as connection:
        assert connection.execute(
            "SELECT count(*) FROM instrument_observations"
        ).fetchone()[0] == observations_before
        assert connection.execute(
            "SELECT max(collected_at) FROM source_prices WHERE ticker=? AND source=?",
            (SYMBOL, source.name),
        ).fetchone()[0] == before.isoformat()


def test_cached_source_currencies_keep_cross_source_mismatch_visible(tmp_path, monkeypatch):
    cache = PriceCache(tmp_path / "cache.db")
    cache.save(saved_result("stockanalysis", "USD"))
    cache.save(saved_result("tradingview", "EGP"))
    results = []
    for name in ("stockanalysis", "tradingview"):
        source = OfflineSource(name)
        results.append(manager(cache, source, monkeypatch).fetch_history(SYMBOL, SESSION, SESSION))
        assert source.calls == 0

    source_prices = [
        SourcePrice(r.source_name, SYMBOL, SESSION, 10.5, high=11, currency=r.quote_currency)
        for r in results
    ]
    consensus = PriceConsensusEngine(minimum_agreeing_sources=2).calculate(
        SYMBOL, SESSION, source_prices
    )

    assert [r.quote_currency for r in results] == ["USD", "EGP"]
    assert consensus.accepted is False
    assert consensus.conflict_reason == "currency_mismatch"


@pytest.mark.parametrize(
    "observed_at",
    ["2026-12-10T11:59:59+00:00", "2026-12-18T12:00:01+00:00"],
    ids=["older-than-seven-days", "future-observation"],
)
def test_stale_or_future_only_observation_is_unresolved(tmp_path, observed_at):
    cache = PriceCache(tmp_path / "cache.db")
    with cache._connect() as connection:
        connection.execute(
            "INSERT INTO instrument_observations VALUES (?,?,?,?,?)",
            (SYMBOL, "stockanalysis", observed_at, "USD", "https://example.test/source"),
        )

    assert cache.get_source_quote_currency(SYMBOL, "stockanalysis", as_of=NOW) is None


def test_future_observation_does_not_hide_older_fresh_observation(tmp_path):
    cache = PriceCache(tmp_path / "cache.db")
    with cache._connect() as connection:
        connection.executemany(
            "INSERT INTO instrument_observations VALUES (?,?,?,?,?)",
            [
                (SYMBOL, "stockanalysis", "2026-12-17T12:00:00+00:00", "EGP", "https://example.test/old"),
                (SYMBOL, "stockanalysis", "2026-12-18T12:00:01+00:00", "USD", "https://example.test/future"),
            ],
        )

    assert cache.get_source_quote_currency(SYMBOL, "stockanalysis", as_of=NOW) == "EGP"


def test_missing_observation_table_returns_unknown_without_creating_it(tmp_path):
    cache = PriceCache(tmp_path / "cache.db")
    with cache._connect() as connection:
        connection.execute("DROP TABLE instrument_observations")

    assert cache.get_source_quote_currency(SYMBOL, "stockanalysis", as_of=NOW) is None
    with cache._connect() as connection:
        assert connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='instrument_observations'"
        ).fetchone() is None
