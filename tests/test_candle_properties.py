"""Generated rows are confined to tests and never enter the market database."""
import pytest

from praecursor.data.canonical import select_candle

pytest.importorskip("hypothesis")
from hypothesis import given, strategies as st


def quote(source, price):
    return dict(source=source, trade_date="2026-11-15", open=price, high=price + 1,
                low=price, close=price, volume=100)


@given(st.integers(1, 100_000), st.permutations(("official_egx", "stockanalysis", "other")))
def test_consensus_keeps_a_whole_observed_candle_and_one_vote_per_source(price, order):
    rows = [quote(source, price * (2 if source == "other" else 1)) for source in order]
    for i, row in enumerate(rows):
        row["volume"] += i
    selected = select_candle(rows + rows)
    original = next(row for row in rows if row["source"] == "official_egx")
    assert selected.agreeing_sources == 2
    assert selected.source == original["source"]
    for key in ("open", "high", "low", "close", "volume"):
        assert getattr(selected, key) == original[key]


@given(st.sampled_from(("open", "high", "low", "close", "volume")),
       st.sampled_from((None, float("nan"), float("inf"), float("-inf"), -1, 0)))
def test_invalid_observation_cannot_break_a_tie(field, invalid):
    bad = quote("third", 10)
    bad[field] = invalid
    assert select_candle([bad]) is None
    assert select_candle([quote("one", 10), quote("two", 20), bad]) is None
