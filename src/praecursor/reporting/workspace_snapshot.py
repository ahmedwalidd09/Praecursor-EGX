"""Bounded, local projection of existing cloud research for the local dashboard."""
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
import gzip
from hashlib import file_digest
import io
import json
import logging
import math
from pathlib import Path, PurePosixPath
import sqlite3
from tempfile import NamedTemporaryFile, TemporaryDirectory
from threading import Lock, local as thread_local
from time import monotonic
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener
from zipfile import BadZipFile, ZipFile

from praecursor.analysis.published_history import original_predictions
from praecursor.core.sessions import completed_session, is_session
from praecursor.data.canonical import select_candle
from praecursor.reporting.overview import overview
from praecursor.reporting.snapshot_transport import GitHubAssetRedirect, open_with_retry

_LOG = logging.getLogger("praecursor.reporting.workspace_snapshot")

REPO = "ahmedwalidd09/Praecursor-EGX"
RELEASE_ROOT = f"https://github.com/{REPO}/releases/download"
DATABASE_ASSET = f"{RELEASE_ROOT}/db-latest/praecursor.db.gz"
SNAPSHOT_ASSET = f"{RELEASE_ROOT}/db-latest/workspace-snapshot.json.gz"
VALIDATION_ASSET = f"{RELEASE_ROOT}/models-latest/model-state.zip"
DATABASE_BYTES = 96 * 1024 * 1024
VALIDATION_ASSET_BYTES = 48 * 1024 * 1024
REPORT_MEMBER_BYTES = 256 * 1024
UNCOMPRESSED_BYTES = 384 * 1024 * 1024
MAX_BYTES = 4_000_000
SNAPSHOT_ASSET_BYTES = MAX_BYTES
MAX_SIGNALS = 500
MAX_HISTORY = 1500
MAX_CHART_SYMBOLS = 40
MAX_CHART_BARS = 120
CHECK_INTERVAL = 300
RETRY_INTERVAL = 60
VERSION = 1
REQUIRED_TABLES = frozenset({"source_prices", "scanner_runs", "scanner_signals"})
REQUIRED_DATA_KEYS = frozenset({
    "scan", "price_session", "target_session", "signals", "history", "outcomes", "validation", "research",
})

SIGNAL_FIELDS = (
    "symbol", "company", "latest_close", "feature_session", "feature_version", "legacy",
    "opportunity_score", "candidate_rank", "selection_reasons", "source_status", "data_quality_score",
    "consensus_confidence", "next_day_score", "next_day_label", "next_day_target", "next_day_stop_loss",
    "next_day_probability", "next_day_reasons", "swing_score", "swing_label", "swing_target", "swing_stop_loss",
    "swing_probability", "model_version", "swing_model_version", "adaptive_levels",
)
PLAN_FIELDS = ("policy", "horizon_sessions", "status", "atr14", "target_reason", "stop_reason",
               "gross_reward_risk", "net_reward_risk", "scenario_cost_bps")
SHORTLIST_FIELDS = ("policy", "as_of", "status", "currency", "exclusion")
HISTORY_FIELDS = (
    "run_id", "symbol", "company", "session", "feature_session", "published_at", "candidate_rank",
    "horizon", "reference", "target", "stop", "actual_high", "actual_close", "close_change_pct",
    "status", "trade_category", "net_return_pct", "outcome_status", "quote_currency",
    "session_confirmed", "resolved_session", "plan_version", "selection_policy",
)
PERFORMANCE_FIELDS = (
    "status", "sessions", "selections", "mean_net_return_pct", "universe_mean_net_return_pct",
    "stressed_net_return_pct", "excess_95pct_interval", "selection_policy", "by_selection_policy",
    "basis", "cost_scenario", "limitations",
)
DISCLOSURE_STUDY_FIELDS = (
    "version", "sessions", "pairs", "resolved", "unresolved", "coverage",
    "eligible_symbol_sessions", "observed_issuer_sessions", "mean_excess_pct",
    "stressed_excess_pct", "interval_95", "minimum_pairs", "interpretation",
)
VALIDATION_FIELDS = (
    "status", "promoted", "reason", "horizon", "test_start", "test_end",
    "promotion_reasons", "data_cutoff", "input_fingerprint",
)
METRICS_FIELDS = (
    "precision_at_5", "sessions", "selected", "resolved_selected", "session_coverage",
    "execution_coverage", "unresolved_selected", "net_expectancy_pct",
)
PAPER_FIELDS = (
    "status", "session", "sessions", "pending_sessions", "trades", "equity",
    "net_return_pct", "max_drawdown_pct", "expectancy_egp", "win_rate",
    "policy_hash", "basis",
)
PAPER_ORDER_FIELDS = (
    "session", "symbol", "candidate_rank", "sector", "quantity", "reference",
    "target", "stop", "avg_turnover", "decision", "reasons", "outcome",
)
DISCLOSURE_FEED_FIELDS = ("feed", "checked_at", "last_success_at", "status", "message", "record_count")
DISCLOSURE_EVENT_FIELDS = (
    "event_id", "symbol", "isin", "published_at", "first_seen_at", "known_at",
    "event_type", "title", "title_ar", "source_url", "facts",
)


def subset(row, keys):
    return {key: row[key] for key in keys if key in row}


def stamp(value):
    result = datetime.fromisoformat(value)
    if result.tzinfo is None:
        raise ValueError("Workspace timestamp needs a timezone")
    return result


def session(value):
    if not value:
        return date.min
    result = date.fromisoformat(value)
    if value != result.isoformat():
        raise ValueError("Workspace session needs ISO date format")
    return result


def _finite_tree(value):
    if isinstance(value, float):
        return math.isfinite(value)
    if isinstance(value, dict):
        return all(isinstance(k, str) and _finite_tree(v) for k, v in value.items())
    if isinstance(value, list):
        return all(_finite_tree(v) for v in value)
    return True


def _open_readonly_snapshot(database):
    conn = sqlite3.connect(Path(database).resolve().as_uri() + "?mode=ro&immutable=1", uri=True)
    conn.execute("PRAGMA trusted_schema=OFF")
    return conn


def chart_series(conn, symbols, cutoff, max_bars=MAX_CHART_BARS):
    """Extract bounded canonical daily OHLCV bars for inspected/shortlisted symbols."""
    ordered = []
    seen = set()
    for sym in symbols:
        if isinstance(sym, str) and sym and sym not in seen:
            seen.add(sym)
            ordered.append(sym)
        if len(ordered) >= MAX_CHART_SYMBOLS:
            break
    if not ordered or not cutoff:
        return {}
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "source_prices" not in tables:
        return {}
    conn.row_factory = sqlite3.Row
    start = (date.fromisoformat(cutoff) - timedelta(days=260)).isoformat()
    placeholders = ",".join("?" for _ in ordered)
    rows = conn.execute(
        f"""SELECT ticker, trade_date, source, open, high, low, close, volume, confidence, collected_at
            FROM source_prices
            WHERE ticker IN ({placeholders}) AND date(trade_date) BETWEEN ? AND ?
            ORDER BY ticker, trade_date, source""",
        (*ordered, start, cutoff),
    ).fetchall()
    grouped = {}
    for row in rows:
        day = str(row["trade_date"])[:10]
        grouped.setdefault(row["ticker"], {}).setdefault(day, []).append(row)
    series = {}
    for sym in ordered:
        days = grouped.get(sym, {})
        bars = []
        for day in sorted(days):
            try:
                d = date.fromisoformat(day)
            except ValueError:
                continue
            if not is_session(d):
                continue
            candle = select_candle(days[day])
            if candle is not None:
                bars.append([
                    candle.session, candle.open, candle.high, candle.low,
                    candle.close, candle.volume, candle.agreeing_sources,
                ])
        if bars:
            series[sym] = bars[-max_bars:]
    return series


def projection(database, validation_dir, as_of, asset_identity, partial_failures=None):
    """Select the same original pre-open run used by the daily briefing."""
    with closing(_open_readonly_snapshot(database)) as conn:
        rows = [r for r in original_predictions(conn) if r["feature_session"]]
        original = max(rows, key=lambda row: row["target_session"], default=None)
        if original is None:
            raise ValueError("No original saved scan for the workspace")
        outcome_exists = conn.execute("SELECT 1 FROM sqlite_master WHERE name='verified_outcomes'").fetchone()
        verified = conn.execute("SELECT max(resolved_session) FROM verified_outcomes").fetchone()[0] if outcome_exists else None
    raw = overview(database, run_id=original["run_id"], validation_dir=validation_dir, include_private=True, immutable=True)
    signals = [dict(subset(r, SIGNAL_FIELDS),
                    shortlist=subset(r["shortlist"], SHORTLIST_FIELDS) if r["shortlist"] else None,
                    plans={h: subset(plan, PLAN_FIELDS) for h, plan in r["plans"].items() if plan})
               for r in raw["signals"] if r["feature_session"] == original["feature_session"]]
    signals.sort(key=lambda r: (r.get("candidate_rank") is None, r.get("candidate_rank") or 0,
                                -r["next_day_score"], r["symbol"]))
    plan_versions = {}
    for row in signals:
        for horizon, plan in row["plans"].items():
            if plan.get("policy") and horizon not in plan_versions:
                plan_versions[horizon] = plan["policy"]
    research = raw["research"]
    validation = {
        horizon: dict(subset(v, VALIDATION_FIELDS), metrics=subset(v["metrics"], METRICS_FIELDS))
        if isinstance(v.get("metrics"), dict) else subset(v, VALIDATION_FIELDS)
        for horizon, v in raw["validation"].items()
    }
    raw_paper = raw.get("paper") or {}
    paper = dict(
        subset(raw_paper, PAPER_FIELDS),
        orders=[subset(o, PAPER_ORDER_FIELDS) for o in raw_paper.get("orders", [])[:5]],
        curve=list(raw_paper.get("curve", []))[-180:],
    )
    raw_disc = raw.get("disclosures") or {}
    disclosures = dict(
        subset(raw_disc, DISCLOSURE_FEED_FIELDS),
        events=[subset(e, DISCLOSURE_EVENT_FIELDS) for e in raw_disc.get("events", [])[:30]],
    )
    chart_targets = (
        [r["symbol"] for r in signals if r.get("candidate_rank")]
        + [o["symbol"] for o in paper.get("orders", []) if o.get("symbol")]
        + [h["symbol"] for h in raw["history"][:60] if h.get("symbol")]
        + [r["symbol"] for r in signals[:20]]
    )
    with closing(_open_readonly_snapshot(database)) as conn:
        charts = chart_series(conn, chart_targets, raw.get("price_session") or original["feature_session"])
    scan_time = (original["shortlist"] or {}).get("as_of") or original["generated_at"]
    data = dict(
        scan=dict(run_id=original["run_id"], generated_at=scan_time, error_count=raw["scan"]["error_count"]),
        price_session=raw["price_session"], target_session=original["target_session"],
        signals=signals, history=[subset(row, HISTORY_FIELDS) for row in raw["history"][:MAX_HISTORY]],
        outcomes=subset(raw["outcomes"], ("total", "hits", "target_hit_rate", "executable_trades", "trade_win_rate", "uncertain")),
        validation=validation, paper=paper, disclosures=disclosures, charts=charts,
        research=dict(
            updated_at=research.get("updated_at"),
            performance=subset(research.get("performance", {}), PERFORMANCE_FIELDS),
            data_health=research.get("data_health", {}),
            event_cohorts=research.get("event_cohorts", []),
            disclosure_study=subset(research.get("disclosure_study", {}), DISCLOSURE_STUDY_FIELDS),
            adaptive_levels=research.get("adaptive_levels", {}),
            shadow_experiments=research.get("shadow_experiments", []),
            indicator_study=research.get("indicator_study", {}),
            maturity_gates=research.get("maturity_gates"),
        ),
    )
    return dict(version=VERSION, generated_at=as_of.isoformat(), asset_identity=asset_identity,
                run_id=original["run_id"], feature_session=original["feature_session"],
                verified_through=verified, verification_updated_at=research.get("updated_at"),
                selection_policy=(original["shortlist"] or {}).get("policy", "legacy-raw-units"),
                plan_versions=plan_versions, partial_failures=list(partial_failures or ()), data=data)


def validate(snapshot, now):
    if not isinstance(snapshot, dict) or snapshot.get("version") != VERSION:
        raise ValueError("Unrecognized workspace snapshot")
    if not isinstance(snapshot.get("asset_identity"), str):
        raise ValueError("Invalid workspace asset identity")
    if not _finite_tree(snapshot):
        raise ValueError("Non-finite number in workspace snapshot")
    generated = stamp(snapshot["generated_at"])
    feature = session(snapshot["feature_session"])
    verified = session(snapshot["verified_through"])
    data = snapshot["data"]
    if (not isinstance(data, dict) or not REQUIRED_DATA_KEYS.issubset(data)
            or generated > now + timedelta(minutes=5)):
        raise ValueError("Invalid workspace snapshot")
    published = stamp(data["scan"]["generated_at"])
    if (published > generated or feature == date.min or session(data["target_session"]) <= feature
            or session(data["price_session"]) < feature or verified > session(data["price_session"])):
        raise ValueError("Inconsistent workspace dates")
    if snapshot.get("verification_updated_at") and stamp(snapshot["verification_updated_at"]) > generated:
        raise ValueError("Inconsistent verification time")
    partial = snapshot.get("partial_failures")
    if partial is not None and (not isinstance(partial, list) or not all(isinstance(p, str) for p in partial)):
        raise ValueError("Invalid partial failure metadata")
    signals, history = data["signals"], data["history"]
    if not isinstance(signals, list) or not 1 <= len(signals) <= MAX_SIGNALS or not isinstance(history, list) or len(history) > MAX_HISTORY:
        raise ValueError("Invalid workspace collection")
    if any(not isinstance(data[key], dict) for key in ("outcomes", "validation", "research")):
        raise ValueError("Invalid workspace evidence")
    maturity_gates = data["research"].get("maturity_gates")
    if maturity_gates is not None:
        if not isinstance(maturity_gates, dict):
            raise ValueError("Invalid workspace maturity gates")
        gates_list = maturity_gates.get("gates")
        if gates_list is not None and (
            not isinstance(gates_list, list) or not all(isinstance(g, dict) for g in gates_list)
        ):
            raise ValueError("Invalid workspace maturity gates")
    seen, ranks = set(), []
    for row in signals:
        score = row.get("next_day_score") if isinstance(row, dict) else None
        if (not isinstance(row, dict) or row.get("feature_session") != feature.isoformat()
                or not isinstance(row.get("symbol"), str) or not 1 <= len(row["symbol"]) <= 13
                or row["symbol"] in seen or not isinstance(row.get("company"), str)
                or not isinstance(row.get("selection_reasons"), list)
                or not all(isinstance(reason, str) for reason in row["selection_reasons"])
                or isinstance(score, bool) or not isinstance(score, (int, float)) or not math.isfinite(score)):
            raise ValueError("Invalid workspace signal")
        seen.add(row["symbol"])
        if row.get("candidate_rank") is not None:
            if type(row["candidate_rank"]) is not int:
                raise ValueError("Invalid shortlist rank")
            ranks.append(row["candidate_rank"])
    if sorted(ranks) != list(range(1, len(ranks) + 1)) or len(ranks) > 5:
        raise ValueError("Invalid shortlist order")
    for row in history:
        if (not isinstance(row, dict) or row.get("status") not in ("hit", "miss", "pending", "unverified")
                or session(row.get("session")) == date.min or not isinstance(row.get("symbol"), str)
                or type(row.get("candidate_rank")) is not int or row["candidate_rank"] not in range(1, 6)):
            raise ValueError("Invalid workspace history row")
    charts = data.get("charts")
    if charts is not None:
        if not isinstance(charts, dict) or len(charts) > MAX_CHART_SYMBOLS:
            raise ValueError("Invalid workspace charts")
        for sym, bars in charts.items():
            if not isinstance(sym, str) or not isinstance(bars, list) or len(bars) > MAX_CHART_BARS:
                raise ValueError("Invalid workspace chart series")
            for bar in bars:
                if (not isinstance(bar, list) or len(bar) < 6 or session(bar[0]) == date.min
                        or any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in bar[1:6])):
                    raise ValueError("Invalid workspace chart bar")
    return snapshot


def reject_constant(value):
    raise ValueError(f"Invalid JSON number {value}")


def encode(snapshot):
    """Serialize a validated workspace snapshot to strict finite UTF-8 JSON bytes."""
    return json.dumps(snapshot, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")


def decode(payload, now):
    if len(payload) > MAX_BYTES:
        raise ValueError("Workspace snapshot exceeds limit")
    return validate(json.loads(payload, parse_constant=reject_constant), now)


class WorkspaceCancelled(ValueError):
    """Raised when an active workspace download/projection is cancelled."""


_CANCEL_LOCAL = thread_local()


def _check_cancelled():
    fn = getattr(_CANCEL_LOCAL, "fn", None)
    if fn is not None and fn():
        raise WorkspaceCancelled("Workspace refresh cancelled")


def copy_bounded(source, destination, limit, deadline):
    while True:
        _check_cancelled()
        chunk = source.read(128 * 1024)
        if not chunk:
            break
        limit -= len(chunk)
        if limit < 0 or monotonic() > deadline:
            raise ValueError("Workspace download exceeded limits")
        destination.write(chunk)


def release_asset(url, path, limit):
    request = Request(url, headers={"User-Agent": "Praecursor-EGX workspace"})
    opener = build_opener(GitHubAssetRedirect(url))
    with open_with_retry(request, opener=opener, timeout=15) as response, path.open("wb") as output:
        copy_bounded(response, output, limit, monotonic() + 120)


def _fetch_release(tag):
    request = Request(f"https://api.github.com/repos/{REPO}/releases/tags/{tag}",
                      headers={"Accept": "application/vnd.github+json", "User-Agent": "Praecursor-EGX workspace"})
    with open_with_retry(request, timeout=10) as response:
        payload = response.read(128 * 1024 + 1)
    if len(payload) > 128 * 1024:
        raise ValueError("Workspace release metadata exceeded limits")
    return json.loads(payload)


def _select_release_asset(release, expected_url, max_bytes):
    asset = next(a for a in release["assets"] if a["browser_download_url"] == expected_url)
    if not 0 < asset["size"] <= max_bytes:
        raise ValueError("Cloud release asset exceeds download limit")
    return str(asset["id"]), stamp(asset["updated_at"]), asset.get("digest")


def _fetch_release_asset(tag, expected_url, max_bytes):
    return _select_release_asset(_fetch_release(tag), expected_url, max_bytes)


def asset_metadata():
    db_release = _fetch_release("db-latest")
    db_id, db_updated, db_digest = _select_release_asset(db_release, DATABASE_ASSET, DATABASE_BYTES)
    try:
        snap_id, snap_updated, snap_digest = _select_release_asset(db_release, SNAPSHOT_ASSET, SNAPSHOT_ASSET_BYTES)
        snapshot_meta = {"id": snap_id, "updated_at": snap_updated.isoformat(), "digest": snap_digest}
    except (KeyError, TypeError, ValueError, StopIteration):
        snapshot_meta = None
    try:
        m_id, m_updated, m_digest = _fetch_release_asset("models-latest", VALIDATION_ASSET, VALIDATION_ASSET_BYTES)
        models_part = f"models:{m_id}:{m_updated.isoformat()}"
        models_updated_at = m_updated.isoformat()
        as_of = max(db_updated, m_updated)
    except (OSError, ValueError, KeyError, StopIteration, json.JSONDecodeError):
        models_part = "models:unavailable"
        m_digest = None
        models_updated_at = None
        as_of = db_updated
    identity = f"db:{db_id}:{db_updated.isoformat()}|{models_part}"
    return identity, as_of, {
        "db": db_digest,
        "models": m_digest,
        "db_updated_at": db_updated.isoformat(),
        "models_updated_at": models_updated_at,
        "snapshot": snapshot_meta,
    }


_HEX_CHARS = frozenset("0123456789abcdefABCDEF")


def _is_sha256_digest(digest):
    return (
        isinstance(digest, str)
        and digest.startswith("sha256:")
        and len(digest) == 71
        and all(ch in _HEX_CHARS for ch in digest[7:])
    )


def _verify_digest(path, digest, *, required=False):
    if not digest:
        if required:
            raise ValueError("Cloud release digest missing from metadata")
        return
    if required and not _is_sha256_digest(digest):
        raise ValueError("Cloud release digest format invalid")
    with path.open("rb") as binary:
        observed = "sha256:" + file_digest(binary, "sha256").hexdigest()
    if observed != digest.lower():
        raise ValueError("Cloud release digest does not match metadata")


def _safe_zip_member(archive, member):
    if member not in archive.namelist():
        return None
    info = archive.getinfo(member)
    posix = PurePosixPath(info.filename)
    if info.is_dir() or posix.is_absolute() or ".." in posix.parts or "\\" in info.filename:
        raise ValueError("Unsafe archive member path")
    if info.file_size > REPORT_MEMBER_BYTES:
        raise ValueError("Validation report exceeds size limit")
    with archive.open(info) as report:
        raw = report.read(REPORT_MEMBER_BYTES + 1)
    if len(raw) > REPORT_MEMBER_BYTES:
        raise ValueError("Validation report exceeded read limit")
    return raw


def cloud_snapshot_projection(as_of, identity, digest, previous=None, *, now=None):
    if not isinstance(digest, dict):
        return None
    snap_meta = digest.get("snapshot")
    if not isinstance(snap_meta, dict):
        return None
    snap_digest = snap_meta.get("digest")
    if not _is_sha256_digest(snap_digest):
        raise ValueError("Pre-projected workspace snapshot SHA-256 digest missing or invalid")
    snap_updated = stamp(snap_meta["updated_at"])
    required_freshness = as_of
    if digest.get("db_updated_at"):
        required_freshness = max(required_freshness, stamp(digest["db_updated_at"]))
    if digest.get("models_updated_at"):
        required_freshness = max(required_freshness, stamp(digest["models_updated_at"]))
    if snap_updated < required_freshness:
        raise ValueError("Pre-projected workspace snapshot is stale relative to release assets")

    with TemporaryDirectory(prefix="praecursor-snap-", ignore_cleanup_errors=True) as directory:
        compressed = Path(directory) / "workspace-snapshot.json.gz"
        release_asset(SNAPSHOT_ASSET, compressed, SNAPSHOT_ASSET_BYTES)
        _verify_digest(compressed, snap_digest, required=True)
        buf = io.BytesIO()
        with gzip.open(compressed, "rb") as packed:
            copy_bounded(packed, buf, MAX_BYTES, monotonic() + 30)
        check_now = now if now is not None else datetime.now(timezone.utc)
        state = decode(buf.getvalue(), check_now)

    if "source_digests" in state and state["source_digests"] is not None:
        source_digests = state["source_digests"]
        if not isinstance(source_digests, dict):
            raise ValueError("Invalid snapshot source_digests metadata")
        if (
            digest.get("db")
            and source_digests.get("db")
            and str(source_digests["db"]).lower() != str(digest["db"]).lower()
        ):
            raise ValueError("Pre-projected workspace snapshot DB digest mismatch")
        if (
            digest.get("models")
            and source_digests.get("models")
            and str(source_digests["models"]).lower() != str(digest["models"]).lower()
        ):
            raise ValueError("Pre-projected workspace snapshot models digest mismatch")

    state["asset_identity"] = identity
    state = validate(state, check_now)
    if previous is not None and not advances(state, previous):
        raise ValueError("Pre-projected workspace snapshot did not advance cached sessions")
    return state


def _cloud_database_projection(as_of, identity, digest, previous=None):
    db_digest = digest.get("db") if isinstance(digest, dict) else digest
    models_digest = digest.get("models") if isinstance(digest, dict) else None
    partial_failures = []
    with TemporaryDirectory(prefix="praecursor-view-", ignore_cleanup_errors=True) as directory:
        path = Path(directory)
        compressed, database = path / "source.gz", path / "snapshot.db"
        release_asset(DATABASE_ASSET, compressed, DATABASE_BYTES)
        _verify_digest(compressed, db_digest)
        with gzip.open(compressed, "rb") as packed, database.open("wb") as restored:
            copy_bounded(packed, restored, UNCOMPRESSED_BYTES, monotonic() + 30)
        with closing(_open_readonly_snapshot(database)) as conn:
            if conn.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                raise ValueError("Cloud database did not pass integrity check")
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if not REQUIRED_TABLES.issubset(tables):
                raise ValueError("Cloud database missing required schema tables")
        try:
            bundle = path / "models.zip"
            release_asset(VALIDATION_ASSET, bundle, VALIDATION_ASSET_BYTES)
            _verify_digest(bundle, models_digest)
            with ZipFile(bundle) as archive:
                for info in archive.infolist():
                    posix = PurePosixPath(info.filename)
                    if posix.is_absolute() or ".." in posix.parts or "\\" in info.filename:
                        raise ValueError("Unsafe archive member path")
                for horizon in ("next_day", "swing"):
                    raw = _safe_zip_member(archive, f"{horizon}/report.json")
                    if raw is None:
                        continue
                    candidate = json.loads(raw, parse_constant=reject_constant)
                    if not isinstance(candidate, dict):
                        raise ValueError("Validation report must be a JSON object")
                    (path / f"{horizon}_validation.json").write_bytes(raw)
        except (OSError, ValueError, BadZipFile, json.JSONDecodeError) as exc:
            if isinstance(exc, WorkspaceCancelled):
                raise
            partial_failures.append("Model validation metadata unavailable")
        _check_cancelled()
        return projection(database, path, as_of, identity, partial_failures=partial_failures)


def cloud_projection(as_of, identity, digest, previous=None):
    if isinstance(digest, dict) and digest.get("snapshot") is not None:
        try:
            snap = cloud_snapshot_projection(as_of, identity, digest, previous=previous)
            if snap is not None:
                _LOG.info("Loaded pre-projected workspace snapshot")
                return snap
        except WorkspaceCancelled:
            raise
        except (OSError, EOFError, KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
            _LOG.warning("Pre-projected workspace snapshot rejected (%s); falling back to praecursor.db.gz", exc)
    return _cloud_database_projection(as_of, identity, digest, previous=previous)


def atomic_write(path, token):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as out:
        temporary = Path(out.name)
        try:
            out.write(token)
            out.close()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def advances(state, previous):
    if previous is None:
        return True
    if any(session(state[key]) < session(previous[key]) for key in ("feature_session", "verified_through")):
        return False
    if stamp(state["data"]["scan"]["generated_at"]) < stamp(previous["data"]["scan"]["generated_at"]):
        return False
    if session(state["data"]["price_session"]) < session(previous["data"]["price_session"]):
        return False
    prev_ver = previous.get("verification_updated_at")
    curr_ver = state.get("verification_updated_at")
    if prev_ver and curr_ver and stamp(curr_ver) < stamp(prev_ver):
        return False
    return stamp(state["generated_at"]) >= stamp(previous["generated_at"])


class WorkspaceFeed:
    def __init__(self, cache_path):
        self.cache_path = Path(cache_path)
        self.lock = Lock()
        self.state = None
        self.cached = False
        self.next_check = 0
        self.last_error = None
        self.last_error_stage = None

    @staticmethod
    def _classify_error(exc, stage):
        if isinstance(exc, WorkspaceCancelled):
            return "cancelled", "Refresh cancelled"
        if isinstance(exc, (HTTPError, URLError, TimeoutError, OSError)) and stage in ("network_or_asset", "projection"):
            return "network_or_asset", f"{type(exc).__name__}: {str(exc)[:180]}"
        if stage == "projection" and (
            isinstance(exc, (BadZipFile, sqlite3.Error, EOFError))
            or any(tok in str(exc).lower() for tok in ("digest", "download", "archive", "redirect", "integrity", "schema"))
        ):
            return "archive_or_digest", f"{type(exc).__name__}: {str(exc)[:180]}"
        return stage, f"{type(exc).__name__}: {str(exc)[:180]}"

    def _refresh(self, now):
        self.cached = True
        if self.state is None and self.cache_path.is_file():
            try:
                with self.cache_path.open("rb") as saved:
                    self.state = decode(saved.read(MAX_BYTES + 1), now)
            except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError):
                pass
        stage = "network_or_asset"
        try:
            _check_cancelled()
            identity, as_of, digest = asset_metadata()
            if self.state is None or identity != self.state["asset_identity"]:
                stage = "projection"
                projected = cloud_projection(as_of, identity, digest, self.state)
                stage = "validation"
                state = validate(projected, now)
                if not advances(state, self.state):
                    self.last_error_stage = "validation"
                    self.last_error = "Cloud snapshot did not advance cached sessions"
                    return False
                stage = "cache_write"
                payload = encode(state)
                if len(payload) > MAX_BYTES:
                    raise ValueError("Projected workspace exceeds cache limit")
                atomic_write(self.cache_path, payload)
                self.state = state
            self.cached = False
            self.last_error = None
            self.last_error_stage = None
            return True
        except (OSError, EOFError, sqlite3.Error, KeyError, TypeError, ValueError, StopIteration, json.JSONDecodeError) as exc:
            err_stage, err_msg = self._classify_error(exc, stage)
            self.last_error_stage = err_stage
            self.last_error = err_msg
            return False

    def read(self, local_database=None, *, allow_default_local_db=True, cancel_check=None):
        now = datetime.now(timezone.utc)
        prev_cancel = getattr(_CANCEL_LOCAL, "fn", None)
        _CANCEL_LOCAL.fn = cancel_check
        try:
            with self.lock:
                if monotonic() >= self.next_check:
                    ok = self._refresh(now)
                    self.next_check = monotonic() + (CHECK_INTERVAL if ok else RETRY_INTERVAL)
                state = self.state
                cached = self.cached
                sync_error = self.last_error
                sync_error_stage = self.last_error_stage
        finally:
            _CANCEL_LOCAL.fn = prev_cancel
        if state is None:
            if local_database is None and not allow_default_local_db:
                return dict(
                    signals=[],
                    scan=None,
                    price_session=None,
                    expected_session=completed_session(now).isoformat(),
                    outcomes={},
                    validation={},
                    model_status="Technical scoring",
                    stale=True,
                    history=[],
                    paper={},
                    disclosures={},
                    research={},
                    charts={},
                    source_mode="Unavailable",
                    partial_failures=[],
                    sync_error=sync_error,
                    sync_error_stage=sync_error_stage,
                )
            data = overview(local_database) if local_database else overview()
            if not data["signals"]:
                data["validation"] = {}
                data["charts"] = {}
                return dict(
                    data,
                    source_mode="Unavailable",
                    partial_failures=[],
                    sync_error=sync_error,
                    sync_error_stage=sync_error_stage,
                )
            if "charts" not in data:
                from praecursor.storage.database import DATABASE

                db_path = Path(local_database) if local_database else DATABASE
                charts = {}
                if db_path.exists():
                    chart_targets = (
                        [r["symbol"] for r in data["signals"] if r.get("candidate_rank")]
                        + [h["symbol"] for h in data.get("history", [])[:60] if h.get("symbol")]
                        + [r["symbol"] for r in data["signals"][:20]]
                    )
                    cutoff = data.get("price_session") or data["signals"][0].get("feature_session")
                    if cutoff:
                        try:
                            with closing(_open_readonly_snapshot(db_path)) as conn:
                                charts = chart_series(conn, chart_targets, cutoff)
                        except (OSError, sqlite3.Error, ValueError):
                            charts = {}
                data["charts"] = charts
            return dict(
                data,
                source_mode="Local data",
                partial_failures=[],
                sync_error=sync_error,
                sync_error_stage=sync_error_stage,
            )
        data = state["data"]
        expected = completed_session(now).isoformat()
        stale = state["feature_session"] != expected or (data.get("price_session") or "") < expected
        return dict(data, expected_session=expected,
                    source_mode="Cached cloud snapshot" if cached else "Cloud snapshot",
                    snapshot_at=state["generated_at"], run_id=state.get("run_id"),
                    feature_session=state["feature_session"],
                    verified_through=state["verified_through"],
                    verification_updated_at=state["verification_updated_at"],
                    selection_policy=state["selection_policy"],
                    plan_versions=state.get("plan_versions", {}),
                    partial_failures=state.get("partial_failures", []),
                    sync_error=sync_error,
                    sync_error_stage=sync_error_stage,
                    stale=stale)
