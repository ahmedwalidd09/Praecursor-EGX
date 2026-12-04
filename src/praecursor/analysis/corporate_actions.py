"""Authoritative corporate-action validation, disclosure extraction, and audit helpers."""
from __future__ import annotations

from datetime import date, datetime, timezone
import json
from math import isfinite
from pathlib import Path
import re
import sqlite3

from praecursor.storage.schema import CORPORATE_ACTIONS_SCHEMA

ROOT = Path(__file__).resolve().parents[3]
DEFAULT_MANIFEST = ROOT / "config" / "corporate_actions.json"

_SYMBOL_RE = re.compile(r"^[A-Z][A-Z0-9-]{0,12}$")
_OFFICIAL_EGX_URL_PREFIXES = (
    "https://beta.egx.com.eg/",
    "https://www.egx.com.eg/",
    "https://egx.com.eg/",
)
_VERIFIABLE_ACTION_TYPES = frozenset({"stock_dividend", "stock_split", "reverse_split"})
_VALID_ACTION_TYPES = _VERIFIABLE_ACTION_TYPES | frozenset(
    {"cash_dividend", "capital_increase", "capital_action", "trading_suspension", "unknown"}
)
_VALID_STATUSES = frozenset({"verified", "unresolved", "conflicting"})

_EXTRA_COLUMNS: tuple[tuple[str, str], ...] = (
    ("action_type", "TEXT NOT NULL DEFAULT 'unknown'"),
    ("ratio_text", "TEXT"),
    ("event_id", "TEXT"),
    ("status", "TEXT NOT NULL DEFAULT 'unresolved'"),
    ("notes", "TEXT"),
    ("recorded_at", "TEXT"),
)

_STOCK_DIVIDEND_RATIO_PATTERNS = (
    re.compile(
        r"(\d+(?:\.\d+)?)\s+Share[s]?\s+for\s+each\s+(\d+(?:\.\d+)?)\s+Underlying\s+Share[s]?",
        re.IGNORECASE,
    ),
    re.compile(
        r"(\d+(?:\.\d+)?)\s+free\s+share[s]?\s+for\s+(?:every|each)\s+(\d+(?:\.\d+)?)",
        re.IGNORECASE,
    ),
)
_EX_DIVIDEND_DATE_RE = re.compile(r"Ex-Dividend\s+Date\s*:\s*(\d{2}/\d{2}/\d{4})", re.IGNORECASE)
_DIVIDEND_DATE_RE = re.compile(r"(?<!Ex-)Dividend\s*(?:\(Due\))?\s*Date\s*:\s*(\d{2}/\d{2}/\d{4})", re.IGNORECASE)


def ensure_corporate_actions_schema(conn: sqlite3.Connection) -> None:
    """Create corporate_actions if missing and migrate additive columns on legacy DBs."""
    conn.executescript(CORPORATE_ACTIONS_SCHEMA)
    existing = {row[1] for row in conn.execute("PRAGMA table_info(corporate_actions)").fetchall()}
    for col_name, col_def in _EXTRA_COLUMNS:
        if col_name not in existing:
            conn.execute(f"ALTER TABLE corporate_actions ADD COLUMN {col_name} {col_def}")


def validate_action_record(record: dict) -> dict:
    """Validate and normalize one corporate-action record without guessing factors."""
    symbol = str(record.get("symbol") or "").strip().upper()
    if not _SYMBOL_RE.fullmatch(symbol):
        raise ValueError(f"Invalid corporate-action symbol: {record.get('symbol')!r}")

    effective_raw = str(record.get("effective_session") or "").strip()
    effective_session = date.fromisoformat(effective_raw).isoformat()

    source_url = str(record.get("source_url") or "").strip()
    if not source_url.startswith("https://"):
        raise ValueError(f"Corporate-action source_url must be https://, got: {source_url!r}")

    action_type = str(record.get("action_type") or "unknown").strip().lower()
    if action_type not in _VALID_ACTION_TYPES:
        raise ValueError(f"Invalid corporate-action type: {action_type!r}")

    verified_bool = bool(record.get("verified"))
    status = str(record.get("status") or ("verified" if verified_bool else "unresolved")).strip().lower()
    if status not in _VALID_STATUSES:
        raise ValueError(f"Invalid corporate-action status: {status!r}")

    raw_factor = record.get("price_factor", 0.0)
    try:
        price_factor = float(raw_factor)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid price_factor: {raw_factor!r}") from exc
    if not isfinite(price_factor):
        raise ValueError(f"Non-finite price_factor: {raw_factor!r}")

    if verified_bool:
        if status != "verified":
            raise ValueError("Verified corporate action must have status='verified'")
        if action_type not in _VERIFIABLE_ACTION_TYPES:
            raise ValueError(
                f"Action type {action_type!r} cannot be marked verified for price_factor adjustment"
            )
        if price_factor <= 0:
            raise ValueError("Verified corporate action requires price_factor > 0")
    else:
        if status == "verified":
            status = "unresolved"
        price_factor = 0.0

    return {
        "symbol": symbol,
        "effective_session": effective_session,
        "price_factor": price_factor,
        "source_url": source_url,
        "verified": 1 if verified_bool else 0,
        "action_type": action_type,
        "ratio_text": (str(record["ratio_text"]).strip() if record.get("ratio_text") else None),
        "event_id": (str(record["event_id"]).strip() if record.get("event_id") else None),
        "status": status,
        "notes": (str(record["notes"]).strip() if record.get("notes") else None),
    }


def _parse_ddmmyyyy(text: str) -> str | None:
    try:
        return datetime.strptime(text.strip(), "%d/%m/%Y").date().isoformat()
    except ValueError:
        return None


def extract_action_from_disclosure(row: sqlite3.Row | dict) -> dict | None:
    """Conservatively extract a verified or explicitly unresolved corporate action from an EGX notice."""
    item = dict(row)
    symbol = str(item.get("symbol") or "").strip().upper()
    isin = str(item.get("isin") or "").strip().upper()
    if not symbol or not _SYMBOL_RE.fullmatch(symbol) or isin.startswith("EGB"):
        return None

    event_type = str(item.get("event_type") or "").strip().lower()
    if event_type not in {"capital_action", "dividend"}:
        return None

    title = str(item.get("title") or "")
    body = str(item.get("body") or "")
    source_url = str(item.get("source_url") or "").strip()
    event_id = str(item.get("event_id") or "").strip() or None
    published_date = str(item.get("published_at") or "")[:10]
    if not source_url.startswith("https://"):
        return None

    lowered_title = title.lower()
    lowered_body = body.lower()
    official_source = any(source_url.startswith(prefix) for prefix in _OFFICIAL_EGX_URL_PREFIXES)

    if event_type == "dividend":
        is_stock_dividend = "stock dividend" in lowered_title or "stock dividends" in lowered_title or "توزيع أسهم مجانية" in str(item.get("title_ar") or "")
        if is_stock_dividend:
            ratios: list[tuple[float, float, str]] = []
            for pattern in _STOCK_DIVIDEND_RATIO_PATTERNS:
                for match in pattern.finditer(body):
                    bonus = float(match.group(1))
                    base = float(match.group(2))
                    if bonus > 0 and base > 0:
                        ratios.append((bonus, base, match.group(0).strip()))
            ex_dates = [
                parsed
                for match in _EX_DIVIDEND_DATE_RE.finditer(body)
                if (parsed := _parse_ddmmyyyy(match.group(1))) is not None
            ]
            distinct_factors = {round(base / (base + bonus), 12) for bonus, base, _ in ratios}
            distinct_ex_dates = set(ex_dates)

            if len(distinct_factors) > 1 or len(distinct_ex_dates) > 1:
                effective = sorted(distinct_ex_dates)[0] if distinct_ex_dates else published_date
                if not effective:
                    return None
                return validate_action_record({
                    "symbol": symbol,
                    "effective_session": effective,
                    "price_factor": 0.0,
                    "source_url": source_url,
                    "verified": False,
                    "action_type": "stock_dividend",
                    "ratio_text": "; ".join(r[2] for r in ratios) or None,
                    "event_id": event_id,
                    "status": "conflicting",
                    "notes": f"Conflicting ratio or ex-dividend date in {event_id or 'disclosure'}; manual verification required.",
                })

            if official_source and len(distinct_factors) == 1 and len(distinct_ex_dates) == 1:
                bonus, base, ratio_text = ratios[0]
                factor = base / (base + bonus)
                return validate_action_record({
                    "symbol": symbol,
                    "effective_session": ex_dates[0],
                    "price_factor": factor,
                    "source_url": source_url,
                    "verified": True,
                    "action_type": "stock_dividend",
                    "ratio_text": ratio_text,
                    "event_id": event_id,
                    "status": "verified",
                    "notes": f"Verified from official EGX stock dividend notice ({event_id}); factor={factor:.6g}.",
                })

            fallback_date = ex_dates[0] if ex_dates else published_date
            if not fallback_date:
                return None
            return validate_action_record({
                "symbol": symbol,
                "effective_session": fallback_date,
                "price_factor": 0.0,
                "source_url": source_url,
                "verified": False,
                "action_type": "stock_dividend",
                "ratio_text": ratios[0][2] if ratios else None,
                "event_id": event_id,
                "status": "unresolved",
                "notes": f"Stock dividend notice ({event_id or 'disclosure'}) lacks verified ex-date or ratio in body.",
            })

        # Cash dividend: record explicitly as unresolved (never auto-adjust OHLCV barriers).
        if "cash dividend" in lowered_title or "type of dividend : cash" in lowered_body:
            ex_matches = [
                parsed
                for match in _EX_DIVIDEND_DATE_RE.finditer(body)
                if (parsed := _parse_ddmmyyyy(match.group(1))) is not None
            ]
            div_matches = [
                parsed
                for match in _DIVIDEND_DATE_RE.finditer(body)
                if (parsed := _parse_ddmmyyyy(match.group(1))) is not None
            ]
            effective = (ex_matches or div_matches or [published_date])[0]
            if not effective:
                return None
            return validate_action_record({
                "symbol": symbol,
                "effective_session": effective,
                "price_factor": 0.0,
                "source_url": source_url,
                "verified": False,
                "action_type": "cash_dividend",
                "event_id": event_id,
                "status": "unresolved",
                "notes": f"Cash dividend notice ({event_id or 'disclosure'}); cash dividends do not auto-adjust split price_factor.",
            })
        return None

    # event_type == "capital_action"
    if not published_date:
        return None
    action_type = "capital_increase" if "capital increase" in lowered_title or "capital increase" in lowered_body else "capital_action"
    return validate_action_record({
        "symbol": symbol,
        "effective_session": published_date,
        "price_factor": 0.0,
        "source_url": source_url,
        "verified": False,
        "action_type": action_type,
        "event_id": event_id,
        "status": "unresolved",
        "notes": f"Capital action notice ({event_id or 'disclosure'}) requires manual effective-date and factor review.",
    })


def upsert_corporate_action(
    conn: sqlite3.Connection,
    record: dict,
    now: datetime | None = None,
) -> str:
    """Insert or update one corporate-action row, preserving verified records and flagging conflicts."""
    ensure_corporate_actions_schema(conn)
    clean = validate_action_record(record)
    stamp = (now or datetime.now(timezone.utc)).isoformat()

    existing = conn.execute(
        "SELECT symbol, effective_session, price_factor, source_url, verified, status, notes "
        "FROM corporate_actions WHERE symbol=? AND effective_session=?",
        (clean["symbol"], clean["effective_session"]),
    ).fetchone()

    if existing is not None:
        old_verified = int(existing[4])
        old_factor = float(existing[2])
        old_status = existing[5] if len(existing) > 5 and existing[5] else ("verified" if old_verified else "unresolved")

        if old_verified == 1 and clean["verified"] == 0:
            # Never overwrite an already verified corporate action with an unresolved note.
            if clean["status"] == "conflicting":
                conn.execute(
                    "UPDATE corporate_actions SET verified=0, price_factor=0.0, status='conflicting', "
                    "notes=?, recorded_at=? WHERE symbol=? AND effective_session=?",
                    (clean["notes"], stamp, clean["symbol"], clean["effective_session"]),
                )
                return "conflicting"
            return "preserved_verified"

        if old_verified == 1 and clean["verified"] == 1 and abs(old_factor - clean["price_factor"]) > 1e-6:
            conflict_note = (
                f"Factor conflict for {clean['symbol']} on {clean['effective_session']}: "
                f"existing={old_factor:.6g} vs incoming={clean['price_factor']:.6g}."
            )
            conn.execute(
                "UPDATE corporate_actions SET verified=0, price_factor=0.0, status='conflicting', "
                "notes=?, recorded_at=? WHERE symbol=? AND effective_session=?",
                (conflict_note, stamp, clean["symbol"], clean["effective_session"]),
            )
            return "conflicting"

        if old_status == "conflicting" and clean["verified"] == 1 and abs(old_factor - clean["price_factor"]) <= 1e-6:
            pass

    conn.execute(
        """
        INSERT INTO corporate_actions (
            symbol, effective_session, price_factor, source_url, verified,
            action_type, ratio_text, event_id, status, notes, recorded_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(symbol, effective_session) DO UPDATE SET
            price_factor = excluded.price_factor,
            source_url = excluded.source_url,
            verified = excluded.verified,
            action_type = excluded.action_type,
            ratio_text = COALESCE(excluded.ratio_text, corporate_actions.ratio_text),
            event_id = COALESCE(excluded.event_id, corporate_actions.event_id),
            status = excluded.status,
            notes = COALESCE(excluded.notes, corporate_actions.notes),
            recorded_at = excluded.recorded_at
        """,
        (
            clean["symbol"],
            clean["effective_session"],
            clean["price_factor"],
            clean["source_url"],
            clean["verified"],
            clean["action_type"],
            clean["ratio_text"],
            clean["event_id"],
            clean["status"],
            clean["notes"],
            stamp,
        ),
    )
    return clean["status"]


def sync_corporate_actions(
    conn: sqlite3.Connection,
    manifest_path: Path | None = None,
    include_disclosures: bool = True,
    now: datetime | None = None,
) -> dict:
    """Load curated config/corporate_actions.json and optionally scan latest disclosure_events."""
    ensure_corporate_actions_schema(conn)
    now = now or datetime.now(timezone.utc)
    path = manifest_path or DEFAULT_MANIFEST
    outcomes: dict[str, int] = {"verified": 0, "unresolved": 0, "conflicting": 0, "preserved_verified": 0}

    if path.exists():
        raw = json.loads(path.read_text(encoding="utf-8"))
        actions = raw.get("actions", []) if isinstance(raw, dict) else raw
        for item in actions:
            result = upsert_corporate_action(conn, item, now=now)
            outcomes[result] = outcomes.get(result, 0) + 1

    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    if include_disclosures and "disclosure_events" in tables:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            """
            SELECT * FROM (
                SELECT *, ROW_NUMBER() OVER(PARTITION BY event_id ORDER BY known_at DESC, content_hash DESC) AS revision
                FROM disclosure_events
            )
            WHERE revision = 1 AND event_type IN ('capital_action', 'dividend')
            ORDER BY published_at ASC, event_id ASC
            """
        ).fetchall()
        for row in rows:
            parsed = extract_action_from_disclosure(row)
            if parsed is not None:
                result = upsert_corporate_action(conn, parsed, now=now)
                outcomes[result] = outcomes.get(result, 0) + 1

    conn.commit()
    return outcomes


def corporate_action_counts(conn: sqlite3.Connection) -> dict[str, int]:
    """Return counts of corporate_actions rows by status without mutating the database."""
    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    if "corporate_actions" not in tables:
        return {"total": 0, "verified": 0, "unresolved": 0, "conflicting": 0}
    cols = {row[1] for row in conn.execute("PRAGMA table_info(corporate_actions)").fetchall()}
    if "status" in cols:
        rows = conn.execute(
            "SELECT verified, status, COUNT(*) FROM corporate_actions GROUP BY verified, status"
        ).fetchall()
        counts = {"total": 0, "verified": 0, "unresolved": 0, "conflicting": 0}
        for verified, status, n in rows:
            counts["total"] += int(n)
            if verified == 1 and status == "verified":
                counts["verified"] += int(n)
            elif status == "conflicting":
                counts["conflicting"] += int(n)
            else:
                counts["unresolved"] += int(n)
        return counts
    rows = conn.execute("SELECT verified, COUNT(*) FROM corporate_actions GROUP BY verified").fetchall()
    counts = {"total": 0, "verified": 0, "unresolved": 0, "conflicting": 0}
    for verified, n in rows:
        counts["total"] += int(n)
        if verified == 1:
            counts["verified"] += int(n)
        else:
            counts["unresolved"] += int(n)
    return counts


def audit_corporate_actions(conn: sqlite3.Connection, discontinuity_threshold: float = 0.35) -> dict:
    """Read-only audit of corporate_actions coverage and unexplained >35% price jumps."""
    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    counts = corporate_action_counts(conn)
    rows: list[dict] = []
    verified_keys: set[tuple[str, str]] = set()
    if "corporate_actions" in tables:
        cols = [row[1] for row in conn.execute("PRAGMA table_info(corporate_actions)").fetchall()]
        for raw in conn.execute("SELECT * FROM corporate_actions ORDER BY effective_session DESC, symbol ASC").fetchall():
            item = dict(zip(cols, raw))
            rows.append(item)
            if item.get("verified") == 1 and float(item.get("price_factor") or 0) > 0 and item.get("source_url"):
                verified_keys.add((item["symbol"], item["effective_session"]))

    unexplained_discontinuities: list[dict] = []
    if "source_prices" in tables:
        from collections import defaultdict
        from praecursor.data.canonical import select_candle

        tickers = [r[0] for r in conn.execute("SELECT DISTINCT ticker FROM source_prices ORDER BY ticker").fetchall()]
        price_cols = [row[1] for row in conn.execute("PRAGMA table_info(source_prices)").fetchall()]
        for ticker in tickers:
            raw_rows = conn.execute(
                "SELECT * FROM source_prices WHERE ticker=? ORDER BY trade_date ASC, source ASC",
                (ticker,),
            ).fetchall()
            grouped: dict[str, list[dict]] = defaultdict(list)
            for raw in raw_rows:
                row_dict = dict(zip(price_cols, raw))
                grouped[str(row_dict["trade_date"])[:10]].append(row_dict)
            canonical_bars = [
                candle
                for day in sorted(grouped)[-251:]
                if (candle := select_candle(grouped[day])) is not None
            ]
            for prev_bar, curr_bar in zip(canonical_bars[:-1], canonical_bars[1:]):
                if prev_bar.close <= 0:
                    continue
                pct_change = abs(curr_bar.close / prev_bar.close - 1.0)
                if pct_change > discontinuity_threshold and (ticker, curr_bar.session) not in verified_keys:
                    unexplained_discontinuities.append({
                        "symbol": ticker,
                        "prev_session": prev_bar.session,
                        "effective_session": curr_bar.session,
                        "prev_close": prev_bar.close,
                        "curr_close": curr_bar.close,
                        "ratio": round(curr_bar.close / prev_bar.close, 6),
                        "pct_change": round(pct_change * 100.0, 2),
                    })

    pending_disclosures: list[dict] = []
    if "disclosure_events" in tables:
        cols = [row[1] for row in conn.execute("PRAGMA table_info(disclosure_events)").fetchall()]
        for raw in conn.execute(
            """
            SELECT * FROM (
                SELECT *, ROW_NUMBER() OVER(PARTITION BY event_id ORDER BY known_at DESC, content_hash DESC) AS revision
                FROM disclosure_events
            )
            WHERE revision = 1 AND event_type IN ('capital_action', 'dividend')
            ORDER BY published_at DESC, event_id DESC
            """
        ).fetchall():
            item = dict(zip(cols, raw))
            parsed = extract_action_from_disclosure(item)
            if parsed is not None:
                pending_disclosures.append(parsed)

    return {
        "counts": counts,
        "actions": rows,
        "pending_from_disclosures": pending_disclosures,
        "unexplained_discontinuities": unexplained_discontinuities,
    }
