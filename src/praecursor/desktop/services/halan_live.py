"""Live Halan Borsa MCP Streamable HTTP transport, DPAPI OAuth PKCE vault, WAF guard, and normalizers.

Pure Python standard library + existing desktop helpers only (no third-party dependencies,
no Node/npx, no QtWebEngine).
"""

from __future__ import annotations

import base64
from datetime import datetime, timedelta, timezone
import hashlib
import html
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import logging
import math
import os
from pathlib import Path
import re
import secrets
import threading
import time
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode, urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener
import webbrowser

try:
    from zoneinfo import ZoneInfo
except Exception:  # pragma: no cover - Python < 3.9 fallback
    ZoneInfo = None  # type: ignore[assignment]

from praecursor.desktop.services.scan_launcher import dpapi_protect, dpapi_unprotect
from praecursor.desktop.services.settings import cache_dir, redact_secrets, settings_dir

_LOG = logging.getLogger("praecursor.desktop.halan_live")

# ---------------------------------------------------------------------------
# Authoritative Endpoints, Security Constants, and Bounded Caps
# ---------------------------------------------------------------------------

HALAN_HOST = "api-redirect.halan.io"
HALAN_MCP_URL = "https://api-redirect.halan.io/ai/brokerage-mcp"
HALAN_OAUTH_METADATA_URL = (
    "https://api-redirect.halan.io/.well-known/oauth-authorization-server/ai/brokerage-mcp"
)
HALAN_OAUTH_REGISTER_URL = "https://api-redirect.halan.io/ai/brokerage-mcp/oauth/register"

HALAN_DPAPI_ENTROPY = b"Praecursor-EGX-Desktop-Halan-OAuth-v1"
HALAN_OAUTH_TOKEN_FILENAME = "halan_oauth.bin"
HALAN_SYMBOL_CACHE_FILENAME = "halan_symbol_cache.json"
HALAN_T0_CACHE_FILENAME = "halan_t0_cache.json"
HALAN_DAILY_CACHE_FILENAME = "halan_daily_cache.json"

MIN_QUOTE_POLL_SECONDS = 30.0
MAX_QUOTES_PER_BATCH = 20
DEFAULT_TIMEOUT_SECONDS = 15.0
DEFAULT_MAX_RESPONSE_BYTES = 512_000
ACTIVE_ORDERS_MAX_RESPONSE_BYTES = 2_000_000
WAF_BACKOFF_SCHEDULE: tuple[float, ...] = (60.0, 180.0, 300.0)
WAF_HTTP_CODES = frozenset({403, 429, 503})

DAILY_HISTORY_TTL_SECONDS = 15 * 60.0
INDEX_SNAPSHOT_TTL_SECONDS = 5 * 60.0
T0_CACHE_TTL_SECONDS = 24 * 3600.0

MCP_PROTOCOL_VERSION = "2025-03-26"
USER_AGENT = "Praecursor-EGX-Desktop/0.8.0"

_OAUTH_TOKEN_FIELDS = (
    "client_id",
    "access_token",
    "refresh_token",
    "expires_at",
    "token_endpoint",
    "authorization_endpoint",
    "registration_endpoint",
    "scope",
)

# Verified EGX liquid seed entries; additional symbols are resolved dynamically and cached to disk.
LIQUID_SEED_SYMBOLS: dict[str, dict[str, Any]] = {
    "COMI": {
        "symbol": "COMI",
        "reuters": "COMI.CA",
        "isin": "EGS60121C018",
        "engName": "Commercial International Bank - Egypt (CIB)",
        "arbName": "البنك التجاري الدولي - مصر",
        "company": "Commercial International Bank - Egypt (CIB)",
        "sectorEngDesc": "Banks",
        "marketCode": "NOPL",
        "is_otc": False,
    },
}

_EXTRA_SECRET_PATTERNS = (
    re.compile(
        r'("(?:access_token|refresh_token|id_token|client_secret|code_verifier|code)"\s*:\s*")[^"]+(")',
        re.IGNORECASE,
    ),
    re.compile(
        r"(\b(?:access_token|refresh_token|id_token|client_secret|code_verifier)=)[^\s&,'\"]+",
        re.IGNORECASE,
    ),
    re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"),
)

_ISIN_RE = re.compile(r"^[A-Z]{2}[A-Z0-9]{10}$")
_BARE_TICKER_RE = re.compile(r"^[A-Za-z0-9]{1,6}$")
_BR_TAG_RE = re.compile(r"<\s*(?:br\s*/?|/\s*p|/\s*div|/\s*li)\s*>", re.IGNORECASE)
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_ARABIC_RE = re.compile(r"[\u0600-\u06FF]")
_TIME_ONLY_RE = re.compile(r"^(\d{1,2}):(\d{2})(?::(\d{2})(?:\.\d+)?)?$")

__all__ = [
    "ACTIVE_ORDERS_MAX_RESPONSE_BYTES",
    "DEFAULT_MAX_RESPONSE_BYTES",
    "DEFAULT_TIMEOUT_SECONDS",
    "HALAN_DPAPI_ENTROPY",
    "HALAN_HOST",
    "HALAN_MCP_URL",
    "HALAN_OAUTH_METADATA_URL",
    "HALAN_OAUTH_REGISTER_URL",
    "HALAN_OAUTH_TOKEN_FILENAME",
    "LIQUID_SEED_SYMBOLS",
    "MAX_QUOTES_PER_BATCH",
    "MIN_QUOTE_POLL_SECONDS",
    "WAF_BACKOFF_SCHEDULE",
    "HalanAuthCancelledError",
    "HalanAuthError",
    "HalanLiveClient",
    "HalanLiveError",
    "HalanRateLimitError",
    "HalanTokenVault",
    "HalanToolError",
    "HalanWafBackoffError",
    "WafRateGuard",
    "clean_halan_html",
    "is_symbol_otc",
    "normalize_bulletin_item",
    "normalize_daily_history",
    "normalize_intraday_tape",
    "normalize_market_activity",
    "normalize_order_book",
    "normalize_quote",
    "parse_mcp_payload",
    "validate_halan_url",
]


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------


class HalanLiveError(RuntimeError):
    """Base error for Halan live transport and data engine failures."""

    def __init__(self, message: str) -> None:
        super().__init__(_redact_halan_secrets(message))


class HalanAuthError(HalanLiveError):
    """Raised when Halan OAuth authentication is missing, expired, or rejected."""


class HalanAuthCancelledError(HalanAuthError):
    """Raised when an interactive OAuth login is cancelled."""


class HalanWafBackoffError(HalanLiveError):
    """Raised when the WAF circuit breaker is active or triggered."""

    def __init__(
        self,
        message: str,
        *,
        retry_after: float = 0.0,
        status_code: int | None = None,
    ) -> None:
        super().__init__(message)
        self.retry_after = max(0.0, float(retry_after))
        self.status_code = status_code


class HalanRateLimitError(HalanLiveError):
    """Raised when quote polling cadence exceeds MIN_QUOTE_POLL_SECONDS."""

    def __init__(self, message: str, *, retry_after: float = 0.0) -> None:
        super().__init__(message)
        self.retry_after = max(0.0, float(retry_after))


class HalanToolError(HalanLiveError):
    """Raised when an MCP JSON-RPC tool invocation returns an error."""


# ---------------------------------------------------------------------------
# Helpers: Redaction, Atomic Writes, URL Allowlist, Timezones, HTML
# ---------------------------------------------------------------------------


def _redact_halan_secrets(text: str) -> str:
    """Strip OAuth tokens, JWTs, PKCE verifiers, and bearer credentials from any text."""
    cleaned = redact_secrets(str(text or ""))
    cleaned = _EXTRA_SECRET_PATTERNS[0].sub(r"\1[REDACTED]\2", cleaned)
    cleaned = _EXTRA_SECRET_PATTERNS[1].sub(r"\1[REDACTED]", cleaned)
    cleaned = _EXTRA_SECRET_PATTERNS[2].sub("[REDACTED_JWT]", cleaned)
    return cleaned


class _HalanRedactingFilter(logging.Filter):
    """Ensure Halan OAuth JWTs and JSON token fields are redacted before reaching desktop.log."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            rendered = record.getMessage()
        except Exception:
            rendered = str(record.msg)
        record.msg = _redact_halan_secrets(rendered)
        record.args = ()
        return True


_LOG.addFilter(_HalanRedactingFilter())


def _atomic_write_bytes(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.tmp.{os.getpid()}.{threading.get_ident()}")
    tmp.write_bytes(payload)
    os.replace(tmp, path)


def _atomic_write_json(path: Path, payload: Any) -> None:
    data = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True).encode("utf-8")
    _atomic_write_bytes(path, data)


def _cairo_tz():
    if ZoneInfo is not None:
        try:
            return ZoneInfo("Africa/Cairo")
        except Exception:
            pass
    return timezone(timedelta(hours=2))


def _opt_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, str):
        stripped = value.strip().replace(",", "")
        if not stripped:
            return None
        value = stripped
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(num):
        return None
    return num


def _opt_int(value: Any) -> int | None:
    num = _opt_float(value)
    if num is None:
        return None
    return int(round(num))


def validate_halan_url(url: str | None) -> str:
    """Strictly allow only HTTPS URLs targeting exact host api-redirect.halan.io."""
    if not isinstance(url, str):
        raise ValueError("Invalid Halan URL.")
    raw = url.strip()
    if not raw or "\\" in raw or any(ch.isspace() or ord(ch) < 32 for ch in raw):
        raise ValueError("Malformed Halan URL.")
    parsed = urlparse(raw)
    if parsed.scheme.lower() != "https":
        raise ValueError(f"Blocked non-HTTPS Halan URL: {raw}")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("Blocked Halan URL containing embedded credentials.")
    if parsed.netloc.lower() != HALAN_HOST:
        raise ValueError(f"Blocked non-{HALAN_HOST} URL: {raw}")
    if ".." in parsed.path.split("/"):
        raise ValueError("Blocked path traversal in Halan URL.")
    return raw


class _HalanRedirectHandler(HTTPRedirectHandler):
    """Reject any HTTP redirect pointing outside HTTPS api-redirect.halan.io."""

    def redirect_request(
        self,
        req: Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> Request | None:
        try:
            safe_url = validate_halan_url(newurl)
        except ValueError as exc:
            raise URLError(f"Blocked untrusted redirect: {exc}") from exc
        return super().redirect_request(req, fp, code, msg, headers, safe_url)


def _open_request(req: Request, timeout: float):
    opener = build_opener(_HalanRedirectHandler())
    return opener.open(req, timeout=timeout)


def _looks_like_html(raw_bytes: bytes, content_type: str = "") -> bool:
    ct = (content_type or "").lower()
    if "text/html" in ct or "application/xhtml" in ct:
        return True
    head = raw_bytes[:512].lstrip().lower()
    return (
        head.startswith(b"<!doctype html")
        or head.startswith(b"<html")
        or b"<html" in head[:128]
        or b"<title>" in head[:256]
    )


def clean_halan_html(text: str | None) -> str:
    """Convert Halan bulletin/news HTML snippets (<BR>, entities) into clean readable lines."""
    if not text:
        return ""
    s = str(text)
    s = _BR_TAG_RE.sub("\n", s)
    s = _HTML_TAG_RE.sub("", s)
    s = html.unescape(s).replace("\xa0", " ").replace("\r\n", "\n").replace("\r", "\n")
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in s.split("\n")]
    out: list[str] = []
    for line in lines:
        if line:
            out.append(line)
        elif out and out[-1] != "":
            out.append("")
    while out and out[-1] == "":
        out.pop()
    return "\n".join(out)


def _extract_list(payload: Any, keys: tuple[str, ...]) -> list[Any]:
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        for key in keys:
            val = payload.get(key)
            if isinstance(val, list):
                return val
    return []


# ---------------------------------------------------------------------------
# DPAPI Token Vault (halan_oauth.bin)
# ---------------------------------------------------------------------------


class HalanTokenVault:
    """Encrypted Windows DPAPI OAuth token vault stored at settings_dir()/halan_oauth.bin."""

    def __init__(
        self,
        path: Path | None = None,
        *,
        entropy: bytes = HALAN_DPAPI_ENTROPY,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self._path = path
        self._entropy = bytes(entropy)
        self._clock = clock or time.time
        self._lock = threading.Lock()

    @property
    def path(self) -> Path:
        return self._path or (settings_dir() / HALAN_OAUTH_TOKEN_FILENAME)

    def has_tokens(self) -> bool:
        target = self.path
        return target.is_file() and target.stat().st_size > 0

    def save_tokens(self, tokens: dict[str, Any]) -> None:
        """Validate, encrypt with dedicated DPAPI entropy, and atomically store OAuth tokens."""
        if not isinstance(tokens, dict):
            raise ValueError("OAuth tokens payload must be a dict.")
        access_token = str(tokens.get("access_token") or "").strip()
        refresh_token = str(tokens.get("refresh_token") or "").strip()
        if not access_token and not refresh_token:
            raise ValueError("OAuth payload must contain an access_token or refresh_token.")

        record: dict[str, Any] = {}
        for key in _OAUTH_TOKEN_FIELDS:
            val = tokens.get(key)
            if key in ("token_endpoint", "authorization_endpoint", "registration_endpoint") and val:
                record[key] = validate_halan_url(str(val))
            elif key == "expires_at":
                record[key] = _opt_float(val)
            else:
                record[key] = str(val).strip() if val is not None else ""
        record["saved_at"] = round(float(self._clock()), 3)

        plaintext = json.dumps(record, separators=(",", ":"), sort_keys=True).encode("utf-8")
        protected = dpapi_protect(plaintext, entropy=self._entropy)
        with self._lock:
            _atomic_write_bytes(self.path, protected)

    def load_tokens(self) -> dict[str, Any] | None:
        """Decrypt and return the stored OAuth token dictionary, or None if absent."""
        with self._lock:
            target = self.path
            if not target.is_file():
                return None
            raw = target.read_bytes()
        if not raw:
            return None
        decrypted = dpapi_unprotect(raw, entropy=self._entropy).decode("utf-8")
        data = json.loads(decrypted)
        if not isinstance(data, dict):
            raise ValueError("Corrupt Halan OAuth vault payload.")
        return data

    def clear_tokens(self) -> None:
        """Remove encrypted OAuth token vault file if present."""
        with self._lock:
            target = self.path
            if target.exists():
                target.unlink(missing_ok=True)

    def token_status(self, *, now: float | None = None) -> dict[str, Any]:
        """Return safe non-secret token metadata suitable for UI badges and diagnostics."""
        if not self.has_tokens():
            return {
                "has_tokens": False,
                "connected": False,
                "status": "MISSING",
                "expires_at": None,
                "expires_in_seconds": None,
                "has_refresh_token": False,
                "client_id_present": False,
                "scope": "",
                "error": None,
            }
        try:
            data = self.load_tokens()
        except Exception as exc:
            return {
                "has_tokens": True,
                "connected": False,
                "status": "UNREADABLE",
                "expires_at": None,
                "expires_in_seconds": None,
                "has_refresh_token": False,
                "client_id_present": False,
                "scope": "",
                "error": _redact_halan_secrets(f"Stored Halan OAuth vault unreadable: {exc}"),
            }
        if not data:
            return {
                "has_tokens": False,
                "connected": False,
                "status": "MISSING",
                "expires_at": None,
                "expires_in_seconds": None,
                "has_refresh_token": False,
                "client_id_present": False,
                "scope": "",
                "error": None,
            }

        ref_now = float(self._clock()) if now is None else float(now)
        access_present = bool(str(data.get("access_token") or "").strip())
        refresh_present = bool(str(data.get("refresh_token") or "").strip())
        client_present = bool(str(data.get("client_id") or "").strip())
        expires_at = _opt_float(data.get("expires_at"))
        expires_in: int | None = int(expires_at - ref_now) if expires_at is not None else None

        if access_present and (expires_at is None or expires_at - 60.0 > ref_now):
            status = "VALID"
            connected = True
        elif refresh_present:
            status = "EXPIRED_REFRESHABLE"
            connected = True
        else:
            status = "EXPIRED"
            connected = False

        return {
            "has_tokens": True,
            "connected": connected,
            "status": status,
            "expires_at": expires_at,
            "expires_in_seconds": expires_in,
            "has_refresh_token": refresh_present,
            "client_id_present": client_present,
            "scope": str(data.get("scope") or ""),
            "error": None,
        }


# ---------------------------------------------------------------------------
# WAF-Safe Rate Limiter & Circuit Breaker
# ---------------------------------------------------------------------------


class WafRateGuard:
    """Rate limiter and exponential backoff circuit breaker protecting Halan MCP endpoints."""

    def __init__(
        self,
        *,
        min_quote_poll_seconds: float = MIN_QUOTE_POLL_SECONDS,
        max_quotes_per_batch: int = MAX_QUOTES_PER_BATCH,
        backoff_schedule: tuple[float, ...] = WAF_BACKOFF_SCHEDULE,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.min_quote_poll_seconds = max(1.0, float(min_quote_poll_seconds))
        self.max_quotes_per_batch = max(1, min(MAX_QUOTES_PER_BATCH, int(max_quotes_per_batch)))
        self.backoff_schedule = tuple(float(x) for x in backoff_schedule) or WAF_BACKOFF_SCHEDULE
        self._clock = clock or time.time
        self._lock = threading.Lock()

        self._status: str = "OK"
        self._backoff_until: float | None = None
        self._last_error: str | None = None
        self._consecutive_waf_blocks: int = 0
        self._last_quote_poll_ts: float | None = None
        self._request_timestamps: list[float] = []

    @property
    def status(self) -> str:
        with self._lock:
            self._maybe_expire_backoff_locked(self._clock())
            return self._status

    @property
    def backoff_until(self) -> float | None:
        with self._lock:
            self._maybe_expire_backoff_locked(self._clock())
            return self._backoff_until

    @property
    def last_error(self) -> str | None:
        with self._lock:
            return self._last_error

    @property
    def request_timestamps(self) -> list[float]:
        with self._lock:
            return list(self._request_timestamps)

    def _maybe_expire_backoff_locked(self, now: float) -> None:
        if self._status == "BACKOFF" and self._backoff_until is not None and now >= self._backoff_until:
            self._status = "OK"
            self._backoff_until = None

    def check_allowed(self, endpoint_kind: str = "general") -> None:
        """Raise HalanWafBackoffError or HalanRateLimitError if request must wait."""
        with self._lock:
            now = float(self._clock())
            self._maybe_expire_backoff_locked(now)
            if self._status == "BACKOFF" and self._backoff_until is not None:
                rem = max(0.0, self._backoff_until - now)
                raise HalanWafBackoffError(
                    f"Halan WAF backoff active ({rem:.0f}s remaining): {self._last_error or 'throttled'}",
                    retry_after=rem,
                )
            if endpoint_kind == "quotes" and self._last_quote_poll_ts is not None:
                elapsed = now - self._last_quote_poll_ts
                if elapsed < self.min_quote_poll_seconds:
                    rem = self.min_quote_poll_seconds - elapsed
                    raise HalanRateLimitError(
                        f"Quote poll cadence limited ({rem:.1f}s until next poll).",
                        retry_after=rem,
                    )

    def quote_poll_wait_seconds(self) -> float:
        with self._lock:
            if self._last_quote_poll_ts is None:
                return 0.0
            elapsed = float(self._clock()) - self._last_quote_poll_ts
            return max(0.0, self.min_quote_poll_seconds - elapsed)

    def record_request(self, endpoint_kind: str = "general") -> None:
        with self._lock:
            now = float(self._clock())
            cutoff = now - 300.0
            self._request_timestamps = [ts for ts in self._request_timestamps if ts >= cutoff]
            self._request_timestamps.append(now)
            if endpoint_kind == "quotes":
                self._last_quote_poll_ts = now

    def record_success(self) -> None:
        with self._lock:
            self._status = "OK"
            self._backoff_until = None
            self._last_error = None
            self._consecutive_waf_blocks = 0

    def record_waf_block(self, reason: str, *, status_code: int | None = None) -> float:
        """Trigger escalating exponential backoff (60s -> 180s -> 300s)."""
        with self._lock:
            now = float(self._clock())
            self._consecutive_waf_blocks += 1
            idx = min(self._consecutive_waf_blocks - 1, len(self.backoff_schedule) - 1)
            delay = self.backoff_schedule[idx]
            self._status = "BACKOFF"
            self._backoff_until = now + delay
            self._last_error = _redact_halan_secrets(reason)
            return delay

    def mark_auth_required(self, reason: str = "Halan OAuth login required.") -> None:
        with self._lock:
            self._status = "AUTH_REQUIRED"
            self._backoff_until = None
            self._last_error = _redact_halan_secrets(reason)

    def mark_offline(self, reason: str = "Halan endpoint unreachable.") -> None:
        with self._lock:
            self._status = "OFFLINE"
            self._last_error = _redact_halan_secrets(reason)

    def reset(self) -> None:
        with self._lock:
            self._status = "OK"
            self._backoff_until = None
            self._last_error = None
            self._consecutive_waf_blocks = 0
            self._last_quote_poll_ts = None

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            now = float(self._clock())
            self._maybe_expire_backoff_locked(now)
            rem = (
                max(0.0, self._backoff_until - now)
                if (self._status == "BACKOFF" and self._backoff_until is not None)
                else 0.0
            )
            recent_60 = sum(1 for ts in self._request_timestamps if ts >= now - 60.0)
            return {
                "status": self._status,
                "backoff_until": self._backoff_until,
                "backoff_remaining_seconds": round(rem, 1),
                "last_error": self._last_error,
                "consecutive_waf_blocks": self._consecutive_waf_blocks,
                "requests_last_60s": recent_60,
                "min_quote_poll_seconds": self.min_quote_poll_seconds,
                "max_quotes_per_batch": self.max_quotes_per_batch,
            }


# ---------------------------------------------------------------------------
# MCP Streamable HTTP Response Parser
# ---------------------------------------------------------------------------


def parse_mcp_payload(
    raw_bytes: bytes,
    content_type: str = "",
    *,
    expected_id: int | None = None,
) -> dict[str, Any]:
    """Parse either direct application/json or text/event-stream (SSE) JSON-RPC payloads."""
    if not raw_bytes or not raw_bytes.strip():
        return {}

    text = raw_bytes.decode("utf-8", errors="replace").lstrip("\ufeff")
    ct = (content_type or "").lower()
    stripped = text.lstrip()

    is_sse = (
        "text/event-stream" in ct
        or stripped.startswith("event:")
        or stripped.startswith("data:")
        or stripped.startswith(":")
    )

    if is_sse:
        events: list[dict[str, Any]] = []
        data_lines: list[str] = []

        def _flush_event() -> None:
            if not data_lines:
                return
            joined = "\n".join(data_lines).strip()
            data_lines.clear()
            if not joined or joined == "[DONE]":
                return
            try:
                parsed = json.loads(joined)
            except json.JSONDecodeError:
                return
            if isinstance(parsed, dict):
                events.append(parsed)

        for raw_line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
            if raw_line == "":
                _flush_event()
                continue
            if raw_line.startswith(":"):
                continue
            if raw_line.startswith("data:"):
                payload_part = raw_line[5:]
                if payload_part.startswith(" "):
                    payload_part = payload_part[1:]
                data_lines.append(payload_part)
        _flush_event()

        if not events:
            raise HalanLiveError("No valid JSON-RPC frame in Halan SSE stream.")
        if expected_id is not None:
            for ev in reversed(events):
                if ev.get("id") == expected_id:
                    return ev
        for ev in reversed(events):
            if "result" in ev or "error" in ev:
                return ev
        return events[-1]

    try:
        parsed = json.loads(stripped)
    except json.JSONDecodeError as exc:
        raise HalanLiveError(f"Invalid JSON from Halan MCP endpoint: {exc}") from exc
    if not isinstance(parsed, dict):
        raise HalanLiveError("Unexpected non-object JSON-RPC payload from Halan MCP.")
    return parsed


def _extract_mcp_tool_result(rpc_payload: dict[str, Any]) -> Any:
    if "error" in rpc_payload and rpc_payload["error"]:
        err = rpc_payload["error"]
        if isinstance(err, dict):
            code = err.get("code")
            msg = err.get("message") or str(err)
            raise HalanToolError(f"Halan MCP JSON-RPC error ({code}): {msg}")
        raise HalanToolError(f"Halan MCP JSON-RPC error: {err}")

    result = rpc_payload.get("result")
    if not isinstance(result, dict):
        return result

    if result.get("isError") is True:
        err_text = ""
        for item in result.get("content") or []:
            if isinstance(item, dict) and item.get("text"):
                err_text = str(item["text"])
                break
        raise HalanToolError(f"Halan tool returned error: {err_text or 'unknown error'}")

    if "structuredContent" in result and result["structuredContent"] is not None:
        return result["structuredContent"]

    content = result.get("content")
    if isinstance(content, list) and content:
        text_chunks: list[str] = []
        for item in content:
            if isinstance(item, dict) and isinstance(item.get("text"), str):
                text_chunks.append(item["text"])
        if text_chunks:
            first = text_chunks[0].strip()
            if not first:
                return {}
            try:
                return json.loads(first)
            except json.JSONDecodeError:
                combined = "\n".join(text_chunks).strip()
                try:
                    return json.loads(combined)
                except json.JSONDecodeError:
                    return combined
    return {}


# ---------------------------------------------------------------------------
# Pure Normalization Helpers (Verified Live Halan Schemas)
# ---------------------------------------------------------------------------


def normalize_market_activity(raw: Any) -> dict[str, Any]:
    """Normalize get_market_activity() items into breadth & market turnover metrics."""
    items = _extract_list(raw, ("items", "data", "activity"))
    buckets: dict[str, dict[str, Any]] = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        desc = str(item.get("description") or "").strip().upper()
        if desc:
            buckets[desc] = item

    def _sym_count(key: str) -> int:
        row = buckets.get(key) or {}
        return max(0, _opt_int(row.get("symbolsTraded")) or 0)

    advanced = _sym_count("ADVANCED")
    declined = _sym_count("DECLINED")
    unchanged = _sym_count("UNCHANGED")

    total_row = buckets.get("TOTAL")
    if total_row:
        total = max(0, _opt_int(total_row.get("symbolsTraded")) or (advanced + declined + unchanged))
        total_value = float(_opt_float(total_row.get("value")) or 0.0)
        total_trades = max(0, _opt_int(total_row.get("trades")) or 0)
        total_volume = max(0, _opt_int(total_row.get("volume")) or 0)
    else:
        total = advanced + declined + unchanged
        total_value = sum(
            float(_opt_float(row.get("value")) or 0.0) for row in buckets.values()
        )
        total_trades = sum(max(0, _opt_int(row.get("trades")) or 0) for row in buckets.values())
        total_volume = sum(max(0, _opt_int(row.get("volume")) or 0) for row in buckets.values())

    adv_ratio = round(advanced / total, 6) if total > 0 else 0.0
    return {
        "advanced": advanced,
        "declined": declined,
        "unchanged": unchanged,
        "total": total,
        "adv_ratio": adv_ratio,
        "total_value_egp": round(total_value, 2),
        "total_trades": total_trades,
        "total_volume": total_volume,
        "symbols_traded": total,
    }


def _normalize_symbol_record(item: dict[str, Any], fallback_query: str = "") -> dict[str, Any]:
    reuters = str(item.get("reuters") or item.get("reutersCode") or "").strip().upper()
    isin = str(item.get("isin") or "").strip().upper()
    if reuters:
        symbol = reuters.split(".")[0].strip().upper()
    else:
        symbol = fallback_query.split(".")[0].strip().upper()
    eng_name = str(item.get("engName") or item.get("englishName") or "").strip()
    arb_name = str(item.get("arbName") or item.get("arabicName") or "").strip()
    market_code = str(item.get("marketCode") or item.get("market") or "").strip().upper()
    sector = str(item.get("sectorEngDesc") or item.get("sector") or "").strip()

    is_otc_flag = bool(item.get("is_otc", False))
    if not is_otc_flag:
        if market_code and market_code != "NOPL":
            is_otc_flag = True
        elif "otc" in sector.lower() or "خارج المقصورة" in sector:
            is_otc_flag = True

    return {
        "symbol": symbol,
        "reuters": reuters or (f"{symbol}.CA" if symbol else ""),
        "isin": isin,
        "engName": eng_name,
        "arbName": arb_name,
        "company": eng_name or arb_name or symbol,
        "sectorEngDesc": sector,
        "marketCap": _opt_float(item.get("marketCap")),
        "eps": _opt_float(item.get("eps")),
        "peRatio": _opt_float(item.get("peRatio")),
        "dividendYieldPct": _opt_float(item.get("dividendYieldPct")),
        "openPrice": _opt_float(item.get("openPrice")),
        "high52Week": _opt_float(item.get("high52Week")),
        "low52Week": _opt_float(item.get("low52Week")),
        "livePrice": _opt_float(item.get("livePrice")),
        "marketCode": market_code or None,
        "is_otc": is_otc_flag,
    }


def normalize_quote(raw: dict[str, Any], *, fetched_at: float | None = None) -> dict[str, Any]:
    """Normalize a single Halan get_stock_quotes item and compute EGX halt/limit distances."""
    isin = str(raw.get("isin") or "").strip().upper()
    last_trade = _opt_float(raw.get("lastTradePrice"))
    high_price = _opt_float(raw.get("highPrice"))
    low_price = _opt_float(raw.get("lowPrice"))
    close_price = _opt_float(raw.get("closePrice"))
    ref_price = _opt_float(raw.get("refPrice"))
    cum_vol = _opt_float(raw.get("cumVolume")) or 0.0
    cum_val = _opt_float(raw.get("cumTradeValue")) or 0.0
    cum_tx = _opt_int(raw.get("cumNumTransact")) or 0
    currency = str(raw.get("currency") or "EGP").strip().upper() or "EGP"

    effective_last = last_trade if (last_trade is not None and last_trade > 0) else (
        close_price if (close_price is not None and close_price > 0) else None
    )
    effective_ref = ref_price if (ref_price is not None and ref_price > 0) else (
        close_price if (close_price is not None and close_price > 0) else None
    )

    change_egp: float | None = None
    change_pct: float | None = None
    dist_to_halt_5pct: float | None = None
    dist_to_limit_10pct: float | None = None
    halt_up_5pct: float | None = None
    limit_up_10pct: float | None = None

    if effective_ref is not None and effective_ref > 0:
        halt_up_5pct = round(effective_ref * 1.05, 4)
        limit_up_10pct = round(effective_ref * 1.10, 4)
        if effective_last is not None and effective_last > 0:
            change_egp = round(effective_last - effective_ref, 4)
            change_pct = round((effective_last - effective_ref) / effective_ref * 100.0, 4)
            dist_to_halt_5pct = round(
                (effective_ref * 1.05 - effective_last) / effective_last * 100.0, 4
            )
            dist_to_limit_10pct = round(
                (effective_ref * 1.10 - effective_last) / effective_last * 100.0, 4
            )

    return {
        "isin": isin,
        "lastTradePrice": last_trade,
        "highPrice": high_price,
        "lowPrice": low_price,
        "closePrice": close_price,
        "refPrice": ref_price,
        "cumVolume": cum_vol,
        "cumTradeValue": cum_val,
        "cumNumTransact": cum_tx,
        "currency": currency,
        "last_price": effective_last,
        "ref_price": effective_ref,
        "change_egp": change_egp,
        "change_pct": change_pct,
        "dist_to_halt_5pct": dist_to_halt_5pct,
        "dist_to_limit_10pct": dist_to_limit_10pct,
        "halt_up_5pct": halt_up_5pct,
        "limit_up_10pct": limit_up_10pct,
        "fetched_at": fetched_at,
    }


def normalize_order_book(
    isin: str,
    raw: Any,
    *,
    max_levels: int = 15,
) -> dict[str, Any]:
    """Filter L3 get_active_orders strictly to market=='NOPL' and aggregate into L2 depth."""
    isin_clean = str(isin or "").strip().upper()
    cap = max(1, int(max_levels))
    payload = raw if isinstance(raw, dict) else {}
    raw_bids = payload.get("bids") if isinstance(payload.get("bids"), list) else []
    raw_asks = payload.get("asks") if isinstance(payload.get("asks"), list) else []

    non_nopl_markets: set[str] = set()
    nopl_order_count = 0
    raw_order_count = 0

    def _aggregate_side(orders: list[Any], *, descending: bool) -> list[dict[str, Any]]:
        nonlocal nopl_order_count, raw_order_count
        by_price: dict[float, list[float]] = {}  # price_key -> [total_qty, order_count]
        for order in orders:
            if not isinstance(order, dict):
                continue
            raw_order_count += 1
            market = str(order.get("market") or order.get("marketCode") or "").strip().upper()
            if market != "NOPL":
                if market:
                    non_nopl_markets.add(market)
                else:
                    non_nopl_markets.add("UNKNOWN")
                continue
            price = _opt_float(order.get("price"))
            qty = _opt_float(order.get("qty") if "qty" in order else order.get("quantity"))
            if price is None or price <= 0 or qty is None or qty <= 0:
                continue
            nopl_order_count += 1
            pkey = round(price, 4)
            bucket = by_price.get(pkey)
            if bucket is None:
                by_price[pkey] = [qty, 1.0]
            else:
                bucket[0] += qty
                bucket[1] += 1.0

        sorted_prices = sorted(by_price.keys(), reverse=descending)[:cap]
        levels: list[dict[str, Any]] = []
        running = 0.0
        for pkey in sorted_prices:
            qty_sum, cnt = by_price[pkey]
            running += qty_sum
            levels.append(
                {
                    "price": pkey,
                    "qty": int(round(qty_sum)) if abs(qty_sum - round(qty_sum)) < 1e-6 else round(qty_sum, 4),
                    "orders": int(cnt),
                    "cum_qty": int(round(running)) if abs(running - round(running)) < 1e-6 else round(running, 4),
                }
            )
        return levels

    bids = _aggregate_side(raw_bids, descending=True)
    asks = _aggregate_side(raw_asks, descending=False)

    has_nopl = bool(bids or asks)
    is_otc = (not has_nopl) and bool(non_nopl_markets)

    best_bid = bids[0]["price"] if bids else None
    best_ask = asks[0]["price"] if asks else None
    mid_price = (
        round((best_bid + best_ask) / 2.0, 6)
        if (best_bid is not None and best_ask is not None)
        else None
    )
    spread_egp = (
        round(best_ask - best_bid, 6)
        if (best_bid is not None and best_ask is not None)
        else None
    )
    spread_pct = (
        round((best_ask - best_bid) / mid_price * 100.0, 4)
        if (best_bid is not None and best_ask is not None and mid_price and mid_price > 0)
        else None
    )

    bid_depth_top5 = sum(lvl["qty"] for lvl in bids[:5])
    ask_depth_top5 = sum(lvl["qty"] for lvl in asks[:5])
    total_top5 = bid_depth_top5 + ask_depth_top5
    imbalance_ratio = (
        round((bid_depth_top5 - ask_depth_top5) / total_top5, 6) if total_top5 > 0 else 0.0
    )

    return {
        "isin": isin_clean,
        "bids": bids,
        "asks": asks,
        "best_bid": best_bid,
        "best_ask": best_ask,
        "mid_price": mid_price,
        "spread_egp": spread_egp,
        "spread_pct": spread_pct,
        "bid_depth_top5": bid_depth_top5,
        "ask_depth_top5": ask_depth_top5,
        "imbalance_ratio": imbalance_ratio,
        "is_otc": is_otc,
        "non_nopl_markets": sorted(non_nopl_markets),
        "raw_order_count": raw_order_count,
        "nopl_order_count": nopl_order_count,
    }


def _parse_exec_time_cairo(raw_time: Any) -> tuple[float | None, int, int, str]:
    """Return (sort_epoch_or_seconds, hour, minute, HH:MM:SS) in Cairo local time."""
    if raw_time is None:
        return None, 0, 0, ""

    tz = _cairo_tz()

    # Numeric epoch (ms or seconds)
    if isinstance(raw_time, (int, float)) and not isinstance(raw_time, bool):
        val = float(raw_time)
        if not math.isfinite(val):
            return None, 0, 0, ""
        sec = val / 1000.0 if abs(val) >= 1e11 else val
        dt = datetime.fromtimestamp(sec, tz=timezone.utc).astimezone(tz)
        return sec, dt.hour, dt.minute, dt.strftime("%H:%M:%S")

    txt = str(raw_time).strip()
    if not txt:
        return None, 0, 0, ""

    # Numeric string epoch
    if re.fullmatch(r"\d+(?:\.\d+)?", txt):
        val = float(txt)
        sec = val / 1000.0 if val >= 1e11 else val
        dt = datetime.fromtimestamp(sec, tz=timezone.utc).astimezone(tz)
        return sec, dt.hour, dt.minute, dt.strftime("%H:%M:%S")

    # Plain time-of-day HH:MM[:SS]
    m = _TIME_ONLY_RE.match(txt)
    if m:
        hh = int(m.group(1))
        mm = int(m.group(2))
        ss = int(m.group(3) or 0)
        if 0 <= hh <= 23 and 0 <= mm <= 59 and 0 <= ss <= 59:
            sod = float(hh * 3600 + mm * 60 + ss)
            return sod, hh, mm, f"{hh:02d}:{mm:02d}:{ss:02d}"

    # ISO-8601 datetime
    iso = txt[:-1] + "+00:00" if txt.endswith("Z") else txt
    try:
        dt = datetime.fromisoformat(iso)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=tz)
        else:
            dt = dt.astimezone(tz)
        return dt.timestamp(), dt.hour, dt.minute, dt.strftime("%H:%M:%S")
    except ValueError:
        return None, 0, 0, txt[:8]


def _parse_order_int(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    txt = str(value).strip()
    if not txt:
        return None
    try:
        return int(txt)
    except ValueError:
        return None


def _infer_aggressor_side(buy_order_num: Any, sell_order_num: Any) -> str:
    b_num = _parse_order_int(buy_order_num)
    s_num = _parse_order_int(sell_order_num)
    if b_num is None or s_num is None:
        return "NEUTRAL"
    if b_num > s_num:
        return "BUY"
    if b_num < s_num:
        return "SELL"
    return "NEUTRAL"


def normalize_intraday_tape(
    isin: str,
    raw: Any,
    *,
    candle_minutes: int = 5,
) -> dict[str, Any]:
    """Filter list_market_trades to NOPL, infer aggressor flow, compute VWAP and OHLCV bars."""
    isin_clean = str(isin or "").strip().upper()
    step_min = max(1, min(60, int(candle_minutes)))
    items = _extract_list(raw, ("items", "trades", "data"))

    non_nopl_markets: set[str] = set()
    trades_newest_first: list[dict[str, Any]] = []
    chrono_rows: list[tuple[float, int, str, float, float]] = []

    buy_vol = 0.0
    sell_vol = 0.0
    neutral_vol = 0.0
    total_pv = 0.0
    total_vol = 0.0

    for idx, item in enumerate(items):
        if not isinstance(item, dict):
            continue
        market = str(item.get("marketCode") or item.get("market") or "").strip().upper()
        if market != "NOPL":
            if market:
                non_nopl_markets.add(market)
            else:
                non_nopl_markets.add("UNKNOWN")
            continue

        price = _opt_float(item.get("price"))
        vol = _opt_float(item.get("volume"))
        if price is None or price <= 0 or vol is None or vol <= 0:
            continue

        val = _opt_float(item.get("value"))
        if val is None or val <= 0:
            val = price * vol

        side = _infer_aggressor_side(item.get("buyOrderNumber"), item.get("sellOrderNumber"))
        if side == "BUY":
            buy_vol += vol
        elif side == "SELL":
            sell_vol += vol
        else:
            neutral_vol += vol

        total_pv += price * vol
        total_vol += vol

        sort_key, hh, mm, hms = _parse_exec_time_cairo(item.get("execTime"))
        bucket_mm = (mm // step_min) * step_min
        bucket_label = f"{hh:02d}:{bucket_mm:02d}" if hms else ""

        vol_clean = int(round(vol)) if abs(vol - round(vol)) < 1e-6 else round(vol, 4)
        trades_newest_first.append(
            {
                "isin": str(item.get("isin") or isin_clean).strip().upper(),
                "marketCode": market,
                "ticketNumber": item.get("ticketNumber"),
                "price": price,
                "volume": vol_clean,
                "value": round(val, 2),
                "execTime": item.get("execTime"),
                "time_hhmmss": hms,
                "buyOrderNumber": item.get("buyOrderNumber"),
                "sellOrderNumber": item.get("sellOrderNumber"),
                "side": side,
            }
        )

        if bucket_label:
            # Raw Halan tape is newest-first: -idx ensures older prints precede newer prints on ties.
            chrono_rows.append((sort_key if sort_key is not None else float(-idx), -idx, bucket_label, price, vol))

    # Aggregate oldest -> newest into [HH:MM, o, h, l, c, v, 1]
    chrono_rows.sort(key=lambda row: (row[0], row[1]))
    bucket_order: list[str] = []
    buckets: dict[str, list[Any]] = {}
    for _sk, _neg_i, label, px, vol in chrono_rows:
        bar = buckets.get(label)
        if bar is None:
            buckets[label] = [label, px, px, px, px, vol, 1]
            bucket_order.append(label)
        else:
            if px > bar[2]:
                bar[2] = px
            if px < bar[3]:
                bar[3] = px
            bar[4] = px
            bar[5] += vol

    bars: list[list[Any]] = []
    for label in bucket_order:
        b = buckets[label]
        v = b[5]
        v_clean = int(round(v)) if abs(v - round(v)) < 1e-6 else round(v, 4)
        bars.append([b[0], round(b[1], 4), round(b[2], 4), round(b[3], 4), round(b[4], 4), v_clean, 1])

    vwap = round(total_pv / total_vol, 4) if total_vol > 0 else None
    directional_vol = buy_vol + sell_vol
    aggressor_buy_pct = round(buy_vol / directional_vol, 6) if directional_vol > 0 else 0.0
    net_delta_pct = (
        round((buy_vol - sell_vol) / directional_vol, 6) if directional_vol > 0 else 0.0
    )
    is_otc = (not trades_newest_first) and bool(non_nopl_markets)

    def _clean_qty(q: float) -> int | float:
        return int(round(q)) if abs(q - round(q)) < 1e-6 else round(q, 4)

    return {
        "isin": isin_clean,
        "trades": trades_newest_first,
        "bars": bars,
        "candle_minutes": step_min,
        "vwap": vwap,
        "buy_volume": _clean_qty(buy_vol),
        "sell_volume": _clean_qty(sell_vol),
        "neutral_volume": _clean_qty(neutral_vol),
        "total_volume": _clean_qty(total_vol),
        "total_value": round(total_pv, 2),
        "trade_count": len(trades_newest_first),
        "aggressor_buy_pct": aggressor_buy_pct,
        "net_delta_pct": net_delta_pct,
        "is_otc": is_otc,
        "non_nopl_markets": sorted(non_nopl_markets),
    }


def _parse_date_ymd(raw_date: Any) -> str | None:
    if raw_date is None or isinstance(raw_date, bool):
        return None
    tz = _cairo_tz()
    if isinstance(raw_date, (int, float)):
        val = float(raw_date)
        if not math.isfinite(val):
            return None
        sec = val / 1000.0 if abs(val) >= 1e11 else val
        return datetime.fromtimestamp(sec, tz=timezone.utc).astimezone(tz).strftime("%Y-%m-%d")

    txt = str(raw_date).strip()
    if not txt:
        return None
    if re.fullmatch(r"\d+(?:\.\d+)?", txt):
        val = float(txt)
        sec = val / 1000.0 if val >= 1e11 else val
        return datetime.fromtimestamp(sec, tz=timezone.utc).astimezone(tz).strftime("%Y-%m-%d")
    if len(txt) >= 10 and re.fullmatch(r"\d{4}-\d{2}-\d{2}", txt[:10]):
        return txt[:10]
    iso = txt[:-1] + "+00:00" if txt.endswith("Z") else txt
    try:
        dt = datetime.fromisoformat(iso)
        if dt.tzinfo is not None:
            dt = dt.astimezone(tz)
        return dt.strftime("%Y-%m-%d")
    except ValueError:
        return None


def normalize_daily_history(raw: Any) -> list[list[Any]]:
    """Normalize get_symbol_history output into [[YYYY-MM-DD, o, h, l, c, v, 1], ...] oldest->newest."""
    items = _extract_list(raw, ("items", "history", "bars", "data"))
    by_day: dict[str, list[Any]] = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        ymd = _parse_date_ymd(
            item.get("tradeDate")
            or item.get("date")
            or item.get("sessionDate")
            or item.get("timestamp")
            or item.get("time")
        )
        if not ymd:
            continue
        c = _opt_float(item.get("closePrice") if "closePrice" in item else item.get("close"))
        if c is None or c <= 0:
            continue
        o = _opt_float(item.get("openPrice") if "openPrice" in item else item.get("open"))
        h = _opt_float(item.get("highPrice") if "highPrice" in item else item.get("high"))
        lo = _opt_float(item.get("lowPrice") if "lowPrice" in item else item.get("low"))
        v = _opt_float(
            item.get("tradeVolume") if "tradeVolume" in item else item.get("volume")
        ) or 0.0
        o = o if (o is not None and o > 0) else c
        h = h if (h is not None and h > 0) else max(o, c)
        lo = lo if (lo is not None and lo > 0) else min(o, c)
        v_clean = int(round(v)) if abs(v - round(v)) < 1e-6 else round(v, 4)
        by_day[ymd] = [ymd, round(o, 4), round(h, 4), round(lo, 4), round(c, 4), v_clean, 1]

    return [by_day[day] for day in sorted(by_day.keys())]


def normalize_bulletin_item(item: dict[str, Any], *, kind: str = "bulletin") -> dict[str, Any]:
    """Normalize Halan bulletin/news items with HTML stripping and Arabic-in-contentEn fallback."""
    heading_en = clean_halan_html(item.get("headingEn") or item.get("titleEn") or item.get("title"))
    heading_ar = clean_halan_html(item.get("headingAr") or item.get("titleAr"))
    content_en = clean_halan_html(
        item.get("contentEn")
        or item.get("bodyEn")
        or item.get("descriptionEn")
        or item.get("content")
        or item.get("body")
    )
    content_ar = clean_halan_html(
        item.get("contentAr") or item.get("bodyAr") or item.get("descriptionAr")
    )

    body = content_en or content_ar
    fallback_headline = body.splitlines()[0][:140] if body else ""
    title = heading_en or heading_ar or fallback_headline

    combined_text = f"{title}\n{body}"
    is_arabic = bool(_ARABIC_RE.search(combined_text))

    raw_ts = (
        item.get("publishedAt")
        or item.get("publishDate")
        or item.get("date")
        or item.get("createdAt")
        or item.get("timestamp")
    )
    published_at: str | None = None
    if isinstance(raw_ts, (int, float)) and not isinstance(raw_ts, bool):
        sec = float(raw_ts) / 1000.0 if abs(float(raw_ts)) >= 1e11 else float(raw_ts)
        published_at = datetime.fromtimestamp(sec, tz=timezone.utc).astimezone(_cairo_tz()).isoformat()
    elif raw_ts is not None:
        published_at = str(raw_ts).strip() or None

    return {
        "id": item.get("id") or item.get("bulletinId") or item.get("newsId"),
        "isin": str(item.get("isin") or "").strip().upper() or None,
        "kind": kind,
        "type": item.get("type") if "type" in item else item.get("typeCode"),
        "title": title,
        "body": body,
        "headingEn": heading_en,
        "headingAr": heading_ar,
        "contentEn": content_en,
        "contentAr": content_ar,
        "published_at": published_at,
        "is_arabic": is_arabic,
        "source": str(item.get("source") or "Halan").strip(),
    }


def is_symbol_otc(
    meta: dict[str, Any] | None = None,
    book: dict[str, Any] | None = None,
    tape: dict[str, Any] | None = None,
) -> bool:
    """Return True if metadata, L2 order book, or intraday tape confirms OTC / non-NOPL listing."""
    if isinstance(meta, dict):
        if meta.get("is_otc") is True:
            return True
        for key in ("marketCode", "market", "board", "marketType"):
            val = str(meta.get(key) or "").strip().upper()
            if not val:
                continue
            if val != "NOPL":
                return True
        sector = str(meta.get("sectorEngDesc") or meta.get("sector") or "").lower()
        if "otc" in sector or "orders market" in sector or "خارج المقصورة" in sector:
            return True

    if isinstance(book, dict):
        if book.get("is_otc") is True:
            return True
        if not book.get("bids") and not book.get("asks") and book.get("non_nopl_markets"):
            return True

    if isinstance(tape, dict):
        if tape.get("is_otc") is True:
            return True
        if not tape.get("trades") and tape.get("non_nopl_markets"):
            return True

    return False


# ---------------------------------------------------------------------------
# PKCE & Transient Loopback OAuth Callback Helpers
# ---------------------------------------------------------------------------


def _generate_pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


def _make_callback_handler(result_box: dict[str, Any], event: threading.Event):
    class _OAuthCallbackHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            # Suppress stdout/stderr request logging so auth codes/state never leak.
            return

        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            if parsed.path != "/oauth/callback":
                body = b"Not Found"
                self.send_response(404)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

            params = parse_qs(parsed.query, keep_blank_values=False)
            code = (params.get("code") or [""])[0].strip()
            state = (params.get("state") or [""])[0].strip()
            error = (params.get("error") or [""])[0].strip()
            error_desc = (params.get("error_description") or [""])[0].strip()

            result_box["code"] = code
            result_box["state"] = state
            result_box["error"] = error
            result_box["error_description"] = error_desc
            event.set()

            if error or not code:
                status_code = 400
                safe_msg = html.escape(error_desc or error or "Missing authorization code.")
                page = (
                    "<!doctype html><html><head><meta charset='utf-8'><title>Praecursor-EGX</title></head>"
                    "<body style='background:#050505;color:#F5F5F5;font-family:monospace;padding:32px;'>"
                    f"<h2>HALAN AUTHENTICATION FAILED</h2><p>{safe_msg}</p>"
                    "<p>You may close this browser tab.</p></body></html>"
                )
            else:
                status_code = 200
                page = (
                    "<!doctype html><html><head><meta charset='utf-8'><title>Praecursor-EGX</title></head>"
                    "<body style='background:#050505;color:#F5F5F5;font-family:monospace;padding:32px;'>"
                    "<h2>PRAECURSOR-EGX // HALAN LINK RECEIVED</h2>"
                    "<p>Authorization code captured. You may close this browser tab and return to Praecursor.</p>"
                    "</body></html>"
                )

            encoded = page.encode("utf-8")
            self.send_response(status_code)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)

    return _OAuthCallbackHandler


# ---------------------------------------------------------------------------
# Main Halan Live Transport & Data Engine Client
# ---------------------------------------------------------------------------


class HalanLiveClient:
    """Native Halan Borsa OAuth PKCE + Streamable HTTP MCP client with WAF protection & caching."""

    def __init__(
        self,
        *,
        vault: HalanTokenVault | None = None,
        waf_guard: WafRateGuard | None = None,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        http_opener: Callable[[Request, float], Any] | None = None,
        clock: Callable[[], float] | None = None,
        sleep_fn: Callable[[float], None] | None = None,
        symbol_cache_path: Path | None = None,
        t0_cache_path: Path | None = None,
        daily_cache_path: Path | None = None,
    ) -> None:
        self._clock = clock or time.time
        self._sleep = sleep_fn or time.sleep
        self.vault = vault or HalanTokenVault(clock=self._clock)
        self.waf = waf_guard or WafRateGuard(clock=self._clock)
        self.timeout = max(2.0, min(60.0, float(timeout)))
        self._http_opener = http_opener

        self._symbol_cache_path = symbol_cache_path
        self._t0_cache_path = t0_cache_path
        self._daily_cache_path = daily_cache_path

        self._token_lock = threading.Lock()
        self._session_lock = threading.Lock()
        self._rpc_id_lock = threading.Lock()
        self._cache_lock = threading.Lock()

        self._cached_tokens: dict[str, Any] | None = None
        self._mcp_session_id: str | None = None
        self._mcp_initialized: bool = False
        self._rpc_id: int = 0

        self._symbol_cache: dict[str, dict[str, Any]] | None = None
        self._quote_cache: dict[str, tuple[float, dict[str, Any]]] = {}
        self._daily_cache: dict[str, tuple[float, list[list[Any]]]] = {}
        self._index_cache: dict[tuple[str, ...], tuple[float, list[dict[str, Any]]]] = {}
        self._t0_cache: tuple[float, frozenset[str]] | None = None

    # ---- Paths ----

    @property
    def symbol_cache_path(self) -> Path:
        return self._symbol_cache_path or (cache_dir() / HALAN_SYMBOL_CACHE_FILENAME)

    @property
    def t0_cache_path(self) -> Path:
        return self._t0_cache_path or (cache_dir() / HALAN_T0_CACHE_FILENAME)

    @property
    def daily_cache_path(self) -> Path:
        return self._daily_cache_path or (cache_dir() / HALAN_DAILY_CACHE_FILENAME)

    # ---- DPAPI Token Vault Delegates ----

    def has_tokens(self) -> bool:
        return self.vault.has_tokens()

    def token_status(self) -> dict[str, Any]:
        return self.vault.token_status()

    def save_tokens(self, tokens: dict[str, Any]) -> None:
        with self._token_lock:
            self.vault.save_tokens(tokens)
            self._cached_tokens = self.vault.load_tokens()

    def load_tokens(self) -> dict[str, Any] | None:
        with self._token_lock:
            data = self.vault.load_tokens()
            self._cached_tokens = data
            return dict(data) if data is not None else None

    def clear_tokens(self) -> None:
        with self._token_lock:
            self.vault.clear_tokens()
            self._cached_tokens = None
        with self._session_lock:
            self._mcp_session_id = None
            self._mcp_initialized = False

    # ---- Low-Level HTTP Helper ----

    def _next_rpc_id(self) -> int:
        with self._rpc_id_lock:
            self._rpc_id += 1
            return self._rpc_id

    def _perform_http(
        self,
        url: str,
        *,
        method: str = "GET",
        headers: dict[str, str] | None = None,
        data: bytes | None = None,
        max_bytes: int = DEFAULT_MAX_RESPONSE_BYTES,
        timeout: float | None = None,
    ) -> tuple[int, dict[str, str], bytes]:
        safe_url = validate_halan_url(url)
        req_headers = {"User-Agent": USER_AGENT}
        if headers:
            req_headers.update(headers)
        req = Request(safe_url, data=data, headers=req_headers, method=method)
        opener = self._http_opener or _open_request
        eff_timeout = self.timeout if timeout is None else float(timeout)

        with opener(req, eff_timeout) as resp:
            status_code = int(getattr(resp, "status", 200) or 200)
            resp_headers_obj = getattr(resp, "headers", None) or {}
            resp_headers = {str(k).lower(): str(v) for k, v in dict(resp_headers_obj).items()}
            raw = resp.read(max_bytes + 1)

        if len(raw) > max_bytes:
            raise HalanLiveError(f"Halan HTTP response exceeded bounded cap ({max_bytes} bytes).")
        return status_code, resp_headers, raw

    # ---- OAuth 2.0 PKCE + DCR + Transient Loopback Server ----

    def discover_oauth_metadata(self) -> dict[str, Any]:
        """Fetch and validate OAuth authorization server metadata from api-redirect.halan.io."""
        try:
            status, headers, raw = self._perform_http(
                HALAN_OAUTH_METADATA_URL,
                method="GET",
                headers={"Accept": "application/json"},
            )
        except HTTPError as exc:
            if exc.code in WAF_HTTP_CODES:
                delay = self.waf.record_waf_block(f"OAuth metadata HTTP {exc.code}", status_code=exc.code)
                raise HalanWafBackoffError(
                    f"Halan WAF blocked OAuth metadata (HTTP {exc.code}).",
                    retry_after=delay,
                    status_code=exc.code,
                ) from exc
            raise HalanAuthError(f"OAuth metadata discovery failed (HTTP {exc.code}).") from exc
        except (URLError, TimeoutError, OSError) as exc:
            self.waf.mark_offline(f"OAuth metadata unreachable: {exc}")
            raise HalanAuthError(f"OAuth metadata unreachable: {exc}") from exc

        if _looks_like_html(raw, headers.get("content-type", "")):
            delay = self.waf.record_waf_block("Non-JSON WAF HTML response on OAuth metadata", status_code=status)
            raise HalanWafBackoffError(
                "Halan WAF returned HTML during OAuth metadata discovery.",
                retry_after=delay,
                status_code=status,
            )

        try:
            meta = json.loads(raw.decode("utf-8", errors="replace"))
        except json.JSONDecodeError as exc:
            raise HalanAuthError(f"Malformed OAuth metadata JSON: {exc}") from exc

        if not isinstance(meta, dict):
            raise HalanAuthError("OAuth metadata payload is not a JSON object.")

        auth_ep = validate_halan_url(str(meta.get("authorization_endpoint") or ""))
        token_ep = validate_halan_url(str(meta.get("token_endpoint") or ""))
        reg_ep_raw = str(meta.get("registration_endpoint") or HALAN_OAUTH_REGISTER_URL).strip()
        reg_ep = validate_halan_url(reg_ep_raw)
        scopes = meta.get("scopes_supported")
        default_scope = " ".join(str(s) for s in scopes) if isinstance(scopes, list) else str(meta.get("scope") or "")

        return {
            "authorization_endpoint": auth_ep,
            "token_endpoint": token_ep,
            "registration_endpoint": reg_ep,
            "scope": default_scope.strip(),
        }

    def register_oauth_client(self, registration_endpoint: str, redirect_uri: str) -> str:
        """Register a public PKCE OAuth 2.0 client via Dynamic Client Registration (DCR)."""
        safe_ep = validate_halan_url(registration_endpoint)
        body = json.dumps(
            {
                "client_name": "Praecursor-EGX Desktop",
                "redirect_uris": [redirect_uri],
                "grant_types": ["authorization_code", "refresh_token"],
                "response_types": ["code"],
                "token_endpoint_auth_method": "none",
            }
        ).encode("utf-8")
        try:
            status, headers, raw = self._perform_http(
                safe_ep,
                method="POST",
                headers={"Content-Type": "application/json", "Accept": "application/json"},
                data=body,
            )
        except HTTPError as exc:
            if exc.code in WAF_HTTP_CODES:
                delay = self.waf.record_waf_block(f"OAuth DCR HTTP {exc.code}", status_code=exc.code)
                raise HalanWafBackoffError(
                    f"Halan WAF blocked OAuth registration (HTTP {exc.code}).",
                    retry_after=delay,
                    status_code=exc.code,
                ) from exc
            raise HalanAuthError(f"OAuth client registration failed (HTTP {exc.code}).") from exc
        except (URLError, TimeoutError, OSError) as exc:
            self.waf.mark_offline(f"OAuth registration unreachable: {exc}")
            raise HalanAuthError(f"OAuth registration unreachable: {exc}") from exc

        if _looks_like_html(raw, headers.get("content-type", "")):
            delay = self.waf.record_waf_block("Non-JSON WAF HTML response on OAuth DCR", status_code=status)
            raise HalanWafBackoffError(
                "Halan WAF returned HTML during OAuth client registration.",
                retry_after=delay,
                status_code=status,
            )

        try:
            parsed = json.loads(raw.decode("utf-8", errors="replace"))
        except json.JSONDecodeError as exc:
            raise HalanAuthError(f"Invalid JSON from OAuth DCR endpoint: {exc}") from exc

        client_id = str((parsed or {}).get("client_id") or "").strip() if isinstance(parsed, dict) else ""
        if not client_id:
            raise HalanAuthError("OAuth DCR response omitted client_id.")
        return client_id

    def start_oauth_login(
        self,
        timeout_seconds: float = 180.0,
        cancel_event: threading.Event | None = None,
        open_browser: bool = True,
        *,
        browser_opener: Callable[[str], Any] | None = None,
    ) -> dict[str, Any]:
        """Run native OAuth 2.0 PKCE (S256) + DCR flow with a strictly transient loopback server."""
        result_box: dict[str, Any] = {}
        callback_event = threading.Event()
        stop_server = threading.Event()
        handler_cls = _make_callback_handler(result_box, callback_event)
        server = HTTPServer(("127.0.0.1", 0), handler_cls)
        server.timeout = 0.15
        port = int(server.server_address[1])
        redirect_uri = f"http://localhost:{port}/oauth/callback"

        def _serve_until_done() -> None:
            while not stop_server.is_set() and not callback_event.is_set():
                try:
                    server.handle_request()
                except OSError:
                    break

        server_thread = threading.Thread(
            target=_serve_until_done,
            name="praecursor-halan-oauth-callback",
            daemon=True,
        )

        auth_url = ""
        try:
            meta = self.discover_oauth_metadata()
            client_id = self.register_oauth_client(meta["registration_endpoint"], redirect_uri)
            code_verifier, code_challenge = _generate_pkce_pair()
            state = secrets.token_urlsafe(24)

            query_params: dict[str, str] = {
                "response_type": "code",
                "client_id": client_id,
                "redirect_uri": redirect_uri,
                "code_challenge": code_challenge,
                "code_challenge_method": "S256",
                "state": state,
            }
            if meta.get("scope"):
                query_params["scope"] = meta["scope"]

            sep = "&" if "?" in meta["authorization_endpoint"] else "?"
            auth_url = validate_halan_url(f"{meta['authorization_endpoint']}{sep}{urlencode(query_params)}")

            server_thread.start()

            if open_browser:
                opener_fn = browser_opener or webbrowser.open
                opener_fn(auth_url)

            deadline = time.monotonic() + max(0.2, float(timeout_seconds))
            while not callback_event.is_set():
                if cancel_event is not None and cancel_event.is_set():
                    return {
                        "ok": False,
                        "status": "CANCELLED",
                        "auth_url": auth_url,
                        "token_status": self.token_status(),
                        "error": "Halan OAuth login cancelled.",
                    }
                if time.monotonic() >= deadline:
                    return {
                        "ok": False,
                        "status": "TIMEOUT",
                        "auth_url": auth_url,
                        "token_status": self.token_status(),
                        "error": f"Halan OAuth login timed out after {int(timeout_seconds)}s.",
                    }
                callback_event.wait(timeout=0.1)

            cb_error = str(result_box.get("error") or "").strip()
            if cb_error:
                desc = str(result_box.get("error_description") or cb_error).strip()
                return {
                    "ok": False,
                    "status": "ERROR",
                    "auth_url": auth_url,
                    "token_status": self.token_status(),
                    "error": _redact_halan_secrets(f"Halan OAuth denied: {desc}"),
                }

            cb_state = str(result_box.get("state") or "")
            if not cb_state or not secrets.compare_digest(cb_state, state):
                return {
                    "ok": False,
                    "status": "ERROR",
                    "auth_url": auth_url,
                    "token_status": self.token_status(),
                    "error": "Halan OAuth callback state mismatch (possible CSRF).",
                }

            cb_code = str(result_box.get("code") or "").strip()
            if not cb_code:
                return {
                    "ok": False,
                    "status": "ERROR",
                    "auth_url": auth_url,
                    "token_status": self.token_status(),
                    "error": "Halan OAuth callback missing authorization code.",
                }

            # Exchange code for tokens
            token_form = urlencode(
                {
                    "grant_type": "authorization_code",
                    "code": cb_code,
                    "redirect_uri": redirect_uri,
                    "client_id": client_id,
                    "code_verifier": code_verifier,
                }
            ).encode("utf-8")

            status, headers, raw = self._perform_http(
                meta["token_endpoint"],
                method="POST",
                headers={
                    "Content-Type": "application/x-www-form-urlencoded",
                    "Accept": "application/json",
                },
                data=token_form,
            )
            if _looks_like_html(raw, headers.get("content-type", "")):
                delay = self.waf.record_waf_block(
                    "Non-JSON WAF HTML response during token exchange", status_code=status
                )
                return {
                    "ok": False,
                    "status": "BACKOFF",
                    "auth_url": auth_url,
                    "token_status": self.token_status(),
                    "error": f"Halan WAF blocked token exchange (backoff {int(delay)}s).",
                }

            tok_payload = json.loads(raw.decode("utf-8", errors="replace"))
            if not isinstance(tok_payload, dict) or not tok_payload.get("access_token"):
                return {
                    "ok": False,
                    "status": "ERROR",
                    "auth_url": auth_url,
                    "token_status": self.token_status(),
                    "error": "Halan token endpoint response omitted access_token.",
                }

            now = float(self._clock())
            expires_in = _opt_float(tok_payload.get("expires_in"))
            expires_at = (now + expires_in) if expires_in is not None else None

            stored = {
                "client_id": client_id,
                "access_token": str(tok_payload.get("access_token") or "").strip(),
                "refresh_token": str(tok_payload.get("refresh_token") or "").strip(),
                "expires_at": expires_at,
                "token_endpoint": meta["token_endpoint"],
                "authorization_endpoint": meta["authorization_endpoint"],
                "registration_endpoint": meta["registration_endpoint"],
                "scope": str(tok_payload.get("scope") or meta.get("scope") or "").strip(),
            }
            self.save_tokens(stored)
            with self._session_lock:
                self._mcp_session_id = None
                self._mcp_initialized = False
            self.waf.record_success()

            return {
                "ok": True,
                "status": "CONNECTED",
                "auth_url": auth_url,
                "token_status": self.token_status(),
                "error": None,
            }
        except (HalanLiveError, HTTPError, URLError, TimeoutError, OSError, ValueError, json.JSONDecodeError) as exc:
            err_msg = _redact_halan_secrets(str(exc))
            _LOG.warning("Halan OAuth login failed: %s", err_msg)
            return {
                "ok": False,
                "status": "ERROR",
                "auth_url": auth_url,
                "token_status": self.token_status(),
                "error": err_msg,
            }
        finally:
            stop_server.set()
            if server_thread.is_alive():
                server_thread.join(timeout=1.5)
            try:
                server.server_close()
            except Exception:
                pass

    def ensure_valid_access_token(self, *, force_refresh: bool = False) -> str:
        """Return a valid Bearer access token, transparently refreshing expired tokens under a lock."""
        with self._token_lock:
            tokens = self._cached_tokens
            if tokens is None:
                try:
                    tokens = self.vault.load_tokens()
                except Exception as exc:
                    self.waf.mark_auth_required(f"Stored Halan OAuth vault unreadable: {exc}")
                    raise HalanAuthError(f"Stored Halan OAuth vault unreadable: {exc}") from exc
                self._cached_tokens = tokens

            if not tokens:
                self.waf.mark_auth_required("Halan OAuth login required.")
                raise HalanAuthError("Halan OAuth login required.")

            now = float(self._clock())
            access_token = str(tokens.get("access_token") or "").strip()
            expires_at = _opt_float(tokens.get("expires_at"))

            needs_refresh = (
                force_refresh
                or not access_token
                or (expires_at is not None and expires_at - 60.0 <= now)
            )
            if not needs_refresh:
                return access_token

            refresh_token = str(tokens.get("refresh_token") or "").strip()
            token_ep = str(tokens.get("token_endpoint") or "").strip()
            client_id = str(tokens.get("client_id") or "").strip()
            if not refresh_token or not token_ep or not client_id:
                self.waf.mark_auth_required("Halan access token expired; please reconnect Halan.")
                raise HalanAuthError("Halan access token expired and cannot be refreshed.")

            form = urlencode(
                {
                    "grant_type": "refresh_token",
                    "refresh_token": refresh_token,
                    "client_id": client_id,
                }
            ).encode("utf-8")

            try:
                status, headers, raw = self._perform_http(
                    validate_halan_url(token_ep),
                    method="POST",
                    headers={
                        "Content-Type": "application/x-www-form-urlencoded",
                        "Accept": "application/json",
                    },
                    data=form,
                )
            except HTTPError as exc:
                if exc.code in WAF_HTTP_CODES:
                    delay = self.waf.record_waf_block(f"OAuth refresh HTTP {exc.code}", status_code=exc.code)
                    raise HalanWafBackoffError(
                        f"Halan WAF blocked token refresh (HTTP {exc.code}).",
                        retry_after=delay,
                        status_code=exc.code,
                    ) from exc
                self.waf.mark_auth_required(f"Halan token refresh rejected (HTTP {exc.code}).")
                raise HalanAuthError(f"Halan token refresh rejected (HTTP {exc.code}).") from exc
            except (URLError, TimeoutError, OSError) as exc:
                self.waf.mark_offline(f"Halan token refresh unreachable: {exc}")
                raise HalanLiveError(f"Halan token refresh unreachable: {exc}") from exc

            if _looks_like_html(raw, headers.get("content-type", "")):
                delay = self.waf.record_waf_block(
                    "Non-JSON WAF HTML response on token refresh", status_code=status
                )
                raise HalanWafBackoffError(
                    "Halan WAF returned HTML during token refresh.",
                    retry_after=delay,
                    status_code=status,
                )

            try:
                refreshed = json.loads(raw.decode("utf-8", errors="replace"))
            except json.JSONDecodeError as exc:
                self.waf.mark_auth_required("Invalid JSON returned during token refresh.")
                raise HalanAuthError(f"Invalid JSON from token refresh endpoint: {exc}") from exc

            new_access = str((refreshed or {}).get("access_token") or "").strip() if isinstance(refreshed, dict) else ""
            if not new_access:
                self.waf.mark_auth_required("Halan token refresh response omitted access_token.")
                raise HalanAuthError("Halan token refresh response omitted access_token.")

            updated = dict(tokens)
            updated["access_token"] = new_access
            if refreshed.get("refresh_token"):
                updated["refresh_token"] = str(refreshed["refresh_token"]).strip()
            if refreshed.get("scope"):
                updated["scope"] = str(refreshed["scope"]).strip()
            exp_in = _opt_float(refreshed.get("expires_in"))
            if exp_in is not None:
                updated["expires_at"] = now + exp_in
            elif refreshed.get("expires_at") is not None:
                updated["expires_at"] = _opt_float(refreshed.get("expires_at"))

            self.vault.save_tokens(updated)
            self._cached_tokens = updated
            return new_access

    # ---- MCP Streamable HTTP Transport ----

    def _mcp_post(
        self,
        payload: dict[str, Any],
        *,
        token: str,
        max_bytes: int = DEFAULT_MAX_RESPONSE_BYTES,
        expected_id: int | None = None,
    ) -> dict[str, Any]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "Authorization": f"Bearer {token}",
        }
        if self._mcp_session_id:
            headers["Mcp-Session-Id"] = self._mcp_session_id

        body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        self.waf.record_request("general")
        try:
            status, resp_headers, raw = self._perform_http(
                HALAN_MCP_URL,
                method="POST",
                headers=headers,
                data=body,
                max_bytes=max_bytes,
            )
        except HTTPError as exc:
            if exc.code in WAF_HTTP_CODES:
                delay = self.waf.record_waf_block(f"Halan MCP HTTP {exc.code}", status_code=exc.code)
                raise HalanWafBackoffError(
                    f"Halan WAF blocked MCP request (HTTP {exc.code}; backoff {int(delay)}s).",
                    retry_after=delay,
                    status_code=exc.code,
                ) from exc
            raise
        except (URLError, TimeoutError, OSError) as exc:
            self.waf.mark_offline(f"Halan MCP unreachable: {exc}")
            raise HalanLiveError(f"Halan MCP unreachable: {exc}") from exc

        session_id = resp_headers.get("mcp-session-id")
        if session_id:
            self._mcp_session_id = session_id.strip()

        if status == 202 and not raw.strip():
            return {}

        ct = resp_headers.get("content-type", "")
        if _looks_like_html(raw, ct):
            delay = self.waf.record_waf_block("Non-JSON WAF HTML response on MCP call", status_code=status)
            raise HalanWafBackoffError(
                f"Halan WAF returned HTML challenge page (backoff {int(delay)}s).",
                retry_after=delay,
                status_code=status,
            )

        if not raw.strip():
            return {}

        return parse_mcp_payload(raw, ct, expected_id=expected_id)

    def _ensure_mcp_session(self, token: str) -> None:
        if self._mcp_initialized:
            return
        with self._session_lock:
            if self._mcp_initialized:
                return
            init_id = self._next_rpc_id()
            init_payload = {
                "jsonrpc": "2.0",
                "id": init_id,
                "method": "initialize",
                "params": {
                    "protocolVersion": MCP_PROTOCOL_VERSION,
                    "capabilities": {},
                    "clientInfo": {"name": "Praecursor-EGX", "version": "0.8.0"},
                },
            }
            resp = self._mcp_post(init_payload, token=token, expected_id=init_id)
            if "error" in resp and resp["error"]:
                raise HalanToolError(f"MCP initialize failed: {resp['error']}")

            notif_payload = {
                "jsonrpc": "2.0",
                "method": "notifications/initialized",
            }
            self._mcp_post(notif_payload, token=token, expected_id=None)
            self._mcp_initialized = True

    def call_tool(
        self,
        name: str,
        arguments: dict[str, Any] | None = None,
        *,
        _retry_auth: bool = True,
        _retry_session: bool = True,
    ) -> Any:
        """Invoke a Halan MCP tool over Streamable HTTP with auto-init, 401 refresh retry, and WAF caps."""
        self.waf.check_allowed("general")
        token = self.ensure_valid_access_token(force_refresh=False)
        max_bytes = (
            ACTIVE_ORDERS_MAX_RESPONSE_BYTES
            if name == "get_active_orders"
            else DEFAULT_MAX_RESPONSE_BYTES
        )

        try:
            self._ensure_mcp_session(token)
            rpc_id = self._next_rpc_id()
            req_payload = {
                "jsonrpc": "2.0",
                "id": rpc_id,
                "method": "tools/call",
                "params": {
                    "name": name,
                    "arguments": dict(arguments or {}),
                },
            }
            rpc_resp = self._mcp_post(
                req_payload,
                token=token,
                max_bytes=max_bytes,
                expected_id=rpc_id,
            )
        except HTTPError as exc:
            if exc.code == 401 and _retry_auth:
                _LOG.info("Halan MCP returned HTTP 401 on %s; refreshing OAuth token once.", name)
                self.ensure_valid_access_token(force_refresh=True)
                with self._session_lock:
                    self._mcp_session_id = None
                    self._mcp_initialized = False
                return self.call_tool(
                    name,
                    arguments,
                    _retry_auth=False,
                    _retry_session=_retry_session,
                )
            if exc.code == 401:
                self.waf.mark_auth_required("Halan MCP unauthorized (HTTP 401); please reconnect.")
                raise HalanAuthError("Halan MCP unauthorized (HTTP 401).") from exc
            if exc.code == 404 and self._mcp_session_id and _retry_session:
                with self._session_lock:
                    self._mcp_session_id = None
                    self._mcp_initialized = False
                return self.call_tool(
                    name,
                    arguments,
                    _retry_auth=_retry_auth,
                    _retry_session=False,
                )
            raise HalanLiveError(f"Halan MCP tool {name} failed with HTTP {exc.code}.") from exc

        parsed = _extract_mcp_tool_result(rpc_resp)
        self.waf.record_success()
        return parsed

    # ---- Disk Cache Helpers ----

    def _load_symbol_cache_locked(self) -> dict[str, dict[str, Any]]:
        if self._symbol_cache is not None:
            return self._symbol_cache
        target = self.symbol_cache_path
        loaded: dict[str, dict[str, Any]] = {}
        if target.is_file():
            try:
                raw = json.loads(target.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    for k, v in raw.items():
                        if isinstance(v, dict) and v.get("isin"):
                            loaded[str(k).upper()] = dict(v)
            except Exception as exc:
                _LOG.warning("Ignoring corrupt Halan symbol cache: %s", exc)
        self._symbol_cache = loaded
        return loaded

    def _persist_symbol_cache_locked(self) -> None:
        if self._symbol_cache is None:
            return
        try:
            _atomic_write_json(self.symbol_cache_path, self._symbol_cache)
        except OSError as exc:
            _LOG.warning("Failed to persist Halan symbol cache: %s", exc)

    def get_cached_symbols(self) -> dict[str, dict[str, Any]]:
        """Return merged liquid seed map + disk-cached symbols keyed by bare uppercase ticker."""
        merged: dict[str, dict[str, Any]] = {k: dict(v) for k, v in LIQUID_SEED_SYMBOLS.items()}
        with self._cache_lock:
            cache = self._load_symbol_cache_locked()
            for sym, rec in cache.items():
                merged[sym] = dict(rec)
        return merged

    def _load_daily_disk_cache_locked(self) -> dict[str, Any]:
        target = self.daily_cache_path
        if not target.is_file():
            return {}
        try:
            data = json.loads(target.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _save_daily_disk_cache_locked(self, data: dict[str, Any]) -> None:
        try:
            _atomic_write_json(self.daily_cache_path, data)
        except OSError as exc:
            _LOG.warning("Failed to persist Halan daily history cache: %s", exc)

    # ---- Verified Live Halan Tool Methods ----

    def is_market_open(self) -> dict[str, Any]:
        """Query live EGX session open/close timestamps from Halan."""
        raw = self.call_tool("is_market_open", {})
        data = raw if isinstance(raw, dict) else {}
        return {
            "isOpen": bool(data.get("isOpen", False)),
            "timestamp": _opt_int(data.get("timestamp")),
            "willCloseAt": _opt_int(data.get("willCloseAt")),
            "willOpenAt": _opt_int(data.get("willOpenAt")),
            "lastClosedAt": _opt_int(data.get("lastClosedAt")),
        }

    def get_market_activity(self) -> dict[str, Any]:
        """Query and normalize EGX market breadth & turnover."""
        raw = self.call_tool("get_market_activity", {})
        return normalize_market_activity(raw)

    def _find_in_symbol_cache(self, query: str) -> dict[str, Any] | None:
        q_up = query.strip().upper()
        bare = q_up.split(".")[0]
        with self._cache_lock:
            cache = self._load_symbol_cache_locked()
            if bare in cache:
                return dict(cache[bare])
            for rec in cache.values():
                if (
                    str(rec.get("isin") or "").upper() == q_up
                    or str(rec.get("reuters") or "").upper() == q_up
                    or str(rec.get("engName") or "").strip().upper() == q_up
                    or str(rec.get("arbName") or "").strip() == query.strip()
                ):
                    return dict(rec)
        return None

    def _find_in_seed_map(self, query: str) -> dict[str, Any] | None:
        q_up = query.strip().upper()
        bare = q_up.split(".")[0]
        if bare in LIQUID_SEED_SYMBOLS:
            rec = dict(LIQUID_SEED_SYMBOLS[bare])
            rec["from_seed"] = True
            return rec
        for rec in LIQUID_SEED_SYMBOLS.values():
            if str(rec.get("isin") or "").upper() == q_up or str(rec.get("reuters") or "").upper() == q_up:
                out = dict(rec)
                out["from_seed"] = True
                return out
        return None

    def resolve_symbol(
        self,
        query: str,
        company_name: str | None = None,
        *,
        allow_network: bool = True,
        force_refresh: bool = False,
    ) -> dict[str, Any] | None:
        """Resolve ticker, ISIN, or Arabic/English name to Halan ISIN + fundamentals.

        Enforces the verified live Halan quirk: bare tickers (<=6 alphanumeric chars without '.')
        MUST query '<TICKER>.CA' first before falling back to raw query and company_name.
        """
        raw_q = str(query or "").strip()
        comp_q = str(company_name or "").strip()
        if not raw_q and not comp_q:
            return None

        if not force_refresh and raw_q:
            cached = self._find_in_symbol_cache(raw_q)
            if cached is not None:
                return cached

        if allow_network:
            candidates: list[str] = []
            if raw_q:
                q_up = raw_q.upper()
                is_isin = bool(_ISIN_RE.match(q_up))
                is_bare_ticker = bool(_BARE_TICKER_RE.match(raw_q)) and not is_isin
                if is_bare_ticker:
                    candidates.append(f"{q_up}.CA")
                    candidates.append(raw_q)
                else:
                    candidates.append(raw_q)
            if comp_q and comp_q not in candidates:
                candidates.append(comp_q)

            bare_target = raw_q.split(".")[0].strip().upper() if raw_q else ""
            q_upper = raw_q.upper()

            for cand in candidates:
                try:
                    resp = self.call_tool("search_symbols", {"query": cand})
                except HalanWafBackoffError:
                    raise
                except HalanLiveError:
                    # Fall through to seed map when offline or unauthenticated
                    break

                items = _extract_list(resp, ("items", "symbols", "results", "data"))
                valid = [it for it in items if isinstance(it, dict) and it.get("isin")]
                if not valid:
                    continue

                chosen: dict[str, Any] | None = None
                for it in valid:
                    r_code = str(it.get("reuters") or "").strip().upper()
                    it_isin = str(it.get("isin") or "").strip().upper()
                    if bare_target and (r_code == f"{bare_target}.CA" or r_code.split(".")[0] == bare_target):
                        chosen = it
                        break
                    if q_upper and it_isin == q_upper:
                        chosen = it
                        break
                if chosen is None:
                    chosen = valid[0]

                normalized = _normalize_symbol_record(chosen, fallback_query=raw_q)
                normalized["cached_at"] = round(float(self._clock()), 3)
                if normalized.get("symbol") and normalized.get("isin"):
                    with self._cache_lock:
                        cache = self._load_symbol_cache_locked()
                        cache[normalized["symbol"]] = dict(normalized)
                        self._persist_symbol_cache_locked()
                return normalized

        # Offline / fallback seed lookup
        if raw_q:
            seed = self._find_in_seed_map(raw_q)
            if seed is not None:
                return seed
        return None

    def get_stock_quotes(
        self,
        isins: list[str] | tuple[str, ...],
        *,
        allow_cache: bool = True,
    ) -> dict[str, dict[str, Any]]:
        """Fetch live quotes chunked to <=20 ISINs per call under the 30s WAF poll cadence guard."""
        cleaned: list[str] = []
        seen: set[str] = set()
        for raw_isin in isins or ():
            code = str(raw_isin or "").strip().upper()
            if code and code not in seen:
                seen.add(code)
                cleaned.append(code)
        if not cleaned:
            return {}

        now = float(self._clock())
        result: dict[str, dict[str, Any]] = {}
        missing: list[str] = []

        if allow_cache:
            with self._cache_lock:
                for code in cleaned:
                    entry = self._quote_cache.get(code)
                    if entry is not None and (now - entry[0]) < self.waf.min_quote_poll_seconds:
                        result[code] = dict(entry[1])
                    else:
                        missing.append(code)
            if not missing:
                return result
        else:
            missing = list(cleaned)

        self.waf.check_allowed("quotes")
        batch_size = self.waf.max_quotes_per_batch
        fetched_any = False

        for start in range(0, len(missing), batch_size):
            chunk = missing[start : start + batch_size]
            raw = self.call_tool("get_stock_quotes", {"isins": chunk})
            fetched_any = True
            items = _extract_list(raw, ("items", "quotes", "stocks", "data"))
            ts = float(self._clock())
            with self._cache_lock:
                for item in items:
                    if not isinstance(item, dict) or not item.get("isin"):
                        continue
                    norm = normalize_quote(item, fetched_at=ts)
                    code = norm["isin"]
                    self._quote_cache[code] = (ts, norm)
                    result[code] = dict(norm)

        if fetched_any:
            self.waf.record_request("quotes")

        return {code: result[code] for code in cleaned if code in result}

    def get_stock_quote(self, isin: str, *, allow_cache: bool = True) -> dict[str, Any] | None:
        """Convenience single-ISIN quote fetch."""
        code = str(isin or "").strip().upper()
        if not code:
            return None
        quotes = self.get_stock_quotes([code], allow_cache=allow_cache)
        return quotes.get(code)

    def get_order_book(self, isin: str, max_levels: int = 15) -> dict[str, Any]:
        """Fetch active L3 orders, filter strictly to market=='NOPL', and aggregate into L2 depth."""
        code = str(isin or "").strip().upper()
        if not code:
            raise ValueError("ISIN is required for get_order_book.")
        raw = self.call_tool("get_active_orders", {"isin": code})
        return normalize_order_book(code, raw, max_levels=max_levels)

    def get_intraday_tape(
        self,
        isin: str,
        page_size: int = 100,
        candle_minutes: int = 5,
    ) -> dict[str, Any]:
        """Fetch NOPL intraday trades, infer aggressor flow & VWAP, and build N-min OHLCV bars."""
        code = str(isin or "").strip().upper()
        if not code:
            raise ValueError("ISIN is required for get_intraday_tape.")
        size = max(1, min(500, int(page_size)))
        raw = self.call_tool("list_market_trades", {"isin": code, "pageSize": size})
        return normalize_intraday_tape(code, raw, candle_minutes=candle_minutes)

    def get_daily_history(
        self,
        isin: str,
        days: int = 90,
        *,
        force_refresh: bool = False,
    ) -> list[list[Any]]:
        """Fetch and cache (15 min memory + disk) daily OHLCV bars compatible with PriceChartWidget."""
        code = str(isin or "").strip().upper()
        if not code:
            raise ValueError("ISIN is required for get_daily_history.")
        span_days = max(1, min(1825, int(days)))
        cache_key = f"{code}:{span_days}"
        now = float(self._clock())

        if not force_refresh:
            with self._cache_lock:
                mem = self._daily_cache.get(cache_key)
                if mem is not None and (now - mem[0]) < DAILY_HISTORY_TTL_SECONDS:
                    return [list(b) for b in mem[1]]
                disk = self._load_daily_disk_cache_locked()
                entry = disk.get(cache_key)
                if isinstance(entry, dict):
                    fetched_at = _opt_float(entry.get("fetched_at"))
                    bars = entry.get("bars")
                    if (
                        fetched_at is not None
                        and (now - fetched_at) < DAILY_HISTORY_TTL_SECONDS
                        and isinstance(bars, list)
                    ):
                        self._daily_cache[cache_key] = (fetched_at, bars)
                        return [list(b) for b in bars]

        end_ms = int(now * 1000)
        start_ms = int((now - span_days * 86400.0) * 1000)
        raw = self.call_tool(
            "get_symbol_history",
            {"isin": code, "fromDate": start_ms, "toDate": end_ms},
        )
        bars = normalize_daily_history(raw)

        with self._cache_lock:
            self._daily_cache[cache_key] = (now, bars)
            disk = self._load_daily_disk_cache_locked()
            disk[cache_key] = {"fetched_at": now, "bars": bars}
            # Keep disk cache bounded to 80 most recent entries
            if len(disk) > 80:
                oldest_keys = sorted(
                    disk.keys(),
                    key=lambda k: float((disk.get(k) or {}).get("fetched_at") or 0.0),
                )[: len(disk) - 80]
                for old_k in oldest_keys:
                    disk.pop(old_k, None)
            self._save_daily_disk_cache_locked(disk)

        return [list(b) for b in bars]

    def get_index_snapshot(
        self,
        index_codes: tuple[str, ...] | list[str] = ("EGX30", "EGX70 EWI", "SHARIAH"),
        *,
        force_refresh: bool = False,
    ) -> list[dict[str, Any]]:
        """Fetch latest close and daily % change for EGX indices (5-min memory cache)."""
        codes = tuple(str(c).strip() for c in index_codes if str(c).strip())
        if not codes:
            return []

        now = float(self._clock())
        if not force_refresh:
            with self._cache_lock:
                cached = self._index_cache.get(codes)
                if cached is not None and (now - cached[0]) < INDEX_SNAPSHOT_TTL_SECONDS:
                    return [dict(item) for item in cached[1]]

        results: list[dict[str, Any]] = []
        for code in codes:
            try:
                raw = self.call_tool("list_index_history", {"indexCode": code, "pageSize": 2})
            except (HalanAuthError, HalanWafBackoffError):
                raise
            except HalanLiveError as exc:
                _LOG.info("Skipping unavailable index %s: %s", code, exc)
                continue

            items = _extract_list(raw, ("items", "history", "data"))
            parsed_rows: list[tuple[str, float, dict[str, Any]]] = []
            for row in items:
                if not isinstance(row, dict):
                    continue
                close_val = _opt_float(
                    row.get("closePrice")
                    if "closePrice" in row
                    else (row.get("close") if "close" in row else row.get("value"))
                )
                if close_val is None:
                    continue
                ymd = _parse_date_ymd(
                    row.get("tradeDate") or row.get("date") or row.get("timestamp")
                ) or ""
                parsed_rows.append((ymd, close_val, row))

            if not parsed_rows:
                continue

            # Order chronologically oldest -> newest when dates are present; otherwise reverse newest-first
            if all(r[0] for r in parsed_rows):
                parsed_rows.sort(key=lambda r: r[0])
            elif len(parsed_rows) >= 2:
                parsed_rows = list(reversed(parsed_rows))

            latest_date, latest_close, latest_raw = parsed_rows[-1]
            prior_close: float | None = parsed_rows[-2][1] if len(parsed_rows) >= 2 else None
            change: float | None = None
            change_pct: float | None = None

            if prior_close is not None and prior_close > 0:
                change = round(latest_close - prior_close, 4)
                change_pct = round((latest_close - prior_close) / prior_close * 100.0, 4)
            else:
                raw_chg = _opt_float(latest_raw.get("changePct") or latest_raw.get("changePercent"))
                if raw_chg is not None:
                    change_pct = round(raw_chg, 4)

            results.append(
                {
                    "code": code,
                    "indexCode": code,
                    "close": round(latest_close, 4),
                    "prior_close": round(prior_close, 4) if prior_close is not None else None,
                    "change": change,
                    "change_pct": change_pct,
                    "date": latest_date or None,
                }
            )

        with self._cache_lock:
            self._index_cache[codes] = (float(self._clock()), [dict(r) for r in results])
        return results

    def get_bulletins(
        self,
        isin: str | None = None,
        type_code: int = 0,
        page_size: int = 20,
    ) -> list[dict[str, Any]]:
        """Fetch and clean EGX official bulletins from Halan (HTML stripped, Arabic-safe fallback)."""
        args: dict[str, Any] = {
            "type": int(type_code),
            "pageSize": max(1, min(100, int(page_size))),
        }
        if isin and str(isin).strip():
            args["isin"] = str(isin).strip().upper()
        raw = self.call_tool("list_bulletins", args)
        items = _extract_list(raw, ("items", "bulletins", "data"))
        return [
            normalize_bulletin_item(it, kind="bulletin")
            for it in items
            if isinstance(it, dict)
        ]

    def get_news(
        self,
        isin: str | None = None,
        page_size: int = 20,
    ) -> list[dict[str, Any]]:
        """Fetch and clean EGX market news from Halan (HTML stripped, Arabic-safe fallback)."""
        args: dict[str, Any] = {"pageSize": max(1, min(100, int(page_size)))}
        if isin and str(isin).strip():
            args["isin"] = str(isin).strip().upper()
        raw = self.call_tool("list_news", args)
        items = _extract_list(raw, ("items", "news", "data"))
        return [
            normalize_bulletin_item(it, kind="news")
            for it in items
            if isinstance(it, dict)
        ]

    def get_t0_eligible_isins(
        self,
        *,
        force_refresh: bool = False,
        page_size: int = 100,
        page_delay_seconds: float = 0.25,
        categories: tuple[str, ...] = ("A", "B"),
    ) -> frozenset[str]:
        """Fetch and 24h-cache EGX Category A + B main-market T+0 reference ISINs with WAF paging."""
        now = float(self._clock())
        if not force_refresh:
            with self._cache_lock:
                if self._t0_cache is not None and (now - self._t0_cache[0]) < T0_CACHE_TTL_SECONDS:
                    return self._t0_cache[1]
            disk_path = self.t0_cache_path
            if disk_path.is_file():
                try:
                    data = json.loads(disk_path.read_text(encoding="utf-8"))
                    fetched_at = _opt_float((data or {}).get("fetched_at"))
                    raw_isins = (data or {}).get("isins")
                    if (
                        fetched_at is not None
                        and (now - fetched_at) < T0_CACHE_TTL_SECONDS
                        and isinstance(raw_isins, list)
                    ):
                        cached_set = frozenset(
                            str(x).strip().upper() for x in raw_isins if str(x).strip()
                        )
                        with self._cache_lock:
                            self._t0_cache = (fetched_at, cached_set)
                        return cached_set
                except Exception as exc:
                    _LOG.warning("Ignoring corrupt Halan T+0 cache: %s", exc)

        size = max(10, min(100, int(page_size)))
        collected: set[str] = set()
        max_pages = 10
        request_count = 0

        for category in categories:
            cat = str(category or "").strip().upper()
            if cat not in ("A", "B", "C", "D"):
                continue
            for page in range(1, max_pages + 1):
                if request_count > 0 and page_delay_seconds > 0:
                    self._sleep(float(page_delay_seconds))
                args: dict[str, Any] = {"category": cat, "pageSize": size}
                if page > 1:
                    args["pageNumber"] = page
                raw = self.call_tool("get_category_symbols", args)
                request_count += 1
                items = _extract_list(raw, ("symbols", "items", "data"))
                if not items:
                    break

                added_this_page = 0
                for item in items:
                    if isinstance(item, str):
                        code = item.strip().upper()
                        if len(code) == 12 and code not in collected:
                            collected.add(code)
                            added_this_page += 1
                        continue
                    if not isinstance(item, dict):
                        continue
                    market = str(item.get("marketCode") or item.get("market") or "").strip().upper()
                    if market and market != "NOPL":
                        continue
                    code = str(item.get("isin") or item.get("symbol") or "").strip().upper()
                    if code and code not in collected:
                        collected.add(code)
                        added_this_page += 1

                total_pages = _opt_int(raw.get("totalPages")) if isinstance(raw, dict) else None
                has_more = raw.get("hasMore") if isinstance(raw, dict) else None
                if added_this_page == 0:
                    break
                if total_pages is not None and page >= total_pages:
                    break
                if has_more is False:
                    break
                if len(items) < size:
                    break

        result_set = frozenset(collected)
        ts = float(self._clock())
        with self._cache_lock:
            self._t0_cache = (ts, result_set)
        try:
            _atomic_write_json(
                self.t0_cache_path,
                {
                    "fetched_at": ts,
                    "category": "A",
                    "isins": sorted(result_set),
                },
            )
        except OSError as exc:
            _LOG.warning("Failed to persist Halan T+0 cache: %s", exc)
        return result_set
