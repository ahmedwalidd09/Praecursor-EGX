"""Dated reference checks and conservative, machine-readable data review queues."""
from collections import defaultdict
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
import sqlite3
from urllib.request import Request, urlopen
from urllib.error import HTTPError

from praecursor.analysis.corporate_actions import corporate_action_counts
from praecursor.core.sessions import completed_session, load_market_closure_metadata
from praecursor.data.canonical import diagnose_candle_rows, select_candle
from praecursor.data.symbol_mapper import SymbolMapper

ROOT = Path(__file__).resolve().parents[3]
SCHEMA = """
CREATE TABLE IF NOT EXISTS reference_checks (
 symbol TEXT PRIMARY KEY, checked_at TEXT, status TEXT, source_url TEXT);
CREATE TABLE IF NOT EXISTS quality_audits (
 checked_at TEXT PRIMARY KEY, session TEXT NOT NULL, payload TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS instrument_observations (
 ticker TEXT, source TEXT, observed_at TEXT, currency TEXT, source_url TEXT,
 PRIMARY KEY(ticker,source,observed_at));
"""


def quote_currency_snapshot(conn, symbol, now):
    """Freeze the newest observation per source within the seven-day window."""
    latest = {}
    cutoff = now - timedelta(days=7)
    for source, code, observed, url in conn.execute("""SELECT source,currency,observed_at,source_url
        FROM instrument_observations WHERE ticker=?
        ORDER BY julianday(observed_at) DESC, observed_at DESC""", (symbol,)):
        stamp = datetime.fromisoformat(observed.replace("Z", "+00:00"))
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        if stamp <= now:
            latest.setdefault(source, dict(source=source, currency=code, observed_at=observed,
                                           url=url, fresh=stamp >= cutoff))
    currencies = {row["currency"] for row in latest.values() if row["fresh"]}
    status = "conflicting" if len(currencies) > 1 else "verified" if currencies else "stale" if latest else "unknown"
    return dict(as_of=now.isoformat(), status=status,
                currency=next(iter(currencies)) if status == "verified" else None,
                observations=list(latest.values()))


def currency_evidence(conn, symbol, now):
    evidence = quote_currency_snapshot(conn, symbol, now)
    return "conflicting" if evidence["status"] == "conflicting" else evidence["currency"]


def _download(url):
    request = Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; Praecursor-EGX/0.1)"})
    with urlopen(request, timeout=10) as response:
        content = response.read(2_000_001)
    if len(content) > 2_000_000:
        raise ValueError("Reference page exceeds limit")
    return content.decode("utf-8")


def _download_json(url):
    request = Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; Praecursor-EGX/0.1)"})
    with urlopen(request, timeout=10) as response:
        content = response.read(500_001)
    if len(content) > 500_000:
        raise ValueError("Reference JSON exceeds limit")
    return json.loads(content.decode("utf-8"))


def refresh_quote_currencies(
    conn,
    symbols,
    now=None,
    download=None,
    symbol_mapper=None,
    yahoo_download=None,
):
    """Refresh only missing/stale candidate references, independently of OHLCV success."""
    from praecursor.collectors.stockanalysis_source import quote_currency
    from praecursor.collectors.yahoo_finance_source import extract_yahoo_quote_currency
    conn.executescript(SCHEMA)
    now = now or datetime.now(timezone.utc)
    mapper = symbol_mapper or SymbolMapper.from_csv()
    results = {}
    allow_yahoo_fallback = yahoo_download is not None or download is None
    for symbol in sorted(set(symbols)):
        if not re.fullmatch(r"[A-Z][A-Z0-9-]{0,12}", symbol):
            raise ValueError("Invalid EGX symbol")
        currency = currency_evidence(conn, symbol, now)
        if currency and currency != "conflicting":
            results[symbol] = "fresh"
            continue
        sa_status = None
        sa_url = None
        try:
            provider_symbol = mapper.get_stockanalysis_symbol(symbol).strip().upper()
            if not re.fullmatch(r"[A-Z][A-Z0-9-]{0,12}", provider_symbol):
                raise ValueError("Invalid StockAnalysis symbol mapping")
            sa_url = f"https://stockanalysis.com/quote/egx/{provider_symbol}/"
            try:
                sa_currency = quote_currency((download or _download)(sa_url), provider_symbol)
                if not sa_currency:
                    sa_status = "unverified_reference"
                else:
                    conn.execute("INSERT OR IGNORE INTO instrument_observations VALUES (?,?,?,?,?)",
                                 (symbol, "stockanalysis", now.isoformat(), sa_currency, sa_url))
                    sa_status = "observed"
            except HTTPError as exc:
                sa_status = f"http_{exc.code}"
            except Exception:
                sa_status = "unavailable"  # Failed references never become assumed EGP.
        except KeyError:
            sa_status = "unmapped"

        if sa_status == "observed":
            conn.execute("INSERT OR REPLACE INTO reference_checks VALUES (?,?,?,?)",
                         (symbol, now.isoformat(), sa_status, sa_url))
            results[symbol] = sa_status
            continue

        # Secondary verified metadata check via Yahoo Finance chart API (requires exchangeName=CAI).
        if allow_yahoo_fallback:
            try:
                yahoo_symbol = mapper.get_yahoo_symbol(symbol).strip().upper()
                if re.fullmatch(r"[A-Z][A-Z0-9.-]{0,15}", yahoo_symbol):
                    yahoo_url = f"https://query1.finance.yahoo.com/v8/finance/chart/{yahoo_symbol}?range=5d&interval=1d"
                    payload = (yahoo_download or _download_json)(yahoo_url)
                    yahoo_currency = extract_yahoo_quote_currency(payload, yahoo_symbol)
                    if yahoo_currency:
                        conn.execute("INSERT OR IGNORE INTO instrument_observations VALUES (?,?,?,?,?)",
                                     (symbol, "yahoo_finance", now.isoformat(), yahoo_currency, yahoo_url))
                        conn.execute("INSERT OR REPLACE INTO reference_checks VALUES (?,?,?,?)",
                                     (symbol, now.isoformat(), "observed_yahoo", yahoo_url))
                        results[symbol] = "observed_yahoo"
                        continue
            except HTTPError:
                pass
            except Exception:
                pass

        if sa_status == "unmapped":
            results[symbol] = "unmapped"
            continue

        conn.execute("INSERT OR REPLACE INTO reference_checks VALUES (?,?,?,?)",
                     (symbol, now.isoformat(), sa_status, sa_url))
        results[symbol] = sa_status
    conn.commit()
    return results


def audit_data(conn, now=None, symbols=None):
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    now = now or datetime.now(timezone.utc)
    session = completed_session(now).isoformat()
    if symbols is None:
        mapper = SymbolMapper.from_csv(ROOT / "config/symbols.csv")
        enabled_symbols = set(mapper.get_symbols())
        configured = {symbol: symbol in enabled_symbols for symbol in mapper.get_symbols(include_disabled=True)}
    else:
        configured = dict.fromkeys(symbols, True)
    groups = defaultdict(list)
    for row in conn.execute("SELECT * FROM source_prices WHERE date(trade_date)=?", (session,)):
        groups[row["ticker"]].append(row)
    provider_dates = defaultdict(dict)
    reference_checks = {r["symbol"]: dict(r) for r in conn.execute("SELECT * FROM reference_checks")}
    for ticker, source, last in conn.execute("""SELECT ticker,source,max(date(trade_date))
        FROM source_prices WHERE date(trade_date)<=? GROUP BY ticker,source""", (session,)):
        provider_dates[ticker][source] = last
    records = []
    for symbol, enabled in sorted(configured.items()):
        diag = diagnose_candle_rows(groups[symbol])
        candle = diag["candle"]
        sources = provider_dates[symbol]
        evidence = diag["evidence"]
        records.append(dict(symbol=symbol, enabled=enabled, last_price_session=max(sources.values(), default=None),
            price_status="current" if candle else "conflicting_or_invalid" if groups[symbol] else "stale_or_missing",
            price_evidence=evidence, canonical_source=candle.source if candle else None, source_sessions=sources,
            agreeing_sources=candle.agreeing_sources if candle else 0,
            close_diff_pct=diag["close_diff_pct"], max_diff_pct=diag["max_diff_pct"],
            reference_check=reference_checks.get(symbol),
            quote_currency=currency_evidence(conn, symbol, now)))
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    reviews = []
    if "disclosure_events" in tables:
        for row in conn.execute("""SELECT * FROM (
                SELECT *,ROW_NUMBER() OVER(PARTITION BY event_id ORDER BY known_at DESC,content_hash DESC) AS revision
                FROM disclosure_events WHERE datetime(known_at)>=datetime(?) AND datetime(known_at)<=datetime(?))
            WHERE revision=1 ORDER BY known_at DESC,event_id""",
            ((now-timedelta(days=14)).isoformat(), now.isoformat())):
            notice = " ".join(row[field] or "" for field in ("title", "title_ar", "body", "body_ar"))
            calendar = bool(re.search(r"\bholidays?\b|إجازة|عطلة|اجازة", notice, re.I))
            if row["event_type"] in ("capital_action", "trading_suspension") or calendar:
                reviews.append(dict(event_id=row["event_id"], symbol=row["symbol"],
                    kind="calendar_notice" if calendar else row["event_type"], source_url=row["source_url"],
                    known_at=row["known_at"], title=row["title"], title_ar=row["title_ar"],
                    status="Effective date/factor not automatically verified"))
    fresh = sum(r["price_status"] == "current" for r in records)
    closure_meta = load_market_closure_metadata()
    action_counts = corporate_action_counts(conn)
    calendar_status = (
        f"Configured closures ({closure_meta['count']} verified dates through {closure_meta['verified_through']}) "
        "plus weekday schedule; future unannounced holidays still require official notices."
        if closure_meta["count"]
        else "Configured closures plus weekday schedule; incomplete official coverage. A market-wide gap is not inferred to be a holiday."
    )
    action_status = (
        f"Corporate actions: {action_counts['verified']} verified, {action_counts['unresolved']} unresolved, "
        f"{action_counts['conflicting']} conflicting; unverified notices are flagged and price factors are never guessed."
    )
    report = dict(checked_at=now.isoformat(), expected_session=session, configured_symbols=len(records),
        current_symbols=fresh, coverage_pct=100*fresh/len(records) if records else 0,
        enabled_symbols=sum(configured.values()),
        current_enabled_symbols=sum(r["enabled"] and r["price_status"] == "current" for r in records),
        stale_or_missing=[r["symbol"] for r in records if r["price_status"] == "stale_or_missing"],
        conflicting_or_invalid=[r["symbol"] for r in records if r["price_status"] == "conflicting_or_invalid"],
        unknown_or_conflicting_currency=[r["symbol"] for r in records if r["quote_currency"] in (None,"conflicting")],
        unknown_or_conflicting_currency_enabled=[
            r["symbol"] for r in records if r["enabled"] and r["quote_currency"] in (None, "conflicting")
        ],
        single_source_symbols=[r["symbol"] for r in records if r["agreeing_sources"] == 1],
        corporate_actions=action_counts,
        market_wide_data_gap=fresh < max(1, len(records)*.5), review_queue=reviews, symbols=records,
        calendar_status=calendar_status,
        action_status=action_status)
    conn.execute("INSERT OR IGNORE INTO quality_audits VALUES (?,?,?)", (now.isoformat(),session,json.dumps(report)))
    conn.commit()
    return report
