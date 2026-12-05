"""Authoritative corporate-action validation, disclosure extraction, and audit helpers."""
from __future__ import annotations

from datetime import date, datetime, timezone
import json
from math import isfinite
from pathlib import Path
import re
import sqlite3

from praecursor.core.sessions import CAIRO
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

_ARABIC_DIGIT_TABLE = str.maketrans("٠١٢٣٤٥٦٧٨٩٬٫", "0123456789,.")
_ARABIC_DIACRITICS_RE = re.compile(r"[\u064b-\u065f\u0670\u0640]")
_ARABIC_ALEF_RE = re.compile(r"[أإآٱ]")
_WHITESPACE_RE = re.compile(r"\s+")
_RSC_PLACEHOLDER_RE = re.compile(r"^\$[0-9a-fA-F]+$")
_TICKER_CA_RE = re.compile(r"\b([A-Z][A-Z0-9-]{0,12})\.CA\b")

_FIXED_INCOME_EN_RE = re.compile(
    r"\b(?:securiti[zs]ation|treasury\s+bills?|treasury\s+bonds?|bond\s+dividends?|"
    r"bond\s+coupons?|listed\s+bonds?|partial\s+redemption\s+for\s+the\s+listed\s+bonds?|sukuk)\b",
    re.IGNORECASE,
)
_FIXED_INCOME_AR_RE = re.compile(
    r"(?:سندات|توريق|اذون\s+الخزانه|سندات\s+الخزانه|صكوك|كوبون\s+السند|للسند\s+الواحد|استهلاك\s+جزيي\s+للسندات)"
)

_NON_ADJUSTING_EN_RE = re.compile(
    r"\b(?:use\s+of\s+proceeds|feasibility\s+study|terminating\s+treasury|"
    r"cancelling\s+treasury|cancellation\s+of\s+treasury|"
    r"price\s+limits\s+for\s+the\s+following\s+rights)\b",
    re.IGNORECASE,
)
_NON_ADJUSTING_AR_RE = re.compile(
    r"(?:استخدام\s+متحصلات|دراسه\s+الجدوي|دراسه\s+جدوي|اعدام\s+اسهم\s+(?:ال)?خزينه|"
    r"الحدود\s+السعريه\s+للحقوق|لمده\s+10\s+دقايق)"
)

_CASH_CAP_TRAP_EN_RE = re.compile(
    r"\b(?:rewarding\s+and\s+motivating|employee\s+(?:stock|incentive)|share\s+swap|"
    r"allocated\s+exclusively\s+to\s+the\s+shareholders\s+of|"
    r"paid\s+in\s+cash\s+according\s+to\s+a\s+bank\s+certificate|"
    r"rights\s+issue\s+of\s+such\s+increase\s+will\s+be\s+deleted)\b",
    re.IGNORECASE,
)
_CASH_CAP_TRAP_AR_RE = re.compile(
    r"(?:اثابه\s+وتحفيز|مبادله\s+(?:ال)?اسهم|حذف\s+حق\s+الاكتتاب)"
)

_REVERSE_SPLIT_EN_RE = re.compile(
    r"\b(?:reverse\s+(?:stock\s+|share\s+)?split|(?:share|stock)\s+consolidation|consolidation\s+of\s+shares)\b",
    re.IGNORECASE,
)
_REVERSE_SPLIT_AR_RE = re.compile(
    r"(?:تجميع\s+(?:ال)?اسهم|تجزيه\s+عكسيه|زياده\s+القيمه\s+الاسميه\s+(?:للسهم\s+)?من\s+\d)"
)
_FORWARD_SPLIT_EN_RE = re.compile(
    r"\b(?:(?:stock|share)\s+split|subdivision\s+of\s+(?:shares|par\s+value|nominal\s+value)|"
    r"split(?:ting)?\s+(?:the\s+)?(?:par|nominal)\s+value|(?:par|nominal)\s+value\s+split)\b",
    re.IGNORECASE,
)
_FORWARD_SPLIT_AR_RE = re.compile(
    r"(?:تجزيه\s+(?:السهم|الاسهم|اسهم|القيمه\s+الاسميه)|تقسيم\s+(?:السهم|الاسهم|القيمه\s+الاسميه)|"
    r"(?:تعديل|تخفيض)\s+القيمه\s+الاسميه\s+(?:للسهم\s+)?من\s+\d)"
)

_PAR_CHANGE_EN_RE = re.compile(
    r"(?:par|nominal)\s+value\s+(?:from|of)\s+(?:egp|usd|eur|\$|le)?\s*(\d+(?:\.\d+)?)\s*"
    r"(?:egp|usd|eur|le)?\s+to\s+(?:egp|usd|eur|\$|le)?\s*(\d+(?:\.\d+)?)",
    re.IGNORECASE,
)
_PAR_CHANGE_AR_RE = re.compile(
    r"القيمه\s+الاسميه\s+(?:للسهم\s+)?من\s+(\d+(?:\.\d+)?)\s*(?:جنيه|جنيها|دولار|يورو)?\s*"
    r"(?:مصري|امريكي)?\s*الي\s+(\d+(?:\.\d+)?)"
)
_SPLIT_RATIO_EN_PATTERNS = (
    re.compile(
        r"\b(\d+(?:\.\d+)?)\s*(?:-for-|\s+for\s+|:)\s*(\d+(?:\.\d+)?)\s*"
        r"(?:reverse\s+)?(?:stock\s+|share\s+)?split\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?:stock\s+|share\s+)?split\s*(?:of|at|ratio)?\s*(\d+(?:\.\d+)?)\s*"
        r"(?:-for-|\s+for\s+|:)\s*(\d+(?:\.\d+)?)",
        re.IGNORECASE,
    ),
)
_SPLIT_RATIO_AR_RE = re.compile(
    r"بواقع\s*(\d+(?:\.\d+)?)\s*سهم(?:ا)?\s*(?:جديد(?:ا)?\s*)?لكل\s*(\d+(?:\.\d+)?)\s*(?:اسهم|سهم)"
)
_SPLIT_EX_DATE_EN_RE = re.compile(
    r"(?:Effective\s+Date|Ex-(?:Split(?:\s+Date)?|Date))\s*:\s*(\d{2}/\d{2}/\d{4})",
    re.IGNORECASE,
)
_SPLIT_EX_DATE_AR_RE = re.compile(
    r"(?:اعتبارا\s+من\s+بدايه\s+جلسه\s+تداول|تاريخ\s+تداول\s+الاسهم\s+بعد\s+التجزيه)[^\d]{0,20}(\d{2}/\d{2}/\d{4})"
)

_STOCK_DIV_TRIGGER_EN_RE = re.compile(
    r"\b(?:stock\s+dividends?|bonus\s+shares?|free\s+shares?|gratuitous\s+shares?|share\s+dividends?)\b",
    re.IGNORECASE,
)
_STOCK_DIV_TRIGGER_AR_RE = re.compile(
    r"(?:(?:توزيع(?:ات)?\s+)?(?:ال)?اسهم\s+(?:ال)?مجانيه|سهم\s+مجاني|باسهم\s+مجانيه|زياده\s+مجانيه|توزيع\s+مجاني)"
)
_BONUS_RATIO_EN_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s+bonus\s+share[s]?\s+for\s+(?:every|each)\s+(\d+(?:\.\d+)?)",
    re.IGNORECASE,
)
_BONUS_RATIO_AR_RE = re.compile(
    r"بواقع\s*(\d+(?:\.\d+)?)\s*سهم\s*مجاني\s*لكل\s*(\d+(?:\.\d+)?)\s*(?:اسهم|سهم)(?:\s*(?:اصليه|اصلي))?"
)
_CAP_INCREASE_PAIR_AR_RE = re.compile(
    r"من\s+([\d,]+(?:\.\d+)?)\s*(?:جنيه|دولار|يورو)?[^.\n]{0,40}?الي\s+([\d,]+(?:\.\d+)?)"
)
_EX_DATE_AR_PATTERNS = (
    re.compile(r"تاريخ\s+التداول\s+علي\s+السهم\s+غير\s+محمل\s+بالحق\s*:\s*(\d{2}/\d{2}/\d{4})"),
    re.compile(r"تاريخ\s+تحريك\s+الحدود\s+السعريه\s*:\s*(\d{2}/\d{2}/\d{4})"),
)

_CASH_DIV_EN_RE = re.compile(
    r"\b(?:cash\s+dividends?|type\s+of\s+dividend\s*:\s*cash|declares\s+cash)\b",
    re.IGNORECASE,
)
_CASH_DIV_AR_RE = re.compile(
    r"(?:توزيع\s+نقدي|توزيعات\s+نقديه|ارباح\s+نقديه|توزيع\s+الكوبون|صرف\s+الكوبون)"
)

_RIGHTS_ISSUE_EN_RE = re.compile(r"\brights?\s+(?:issue|offering)s?\b", re.IGNORECASE)
_RIGHTS_ISSUE_AR_RE = re.compile(
    r"(?:حق\s+اكتتاب|حقوق\s+الاولويه|قيد\s+حق\s+الاكتتاب|نشره\s+الاكتتاب\s+الخاصه\s+بزياده\s+راس\s+مال)"
)

_CASH_CAP_INCREASE_EN_RE = re.compile(
    r"\b(?:cash\s+capital\s+increase|capital\s+increase\b[^\n]{0,40}\bin\s+cash|paid\s+in\s+cash)\b",
    re.IGNORECASE,
)
_CASH_CAP_INCREASE_AR_RE = re.compile(
    r"(?:زياده\s+راس\s+المال[^\n]{0,40}نقدا|اكتتاب\s+نقدي|سداد\s+نقدي)"
)
_GENERIC_CAP_INCREASE_EN_RE = re.compile(r"\bcapital\s+increase\b", re.IGNORECASE)
_GENERIC_CAP_INCREASE_AR_RE = re.compile(r"زياده\s+(?:راس\s+المال|راسمال)")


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


def _normalize_arabic(text: str) -> str:
    cleaned = (text or "").translate(_ARABIC_DIGIT_TABLE)
    cleaned = _ARABIC_DIACRITICS_RE.sub("", cleaned)
    cleaned = (
        _ARABIC_ALEF_RE.sub("ا", cleaned)
        .replace("ة", "ه")
        .replace("ى", "ي")
        .replace("ؤ", "و")
        .replace("ئ", "ي")
    )
    return _WHITESPACE_RE.sub(" ", cleaned).strip().lower()


def _extract_published_date(published_at: str | None) -> str:
    raw = str(published_at or "").strip()
    if not raw:
        return ""
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            return dt.date().isoformat()
        return dt.astimezone(CAIRO).date().isoformat()
    except ValueError:
        if len(raw) >= 10:
            try:
                return date.fromisoformat(raw[:10]).isoformat()
            except ValueError:
                return ""
        return ""


def _is_truncated_body(body: str, body_ar: str) -> bool:
    b = (body or "").strip()
    ba = (body_ar or "").strip()
    b_empty = (not b) or bool(_RSC_PLACEHOLDER_RE.fullmatch(b))
    ba_empty = (not ba) or bool(_RSC_PLACEHOLDER_RE.fullmatch(ba))
    return b_empty and ba_empty


def _extract_snippet(
    title: str,
    title_ar: str,
    body: str,
    body_ar: str,
    match_span_text: str | None = None,
    max_len: int = 180,
) -> str:
    clean_parts: list[str] = []
    for raw in (body, body_ar, title, title_ar):
        text = _WHITESPACE_RE.sub(" ", str(raw or "")).strip()
        if text and not _RSC_PLACEHOLDER_RE.fullmatch(text):
            clean_parts.append(text)

    if match_span_text:
        needle = _WHITESPACE_RE.sub(" ", match_span_text).strip().lower()
        if needle:
            for part in clean_parts:
                idx = part.lower().find(needle)
                if idx != -1:
                    half = max(0, (max_len - len(needle)) // 2)
                    start = max(0, idx - half)
                    end = min(len(part), start + max_len)
                    excerpt = part[start:end].strip()
                    if start > 0:
                        excerpt = "..." + excerpt.lstrip()
                    if end < len(part):
                        excerpt = excerpt[: max_len - 3].rstrip() + "..."
                    return excerpt

    primary_title = _WHITESPACE_RE.sub(" ", title or title_ar or "").strip()
    primary_body = ""
    for raw_b in (body, body_ar):
        cleaned_b = _WHITESPACE_RE.sub(" ", str(raw_b or "")).strip()
        if cleaned_b and not _RSC_PLACEHOLDER_RE.fullmatch(cleaned_b):
            primary_body = cleaned_b
            break
    combined = f"{primary_title} | {primary_body}" if (primary_title and primary_body and primary_body != primary_title) else (primary_title or primary_body)
    if len(combined) <= max_len:
        return combined
    return combined[: max_len - 3].rstrip() + "..."


def _resolve_candidate_symbol(item: dict) -> tuple[str | None, bool]:
    raw_symbol = str(item.get("symbol") or "").strip().upper()
    if raw_symbol and _SYMBOL_RE.fullmatch(raw_symbol):
        return raw_symbol, False

    found: list[str] = []
    seen: set[str] = set()

    def _add_ticker(candidate: str) -> None:
        sym = str(candidate or "").strip().upper()
        if sym.endswith(".CA"):
            sym = sym[:-3]
        if sym and _SYMBOL_RE.fullmatch(sym) and sym not in seen:
            seen.add(sym)
            found.append(sym)

    facts_raw = item.get("facts_json")
    facts: dict = {}
    if isinstance(facts_raw, dict):
        facts = facts_raw
    elif isinstance(facts_raw, str) and facts_raw.strip():
        try:
            parsed = json.loads(facts_raw)
            if isinstance(parsed, dict):
                facts = parsed
        except ValueError:
            facts = {}
    issuer_ev = facts.get("issuer_evidence") if isinstance(facts.get("issuer_evidence"), dict) else {}
    for t in issuer_ev.get("tickers") or []:
        _add_ticker(str(t))

    title = str(item.get("title") or "")
    body = str(item.get("body") or "")
    for m in _TICKER_CA_RE.finditer(f"{title}\n{body}"):
        _add_ticker(m.group(1))

    if len(found) == 1:
        return found[0], False
    if len(found) > 1:
        return None, True
    return None, False


def _make_candidate_record(
    *,
    event_id: str,
    published_at: str,
    published_date: str,
    symbol: str | None,
    isin: str,
    action_type: str,
    status: str,
    ratio_text: str | None,
    ex_date: str | None,
    factor: float | None,
    reason: str,
    snippet: str,
    title: str,
    title_ar: str,
    source_url: str,
) -> dict:
    return {
        "event_id": event_id,
        "published_at": published_at,
        "published_date": published_date,
        "symbol": symbol,
        "isin": isin or None,
        "action_type": action_type,
        "status": status,
        "review_required": True,
        "verified": False,
        "extracted_ratio_text": ratio_text,
        "extracted_effective_session": ex_date,
        "proposed_price_factor": round(factor, 6) if (status == "candidate" and factor is not None) else None,
        "reason": reason,
        "matched_snippet": snippet,
        "title": title or title_ar,
        "title_ar": title_ar,
        "source_url": source_url,
    }


def classify_disclosure_candidate(row: sqlite3.Row | dict) -> tuple[dict | None, str | None]:
    """Conservatively classify one archived disclosure as an unverified candidate or reject noise."""
    item = dict(row)
    event_id = str(item.get("event_id") or "").strip()
    isin = str(item.get("isin") or "").strip().upper()
    event_type = str(item.get("event_type") or "").strip().lower()
    title = str(item.get("title") or "").strip()
    title_ar = str(item.get("title_ar") or "").strip()
    body = str(item.get("body") or "").strip()
    body_ar = str(item.get("body_ar") or "").strip()
    source_url = str(item.get("source_url") or "").strip()
    published_at = str(item.get("published_at") or "").strip()
    published_date = _extract_published_date(published_at)

    en_text = f"{title}\n{body}"
    norm_all = _normalize_arabic("\n".join([title, title_ar, body, body_ar]))

    # 1. Fixed-income / member pre-filter
    if (
        event_id.lower().startswith("membernews:")
        or isin.startswith(("EGB", "EGT"))
        or _FIXED_INCOME_EN_RE.search(en_text)
        or _FIXED_INCOME_AR_RE.search(norm_all)
    ):
        return None, "fixed_income_or_member"

    # 2. Non-adjusting corporate traps
    if _NON_ADJUSTING_EN_RE.search(en_text) or _NON_ADJUSTING_AR_RE.search(norm_all):
        return None, "non_adjusting_corporate_notice"

    # 3. Cash-funded non-split capital increase traps (ESOP, M&A share swaps, post-sub cash listings)
    if _CASH_CAP_TRAP_EN_RE.search(en_text) or _CASH_CAP_TRAP_AR_RE.search(norm_all):
        return None, "cash_capital_increase"

    symbol, ambiguous_symbol = _resolve_candidate_symbol(item)
    truncated = _is_truncated_body(body, body_ar)

    # A. Stock Split / Reverse Split
    rev_en = _REVERSE_SPLIT_EN_RE.search(en_text)
    rev_ar = _REVERSE_SPLIT_AR_RE.search(norm_all)
    fwd_en = None if (rev_en or rev_ar) else _FORWARD_SPLIT_EN_RE.search(en_text)
    fwd_ar = None if (rev_en or rev_ar) else _FORWARD_SPLIT_AR_RE.search(norm_all)

    if rev_en or rev_ar or fwd_en or fwd_ar:
        is_reverse = bool(rev_en or rev_ar)
        action_type = "reverse_split" if is_reverse else "stock_split"
        trigger_text = (rev_en or fwd_en).group(0) if (rev_en or fwd_en) else None

        split_ratios: list[tuple[float, str]] = []
        for match in _PAR_CHANGE_EN_RE.finditer(en_text):
            old_par, new_par = float(match.group(1)), float(match.group(2))
            if old_par > 0 and new_par > 0 and old_par != new_par:
                split_ratios.append((new_par / old_par, match.group(0).strip()))
                trigger_text = trigger_text or match.group(0).strip()
        for match in _PAR_CHANGE_AR_RE.finditer(norm_all):
            old_par, new_par = float(match.group(1)), float(match.group(2))
            if old_par > 0 and new_par > 0 and old_par != new_par:
                split_ratios.append((new_par / old_par, match.group(0).strip()))
        for pat in _SPLIT_RATIO_EN_PATTERNS:
            for match in pat.finditer(en_text):
                new_s, old_s = float(match.group(1)), float(match.group(2))
                if new_s > 0 and old_s > 0 and new_s != old_s:
                    split_ratios.append((old_s / new_s, match.group(0).strip()))
                    trigger_text = trigger_text or match.group(0).strip()
        for match in _SPLIT_RATIO_AR_RE.finditer(norm_all):
            new_s, old_s = float(match.group(1)), float(match.group(2))
            if new_s > 0 and old_s > 0 and new_s != old_s:
                split_ratios.append((old_s / new_s, match.group(0).strip()))

        ex_dates: list[str] = []
        for match in _SPLIT_EX_DATE_EN_RE.finditer(en_text):
            if parsed_d := _parse_ddmmyyyy(match.group(1)):
                ex_dates.append(parsed_d)
        for match in _SPLIT_EX_DATE_AR_RE.finditer(norm_all):
            if parsed_d := _parse_ddmmyyyy(match.group(1)):
                ex_dates.append(parsed_d)

        distinct_factors = {round(f, 8) for f, _ in split_ratios}
        distinct_dates = set(ex_dates)
        direction_invalid = any((f <= 1.0 if is_reverse else f >= 1.0) for f, _ in split_ratios)
        ratio_text = "; ".join(dict.fromkeys(r_txt for _, r_txt in split_ratios)) or None
        ex_date = ex_dates[0] if len(distinct_dates) == 1 else None
        snippet = _extract_snippet(title, title_ar, body, body_ar, trigger_text)

        if len(distinct_factors) > 1 or len(distinct_dates) > 1 or direction_invalid:
            return (
                _make_candidate_record(
                    event_id=event_id, published_at=published_at, published_date=published_date,
                    symbol=symbol, isin=isin, action_type=action_type, status="unresolved",
                    ratio_text=ratio_text, ex_date=ex_date, factor=None,
                    reason="conflicting_split_ratio_or_date", snippet=snippet,
                    title=title, title_ar=title_ar, source_url=source_url,
                ),
                None,
            )
        if truncated:
            return (
                _make_candidate_record(
                    event_id=event_id, published_at=published_at, published_date=published_date,
                    symbol=symbol, isin=isin, action_type=action_type, status="unresolved",
                    ratio_text=ratio_text, ex_date=ex_date, factor=None,
                    reason="truncated_disclosure_body", snippet=snippet,
                    title=title, title_ar=title_ar, source_url=source_url,
                ),
                None,
            )
        if symbol is None or ambiguous_symbol:
            return (
                _make_candidate_record(
                    event_id=event_id, published_at=published_at, published_date=published_date,
                    symbol=None, isin=isin, action_type=action_type, status="unresolved",
                    ratio_text=ratio_text, ex_date=ex_date, factor=None,
                    reason="missing_or_ambiguous_symbol", snippet=snippet,
                    title=title, title_ar=title_ar, source_url=source_url,
                ),
                None,
            )
        if len(distinct_factors) != 1:
            return (
                _make_candidate_record(
                    event_id=event_id, published_at=published_at, published_date=published_date,
                    symbol=symbol, isin=isin, action_type=action_type, status="unresolved",
                    ratio_text=None, ex_date=ex_date, factor=None,
                    reason="split_missing_ratio_or_attachment_only", snippet=snippet,
                    title=title, title_ar=title_ar, source_url=source_url,
                ),
                None,
            )

        factor = split_ratios[0][0]
        return (
            _make_candidate_record(
                event_id=event_id, published_at=published_at, published_date=published_date,
                symbol=symbol, isin=isin, action_type=action_type, status="candidate",
                ratio_text=ratio_text, ex_date=ex_date, factor=factor,
                reason="reverse_split_ratio_detected" if is_reverse else "stock_split_ratio_detected",
                snippet=snippet, title=title, title_ar=title_ar, source_url=source_url,
            ),
            None,
        )

    # B. Stock Dividend / Bonus Shares / Free-Share Capital Increase
    stock_div_en = _STOCK_DIV_TRIGGER_EN_RE.search(en_text)
    stock_div_ar = _STOCK_DIV_TRIGGER_AR_RE.search(norm_all)
    if stock_div_en or stock_div_ar:
        trigger_text = stock_div_en.group(0) if stock_div_en else None
        sd_ratios: list[tuple[float, str]] = []

        for pat in (*_STOCK_DIVIDEND_RATIO_PATTERNS, _BONUS_RATIO_EN_RE):
            for match in pat.finditer(en_text):
                bonus, base = float(match.group(1)), float(match.group(2))
                if bonus > 0 and base > 0:
                    sd_ratios.append((base / (base + bonus), match.group(0).strip()))
                    trigger_text = match.group(0).strip()

        for match in _BONUS_RATIO_AR_RE.finditer(norm_all):
            bonus, base = float(match.group(1)), float(match.group(2))
            if bonus > 0 and base > 0:
                sd_ratios.append((base / (base + bonus), match.group(0).strip()))

        if not sd_ratios:
            for match in _CAP_INCREASE_PAIR_AR_RE.finditer(norm_all):
                old_s, new_s = match.group(1), match.group(2)
                try:
                    old_cap = float(old_s.replace(",", ""))
                    new_cap = float(new_s.replace(",", ""))
                except ValueError:
                    continue
                if old_cap > 0 and new_cap > old_cap:
                    sd_ratios.append((old_cap / new_cap, f"capital {old_s} -> {new_s} (free shares)"))

        ex_dates = [
            parsed_d
            for match in _EX_DIVIDEND_DATE_RE.finditer(en_text)
            if (parsed_d := _parse_ddmmyyyy(match.group(1))) is not None
        ]
        for pat in _EX_DATE_AR_PATTERNS:
            for match in pat.finditer(norm_all):
                if parsed_d := _parse_ddmmyyyy(match.group(1)):
                    ex_dates.append(parsed_d)

        distinct_factors = {round(f, 8) for f, _ in sd_ratios}
        distinct_dates = set(ex_dates)
        ratio_text = "; ".join(dict.fromkeys(r_txt for _, r_txt in sd_ratios)) or None
        ex_date = ex_dates[0] if len(distinct_dates) == 1 else None
        snippet = _extract_snippet(title, title_ar, body, body_ar, trigger_text)

        has_cash_phrase = bool(_CASH_DIV_EN_RE.search(en_text) or _CASH_DIV_AR_RE.search(norm_all))
        if has_cash_phrase and len(distinct_factors) != 1:
            return (
                _make_candidate_record(
                    event_id=event_id, published_at=published_at, published_date=published_date,
                    symbol=symbol, isin=isin, action_type="stock_dividend", status="unresolved",
                    ratio_text=ratio_text, ex_date=ex_date, factor=None,
                    reason="ambiguous_cash_and_stock_dividend", snippet=snippet,
                    title=title, title_ar=title_ar, source_url=source_url,
                ),
                None,
            )

        if len(distinct_factors) > 1 or len(distinct_dates) > 1:
            return (
                _make_candidate_record(
                    event_id=event_id, published_at=published_at, published_date=published_date,
                    symbol=symbol, isin=isin, action_type="stock_dividend", status="unresolved",
                    ratio_text=ratio_text, ex_date=ex_date, factor=None,
                    reason="conflicting_ratio_or_ex_date", snippet=snippet,
                    title=title, title_ar=title_ar, source_url=source_url,
                ),
                None,
            )

        if truncated:
            return (
                _make_candidate_record(
                    event_id=event_id, published_at=published_at, published_date=published_date,
                    symbol=symbol, isin=isin, action_type="stock_dividend", status="unresolved",
                    ratio_text=ratio_text, ex_date=ex_date, factor=None,
                    reason="truncated_disclosure_body", snippet=snippet,
                    title=title, title_ar=title_ar, source_url=source_url,
                ),
                None,
            )

        if symbol is None or ambiguous_symbol:
            return (
                _make_candidate_record(
                    event_id=event_id, published_at=published_at, published_date=published_date,
                    symbol=None, isin=isin, action_type="stock_dividend", status="unresolved",
                    ratio_text=ratio_text, ex_date=ex_date, factor=None,
                    reason="missing_or_ambiguous_symbol", snippet=snippet,
                    title=title, title_ar=title_ar, source_url=source_url,
                ),
                None,
            )

        if len(distinct_factors) == 1:
            factor = sd_ratios[0][0]
            reason = (
                "stock_dividend_ratio_and_ex_date_detected"
                if ex_date
                else "stock_dividend_ratio_without_ex_date"
            )
            return (
                _make_candidate_record(
                    event_id=event_id, published_at=published_at, published_date=published_date,
                    symbol=symbol, isin=isin, action_type="stock_dividend", status="candidate",
                    ratio_text=ratio_text, ex_date=ex_date, factor=factor,
                    reason=reason, snippet=snippet,
                    title=title, title_ar=title_ar, source_url=source_url,
                ),
                None,
            )

        return (
            _make_candidate_record(
                event_id=event_id, published_at=published_at, published_date=published_date,
                symbol=symbol, isin=isin, action_type="stock_dividend", status="unresolved",
                ratio_text=None, ex_date=ex_date, factor=None,
                reason="stock_dividend_attachment_only_missing_ratio", snippet=snippet,
                title=title, title_ar=title_ar, source_url=source_url,
            ),
            None,
        )

    # C. Cash-Only Dividend Rejection
    if event_type == "dividend" or _CASH_DIV_EN_RE.search(en_text) or _CASH_DIV_AR_RE.search(norm_all):
        return None, "cash_dividend"

    # D. Pre-Emptive Rights Issue
    rights_en = _RIGHTS_ISSUE_EN_RE.search(en_text)
    rights_ar = _RIGHTS_ISSUE_AR_RE.search(norm_all)
    if rights_en or rights_ar:
        trigger_text = rights_en.group(0) if rights_en else None
        snippet = _extract_snippet(title, title_ar, body, body_ar, trigger_text)
        reason = "rights_issue_missing_or_ambiguous_symbol" if (symbol is None or ambiguous_symbol) else "rights_issue_requires_terp_review"
        return (
            _make_candidate_record(
                event_id=event_id, published_at=published_at, published_date=published_date,
                symbol=symbol if not ambiguous_symbol else None, isin=isin,
                action_type="rights_issue", status="unresolved",
                ratio_text=None, ex_date=None, factor=None,
                reason=reason, snippet=snippet,
                title=title, title_ar=title_ar, source_url=source_url,
            ),
            None,
        )

    # E. Cash-Only Capital Increase Rejection vs Ambiguous Capital Action
    if _CASH_CAP_INCREASE_EN_RE.search(en_text) or _CASH_CAP_INCREASE_AR_RE.search(norm_all):
        return None, "cash_capital_increase"

    cap_en = _GENERIC_CAP_INCREASE_EN_RE.search(en_text)
    cap_ar = _GENERIC_CAP_INCREASE_AR_RE.search(norm_all)
    if event_type == "capital_action" or cap_en or cap_ar:
        trigger_text = cap_en.group(0) if cap_en else None
        snippet = _extract_snippet(title, title_ar, body, body_ar, trigger_text)
        reason = "truncated_disclosure_body" if truncated else "ambiguous_capital_action_funding_unspecified"
        return (
            _make_candidate_record(
                event_id=event_id, published_at=published_at, published_date=published_date,
                symbol=symbol if not ambiguous_symbol else None, isin=isin,
                action_type="capital_action", status="unresolved",
                ratio_text=None, ex_date=None, factor=None,
                reason=reason, snippet=snippet,
                title=title, title_ar=title_ar, source_url=source_url,
            ),
            None,
        )

    # F. Everything else
    return None, "routine_or_unrelated"


def _load_manifest_index(manifest_path: Path | None = None) -> dict:
    path = manifest_path or DEFAULT_MANIFEST
    event_ids: set[str] = set()
    source_urls: set[str] = set()
    symbol_sessions: set[tuple[str, str]] = set()
    verified_windows: list[tuple[str, str, date]] = []

    if path.exists():
        raw = json.loads(path.read_text(encoding="utf-8"))
        actions = raw.get("actions", []) if isinstance(raw, dict) else list(raw)
        for item in actions:
            if not isinstance(item, dict):
                continue
            m_eid = str(item.get("event_id") or "").strip()
            m_url = str(item.get("source_url") or "").strip()
            m_sym = str(item.get("symbol") or "").strip().upper()
            m_eff = str(item.get("effective_session") or "").strip()
            m_type = str(item.get("action_type") or "").strip().lower()
            m_status = str(item.get("status") or ("verified" if item.get("verified") else "unresolved")).strip().lower()
            m_verified = bool(item.get("verified")) and m_status == "verified"

            if m_eid:
                event_ids.add(m_eid)
            if m_url:
                source_urls.add(m_url)
            if m_sym and m_eff:
                try:
                    eff_date = date.fromisoformat(m_eff)
                except ValueError:
                    continue
                symbol_sessions.add((m_sym, eff_date.isoformat()))
                if m_verified and m_type:
                    verified_windows.append((m_sym, m_type, eff_date))

    return {
        "manifest_path": str(path),
        "event_ids": event_ids,
        "source_urls": source_urls,
        "symbol_sessions": symbol_sessions,
        "verified_windows": verified_windows,
    }


def _match_manifest_reason(candidate: dict, manifest_index: dict) -> str | None:
    eid = str(candidate.get("event_id") or "").strip()
    if eid and eid in manifest_index["event_ids"]:
        return "event_id"

    url = str(candidate.get("source_url") or "").strip()
    if url and url in manifest_index["source_urls"]:
        return "source_url"

    sym = candidate.get("symbol")
    ex_date = candidate.get("extracted_effective_session")
    if sym and ex_date and (sym, ex_date) in manifest_index["symbol_sessions"]:
        return "symbol_effective_session"

    pub_date_raw = candidate.get("published_date")
    act_type = str(candidate.get("action_type") or "").strip().lower()
    if sym and not ex_date and pub_date_raw:
        try:
            pub_date = date.fromisoformat(str(pub_date_raw))
        except ValueError:
            return None
        for m_sym, m_type, m_eff in manifest_index["verified_windows"]:
            if m_sym == sym and m_type == act_type and 0 <= (m_eff - pub_date).days <= 45:
                return "superseded_verified_action"
    return None


def scan_disclosure_candidates(
    conn: sqlite3.Connection,
    manifest_path: Path | None = None,
    *,
    include_recorded: bool = False,
    limit: int | None = None,
) -> dict:
    """Strictly read-only scan of archived disclosure_events for unverified corporate-action candidates."""
    manifest_index = _load_manifest_index(manifest_path)
    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    if "disclosure_events" not in tables:
        return {
            "read_only": True,
            "auto_applied": False,
            "table_present": False,
            "manifest_path": manifest_index["manifest_path"],
            "scanned_disclosures": 0,
            "candidate_count": 0,
            "unresolved_count": 0,
            "pending_count": 0,
            "already_in_manifest_count": 0,
            "rejected_counts": {},
            "candidates": [],
        }

    cols = [row[1] for row in conn.execute("PRAGMA table_info(disclosure_events)").fetchall()]
    rows = conn.execute(
        """
        SELECT * FROM (
            SELECT *, ROW_NUMBER() OVER(PARTITION BY event_id ORDER BY known_at DESC, content_hash DESC) AS revision
            FROM disclosure_events
        )
        WHERE revision = 1
        ORDER BY published_at DESC, event_id DESC
        """
    ).fetchall()

    rejected_counts: dict[str, int] = {}
    candidates: list[dict] = []
    candidate_count = 0
    unresolved_count = 0
    already_in_manifest_count = 0

    for raw in rows:
        item = dict(zip(cols, raw))
        candidate, reject_bucket = classify_disclosure_candidate(item)
        if candidate is None:
            key = reject_bucket or "routine_or_unrelated"
            rejected_counts[key] = rejected_counts.get(key, 0) + 1
            continue

        match_reason = _match_manifest_reason(candidate, manifest_index)
        in_manifest = match_reason is not None
        candidate["in_manifest"] = in_manifest
        candidate["manifest_match_reason"] = match_reason

        if in_manifest:
            already_in_manifest_count += 1
            if not include_recorded:
                continue
        else:
            if candidate["status"] == "candidate":
                candidate_count += 1
            else:
                unresolved_count += 1

        candidates.append(candidate)

    if limit is not None and limit >= 0:
        candidates = candidates[:limit]

    return {
        "read_only": True,
        "auto_applied": False,
        "table_present": True,
        "manifest_path": manifest_index["manifest_path"],
        "scanned_disclosures": len(rows),
        "candidate_count": candidate_count,
        "unresolved_count": unresolved_count,
        "pending_count": candidate_count + unresolved_count,
        "already_in_manifest_count": already_in_manifest_count,
        "rejected_counts": rejected_counts,
        "candidates": candidates,
    }
