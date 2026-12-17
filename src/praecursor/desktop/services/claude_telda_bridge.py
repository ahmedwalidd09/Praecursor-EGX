"""Sanctioned Claude -> Telda Dual-Mode Execution Bridge and Local Blotter Store.

Mode A: Instant 1-click https://claude.ai/new?q=... deep-link + Telegram mobile mirror.
Mode B: Direct isolated `claude -p` CLI pipe using dedicated CLAUDE_CONFIG_DIR
        under app_data_dir() / "claude_profile" (NEVER touches ~/.claude/settings.json).

Strict invariants:
- Pure stdlib plus desktop settings helpers only.
- Human-in-the-loop, LIMIT orders only (never blind market orders).
- OTC stocks are unconditionally hard-blocked.
- Never bypasses Telda OAuth or modifies user Claude settings.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import json
import logging
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import threading
from typing import Any
from urllib.parse import quote_plus, urlparse
import uuid

from praecursor.desktop.services.settings import app_data_dir, redact_secrets

_LOG = logging.getLogger("praecursor.desktop.claude_telda_bridge")

CLAUDE_WEB_BASE = "https://claude.ai/new"
DEFAULT_MAX_ORDER_EGP = 20_000.0
MAX_DEEPLINK_PROMPT_CHARS = 3500

_ISIN_RE = re.compile(r"^[A-Z]{2}[A-Z0-9]{9}[0-9]$")
_ANTHROPIC_KEY_RE = re.compile(r"\bsk-ant-[A-Za-z0-9_-]{12,}\b")
_ORDER_REF_RE = re.compile(
    r"(?:telda[_\s-]*order[_\s-]*(?:ref|id|no|number)|order[_\s-]*(?:ref|id|number))\s*[:=#]\s*([A-Za-z0-9][A-Za-z0-9_-]{3,39})",
    re.IGNORECASE,
)


def _redact_text(text: str) -> str:
    cleaned = redact_secrets(text)
    return _ANTHROPIC_KEY_RE.sub("[REDACTED_ANTHROPIC_KEY]", cleaned)
_AUTH_ERROR_MARKERS = (
    "not logged in",
    "please run /login",
    "run `claude /login`",
    "claude /login",
    "authentication required",
    "invalid api key",
    "unauthorized",
    "oauth token",
    "login required",
)
_STRIPPED_ENV_KEYS = frozenset({"ANTHROPIC_BASE_URL", "ANTHROPIC_AUTH_TOKEN"})


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _finite_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) else None


def _normalize_symbol(raw: Any) -> str:
    text = str(raw or "").strip().upper()
    if "." in text:
        text = text.split(".", 1)[0].strip()
    return text


def _atomic_write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.tmp.{os.getpid()}.{threading.get_ident()}")
    text = json.dumps(payload, indent=2, ensure_ascii=False)
    try:
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)
    except Exception:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        raise


def _subprocess_creationflags() -> int:
    if sys.platform == "win32":
        return int(getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return 0


@dataclass
class TradeTicket:
    """Human-in-the-loop LIMIT order ticket prepared for Telda execution via Claude."""

    ticket_id: str = field(default_factory=lambda: f"tkt-{uuid.uuid4().hex[:10]}")
    created_at: str = field(default_factory=_utc_now_iso)
    symbol: str = ""
    isin: str = ""
    side: str = "BUY"
    order_type: str = "LIMIT"
    limit_price: float = 0.0
    quantity: int = 0
    estimated_value_egp: float = 0.0
    stop_price: float | None = None
    target_price: float | None = None
    net_target_pct: float = 3.5
    t0_eligible: bool = True
    is_otc: bool = False
    max_spread_pct: float = 0.60
    expires_at: str = ""
    rationale: str = ""
    broker: str = "Telda"
    status: str = "DRAFT"
    dispatch_mode: str = ""
    claude_response: str = ""
    telda_order_ref: str = ""

    def __post_init__(self) -> None:
        self.ticket_id = str(self.ticket_id or f"tkt-{uuid.uuid4().hex[:10]}").strip()
        self.created_at = str(self.created_at or _utc_now_iso()).strip()
        self.symbol = _normalize_symbol(self.symbol)
        self.isin = str(self.isin or "").strip().upper()
        self.side = str(self.side or "").strip().upper()
        self.order_type = str(self.order_type or "").strip().upper()
        self.broker = str(self.broker or "Telda").strip()
        self.status = str(self.status or "DRAFT").strip().upper()
        self.dispatch_mode = str(self.dispatch_mode or "").strip().upper()
        self.rationale = _redact_text(str(self.rationale or "").strip())
        self.claude_response = _redact_text(str(self.claude_response or "").strip())
        self.telda_order_ref = str(self.telda_order_ref or "").strip()

        lp = _finite_float(self.limit_price)
        est = _finite_float(self.estimated_value_egp)
        if (
            est is not None
            and est == 0.0
            and lp is not None
            and lp > 0
            and isinstance(self.quantity, int)
            and not isinstance(self.quantity, bool)
            and self.quantity > 0
        ):
            self.estimated_value_egp = round(lp * self.quantity, 2)

    def to_dict(self) -> dict[str, Any]:
        raw = asdict(self)
        cleaned: dict[str, Any] = {}
        for k, v in raw.items():
            if isinstance(v, float) and not math.isfinite(v):
                cleaned[k] = None
            else:
                cleaned[k] = v
        return cleaned

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "TradeTicket":
        known = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
        return cls(**known)


def _coerce_ticket(ticket: TradeTicket | Mapping[str, Any]) -> TradeTicket:
    if isinstance(ticket, TradeTicket):
        return ticket
    if isinstance(ticket, Mapping):
        return TradeTicket.from_dict(ticket)
    raise TypeError(f"Expected TradeTicket or mapping, got {type(ticket).__name__}")


def validate_ticket(
    ticket: TradeTicket | Mapping[str, Any],
    *,
    max_order_egp: float = DEFAULT_MAX_ORDER_EGP,
    market_open: bool = True,
    require_t0_for_scalp: bool = True,
    excluded_symbols: Iterable[str] | None = None,
) -> tuple[bool, list[str]]:
    """Validate strict safety, cap, LIMIT-only, T+0, user-excluded, and OTC-free ticket invariants."""
    tkt = _coerce_ticket(ticket)
    errors: list[str] = []

    if tkt.is_otc:
        errors.append("OTC_BLOCKED: OTC equities are strictly prohibited.")

    if excluded_symbols is None:
        from praecursor.desktop.services.intraday_scalp import USER_EXCLUDED_SYMBOLS

        excluded_set = USER_EXCLUDED_SYMBOLS
    else:
        excluded_set = {str(x).strip().upper().split(".")[0] for x in excluded_symbols if str(x).strip()}
    if tkt.symbol and tkt.symbol.strip().upper().split(".")[0] in excluded_set:
        errors.append(f"USER_EXCLUDED: {tkt.symbol} is on your excluded EGX stocks list.")

    if tkt.order_type != "LIMIT":
        errors.append("LIMIT_ONLY: Only LIMIT orders are permitted; market orders are forbidden.")

    if tkt.side not in ("BUY", "SELL"):
        errors.append("INVALID_SIDE: Order side must be BUY or SELL.")

    if not tkt.symbol:
        errors.append("MISSING_SYMBOL: Ticker symbol is required.")

    if not tkt.isin or len(tkt.isin) != 12 or not _ISIN_RE.match(tkt.isin):
        errors.append("INVALID_ISIN: Valid 12-character ISIN is required.")

    lp = _finite_float(tkt.limit_price)
    if lp is None or lp <= 0:
        errors.append("INVALID_LIMIT_PRICE: Limit price must be greater than zero.")

    qty_valid = isinstance(tkt.quantity, int) and not isinstance(tkt.quantity, bool) and tkt.quantity > 0
    if not qty_valid:
        errors.append("INVALID_QUANTITY: Quantity must be a positive integer.")

    cap = _finite_float(max_order_egp)
    if cap is None or cap <= 0:
        errors.append("INVALID_ORDER_CAP: max_order_egp must be positive.")

    est_val = _finite_float(tkt.estimated_value_egp)
    computed_val = (lp * tkt.quantity) if (lp is not None and lp > 0 and qty_valid) else None
    effective_val: float | None
    if est_val is not None and computed_val is not None:
        effective_val = max(est_val, computed_val)
    else:
        effective_val = est_val if est_val is not None else computed_val

    if effective_val is None or effective_val <= 0:
        errors.append("INVALID_ORDER_VALUE: Estimated order value must be greater than zero.")
    elif cap is not None and cap > 0 and effective_val > cap:
        errors.append(
            f"ORDER_CAP_EXCEEDED: Estimated value {effective_val:,.2f} EGP exceeds cap {cap:,.2f} EGP."
        )

    if not market_open:
        errors.append("MARKET_CLOSED: EGX market must be open for same-day T+0 scalp execution.")

    if require_t0_for_scalp and not tkt.t0_eligible:
        errors.append("NOT_T0_ELIGIBLE: Symbol is not confirmed EGX T+0 eligible.")

    return (len(errors) == 0), errors


def build_telda_claude_prompt(ticket: TradeTicket | Mapping[str, Any]) -> str:
    """Build a concise, strict LIMIT-only Telda MCP execution brief for Claude."""
    tkt = _coerce_ticket(ticket)
    if tkt.is_otc:
        raise ValueError("OTC_BLOCKED: Cannot generate Telda prompt for an OTC security.")
    if tkt.order_type != "LIMIT":
        raise ValueError("LIMIT_ONLY: Cannot generate Telda prompt for a non-LIMIT order.")

    est_val = tkt.estimated_value_egp or (tkt.limit_price * tkt.quantity)
    stop_txt = f"{tkt.stop_price:.2f} EGP" if tkt.stop_price is not None and tkt.stop_price > 0 else "N/A"
    target_txt = (
        f"{tkt.target_price:.2f} EGP (+{tkt.net_target_pct:.2f}% net)"
        if tkt.target_price is not None and tkt.target_price > 0
        else f"+{tkt.net_target_pct:.2f}% net"
    )
    expiry_txt = tkt.expires_at or "Current EGX session (Day / T+0)"
    rationale_txt = _redact_text(tkt.rationale or "Intraday T+0 scalp setup")

    lines = [
        f"Use your Telda MCP connector to prepare this EGX {tkt.side} LIMIT order (strictly LIMIT only; NEVER submit a market order).",
        "",
        "ORDER TICKET:",
        f"- Ticket ID: {tkt.ticket_id}",
        f"- Broker: {tkt.broker}",
        f"- Symbol / ISIN: {tkt.symbol} / {tkt.isin}",
        f"- Action: {tkt.side} LIMIT",
        f"- Quantity: {tkt.quantity} shares",
        f"- Limit Price: {tkt.limit_price:.4g} EGP (Est. Value: {est_val:,.2f} EGP)",
        f"- Target: {target_txt} | Stop: {stop_txt}",
        f"- Max Allowed Spread: {tkt.max_spread_pct:.2f}% | T+0 Eligible: {'YES' if tkt.t0_eligible else 'NO'} | OTC: NO",
        f"- Expiry: {expiry_txt}",
        f"- Rationale: {rationale_txt}",
        "",
        "REQUIRED PRE-FLIGHT CHECKS & EXECUTION RULES:",
        "1. Verify available Telda buying power (for BUY) or settled share units (for SELL) and confirm main-market T+0 eligibility (abort immediately if OTC or ineligible).",
        f"2. Check live EGX bid-ask spread and abort if spread exceeds {tkt.max_spread_pct:.2f}%.",
        "3. Stage/prepare ONLY this exact LIMIT order at the specified limit price and quantity. Never substitute a market order or widen the price.",
        "4. Report back: (a) buying power / settled units check, (b) live spread check, (c) staged/confirmation status, and (d) Telda order reference.",
    ]
    return "\n".join(lines)


def validate_claude_url(url: str) -> str:
    """Strictly allow only https://claude.ai/... URLs with no credentials or path traversal."""
    text = str(url or "").strip()
    if not text:
        raise ValueError("Claude URL must not be empty.")
    if any(ch in text for ch in ("\r", "\n", "\x00")):
        raise ValueError("Claude URL contains forbidden control characters.")
    parsed = urlparse(text)
    if parsed.scheme != "https":
        raise ValueError(f"Claude URL must use https scheme, got {parsed.scheme!r}.")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("Claude URL must not contain embedded credentials.")
    if parsed.netloc.lower() != "claude.ai":
        raise ValueError(f"Claude URL host must be exactly 'claude.ai', got {parsed.netloc!r}.")
    if ".." in parsed.path.split("/"):
        raise ValueError("Claude URL must not contain path traversal segments.")
    return text


def build_claude_deeplink(ticket: TradeTicket | Mapping[str, Any]) -> str:
    """Build a Mode A https://claude.ai/new?q=... deep-link safely capped for Windows ShellExecute."""
    prompt = build_telda_claude_prompt(ticket)
    if len(prompt) > MAX_DEEPLINK_PROMPT_CHARS:
        prompt = prompt[: MAX_DEEPLINK_PROMPT_CHARS - 3].rstrip() + "..."
    url = f"{CLAUDE_WEB_BASE}?q={quote_plus(prompt)}"
    return validate_claude_url(url)


def format_telegram_ticket(ticket: TradeTicket | Mapping[str, Any]) -> str:
    """Format a concise mobile mirror message for Telegram / clipboard copy."""
    tkt = _coerce_ticket(ticket)
    est_val = tkt.estimated_value_egp or (tkt.limit_price * tkt.quantity)
    stop_part = f"{tkt.stop_price:.2f}" if tkt.stop_price is not None and tkt.stop_price > 0 else "N/A"
    target_part = f"{tkt.target_price:.2f}" if tkt.target_price is not None and tkt.target_price > 0 else "N/A"
    lines = [
        f"[TELDA LIMIT TICKET] {tkt.side} {tkt.symbol} ({tkt.isin})",
        f"Qty: {tkt.quantity} @ {tkt.limit_price:.4g} EGP (~{est_val:,.0f} EGP)",
        f"Target: {target_part} (+{tkt.net_target_pct:.2f}% net) | Stop: {stop_part}",
        f"Spread Cap: <= {tkt.max_spread_pct:.2f}% | T+0: {'YES' if tkt.t0_eligible else 'NO'} | ID: {tkt.ticket_id}",
    ]
    if tkt.rationale:
        lines.append(f"Note: {_redact_text(tkt.rationale)[:180]}")
    lines.append("LIMIT ONLY via Telda — human confirmation required.")
    return "\n".join(lines)


def isolated_claude_config_dir() -> Path:
    """Return the dedicated Praecursor Claude CLI profile dir (never ~/.claude)."""
    profile = app_data_dir() / "claude_profile"
    profile.mkdir(parents=True, exist_ok=True)
    return profile


def build_isolated_claude_env(base_env: Mapping[str, str] | None = None) -> dict[str, str]:
    """Build an isolated subprocess env that never inherits Anthropic proxy overrides."""
    source = os.environ if base_env is None else base_env
    env: dict[str, str] = {}
    for key, value in source.items():
        if key.upper() in _STRIPPED_ENV_KEYS:
            continue
        env[key] = str(value)
    env["CLAUDE_CONFIG_DIR"] = str(isolated_claude_config_dir())
    env["ENABLE_CLAUDEAI_MCP_SERVERS"] = "true"
    return env


def find_claude_executable() -> str | None:
    """Locate Claude Code CLI preferring native claude.exe over Windows .cmd shims."""
    appdata = os.environ.get("APPDATA", "").strip()
    if appdata:
        npm_native = (
            Path(appdata)
            / "npm"
            / "node_modules"
            / "@anthropic-ai"
            / "claude-code"
            / "bin"
            / "claude.exe"
        )
        if npm_native.is_file():
            return str(npm_native)

    resolved = shutil.which("claude")
    if not resolved:
        return None

    resolved_path = Path(resolved)
    if resolved_path.suffix.lower() in (".cmd", ".bat"):
        sibling_exe = (
            resolved_path.parent
            / "node_modules"
            / "@anthropic-ai"
            / "claude-code"
            / "bin"
            / "claude.exe"
        )
        if sibling_exe.is_file():
            return str(sibling_exe)
    return str(resolved_path)


def build_login_command() -> str:
    """Return a copy-pasteable PowerShell command to log into the isolated Claude profile."""
    cfg_dir = str(isolated_claude_config_dir()).replace("'", "''")
    return (
        f"$env:CLAUDE_CONFIG_DIR='{cfg_dir}'; "
        "$env:ENABLE_CLAUDEAI_MCP_SERVERS='true'; "
        "Remove-Item Env:ANTHROPIC_BASE_URL, Env:ANTHROPIC_AUTH_TOKEN -ErrorAction SilentlyContinue; "
        "claude auth login --claudeai"
    )


def _normalize_mcp_servers(raw_servers: Any) -> list[dict[str, str]]:
    result: list[dict[str, str]] = []
    if not isinstance(raw_servers, list):
        return result
    for item in raw_servers:
        if isinstance(item, Mapping):
            name = str(item.get("name") or item.get("server") or "").strip()
            status = str(item.get("status") or "unknown").strip()
            if name:
                result.append({"name": name, "status": status})
        elif isinstance(item, str) and item.strip():
            result.append({"name": item.strip(), "status": "unknown"})
    return result


def _contains_auth_error(text: str) -> bool:
    lowered = str(text or "").lower()
    return any(marker in lowered for marker in _AUTH_ERROR_MARKERS)


def probe_claude_bridge(timeout_seconds: float = 18.0) -> dict[str, Any]:
    """Run a bounded read-only Claude CLI probe inside the isolated profile."""
    exe = find_claude_executable()
    if not exe:
        return {
            "cli_found": False,
            "executable": None,
            "logged_in": False,
            "mcp_servers": [],
            "telda_detected": False,
            "status": "CLI_NOT_FOUND",
            "message": "Claude Code CLI not found on PATH or in %APPDATA%\\npm.",
        }

    cmd = [
        exe,
        "-p",
        "Reply OK",
        "--setting-sources",
        "",
        "--max-turns",
        "1",
        "--output-format",
        "stream-json",
        "--verbose",
    ]
    env = build_isolated_claude_env()

    try:
        proc = subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            timeout=float(timeout_seconds),
            creationflags=_subprocess_creationflags(),
            check=False,
        )
    except subprocess.TimeoutExpired:
        return {
            "cli_found": True,
            "executable": exe,
            "logged_in": False,
            "mcp_servers": [],
            "telda_detected": False,
            "status": "TIMEOUT",
            "message": f"Claude CLI probe timed out after {timeout_seconds:.0f}s.",
        }
    except OSError as exc:
        return {
            "cli_found": True,
            "executable": exe,
            "logged_in": False,
            "mcp_servers": [],
            "telda_detected": False,
            "status": "ERROR",
            "message": _redact_text(f"Unable to invoke Claude CLI: {exc}"),
        }

    mcp_servers: list[dict[str, str]] = []
    seen_servers: set[str] = set()
    result_text = ""
    result_is_error = False
    saw_init = False

    for line in (proc.stdout or "").splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        try:
            event = json.loads(stripped)
        except json.JSONDecodeError:
            continue
        if not isinstance(event, Mapping):
            continue
        if event.get("type") == "system" and event.get("subtype") == "init":
            saw_init = True
        if "mcp_servers" in event:
            for srv in _normalize_mcp_servers(event.get("mcp_servers")):
                key = srv["name"].lower()
                if key not in seen_servers:
                    seen_servers.add(key)
                    mcp_servers.append(srv)
        if event.get("type") == "result":
            result_is_error = bool(event.get("is_error"))
            result_text = str(event.get("result") or event.get("error") or "")

    combined_diag = "\n".join(part for part in (result_text, proc.stderr or "", proc.stdout or "") if part)
    auth_failed = _contains_auth_error(combined_diag)

    telda_servers = [s for s in mcp_servers if "telda" in s["name"].lower()]
    telda_needs_auth = any(
        s["status"].lower() in ("needs-auth", "needs_auth", "unauthorized", "auth_required")
        for s in telda_servers
    )
    telda_detected = any(
        s["status"].lower() not in ("failed", "error", "disconnected", "needs-auth", "needs_auth", "unauthorized", "auth_required")
        for s in telda_servers
    )

    if auth_failed:
        logged_in = False
        status = "LOGIN_REQUIRED"
        message = "Isolated Claude profile is not signed in. Run the isolated login command."
    elif proc.returncode == 0 and not result_is_error:
        logged_in = True
        if telda_detected:
            status = "READY"
            message = "Isolated Claude CLI authenticated with Telda MCP connector detected."
        elif telda_needs_auth:
            status = "TELDA_AUTH_REQUIRED"
            message = "Claude CLI signed in, but the Telda MCP connector requires authorization on claude.ai."
        else:
            status = "NO_TELDA_MCP"
            message = "Claude CLI signed in, but Telda MCP connector was not detected in active servers."
    else:
        logged_in = False
        status = "LOGIN_REQUIRED" if (not saw_init and proc.returncode != 0) else "ERROR"
        err_snippet = _redact_text((result_text or proc.stderr or f"Exit code {proc.returncode}").strip())
        message = err_snippet[:240]

    return {
        "cli_found": True,
        "executable": exe,
        "logged_in": logged_in,
        "mcp_servers": mcp_servers,
        "telda_detected": telda_detected,
        "status": status,
        "message": _redact_text(message),
    }


def _extract_order_ref(text: str) -> str:
    match = _ORDER_REF_RE.search(text or "")
    return match.group(1).strip() if match else ""


def dispatch_ticket_via_cli(
    ticket: TradeTicket | Mapping[str, Any],
    *,
    max_order_egp: float = DEFAULT_MAX_ORDER_EGP,
    market_open: bool = True,
    require_t0_for_scalp: bool = True,
    timeout_seconds: float = 45.0,
) -> dict[str, Any]:
    """Validate and pipe a LIMIT ticket to Claude CLI inside the isolated profile."""
    tkt = _coerce_ticket(ticket)
    valid, errors = validate_ticket(
        tkt,
        max_order_egp=max_order_egp,
        market_open=market_open,
        require_t0_for_scalp=require_t0_for_scalp,
    )
    if not valid:
        tkt.status = "REJECTED"
        tkt.dispatch_mode = "CLI"
        tkt.claude_response = _redact_text("; ".join(errors))
        return {
            "ok": False,
            "status": "REJECTED",
            "errors": errors,
            "ticket": tkt.to_dict(),
            "response": tkt.claude_response,
            "telda_order_ref": "",
        }

    exe = find_claude_executable()
    if not exe:
        msg = "Claude Code CLI executable not found."
        tkt.status = "FAILED"
        tkt.dispatch_mode = "CLI"
        tkt.claude_response = msg
        return {
            "ok": False,
            "status": "CLI_NOT_FOUND",
            "errors": [msg],
            "ticket": tkt.to_dict(),
            "response": msg,
            "telda_order_ref": "",
        }

    prompt = build_telda_claude_prompt(tkt)
    cmd = [
        exe,
        "-p",
        prompt,
        "--setting-sources",
        "",
        "--output-format",
        "json",
        "--max-turns",
        "4",
    ]
    env = build_isolated_claude_env()

    try:
        proc = subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            timeout=float(timeout_seconds),
            creationflags=_subprocess_creationflags(),
            check=False,
        )
    except subprocess.TimeoutExpired:
        msg = f"Claude CLI dispatch timed out after {timeout_seconds:.0f}s."
        tkt.status = "TIMEOUT"
        tkt.dispatch_mode = "CLI"
        tkt.claude_response = msg
        return {
            "ok": False,
            "status": "TIMEOUT",
            "errors": [msg],
            "ticket": tkt.to_dict(),
            "response": msg,
            "telda_order_ref": "",
        }
    except OSError as exc:
        msg = _redact_text(f"Claude CLI launch failed: {exc}")
        tkt.status = "FAILED"
        tkt.dispatch_mode = "CLI"
        tkt.claude_response = msg
        return {
            "ok": False,
            "status": "FAILED",
            "errors": [msg],
            "ticket": tkt.to_dict(),
            "response": msg,
            "telda_order_ref": "",
        }

    raw_stdout = (proc.stdout or "").strip()
    raw_stderr = (proc.stderr or "").strip()
    is_error = False
    response_text = raw_stdout

    if raw_stdout:
        try:
            parsed = json.loads(raw_stdout)
            if isinstance(parsed, Mapping):
                is_error = bool(parsed.get("is_error"))
                if "result" in parsed and parsed["result"] is not None:
                    response_text = str(parsed["result"])
                elif "error" in parsed and parsed["error"] is not None:
                    response_text = str(parsed["error"])
        except json.JSONDecodeError:
            response_text = raw_stdout

    if not response_text and raw_stderr:
        response_text = raw_stderr

    redacted = _redact_text(response_text)
    order_ref = _extract_order_ref(redacted)

    tkt.dispatch_mode = "CLI"
    tkt.claude_response = redacted
    tkt.telda_order_ref = order_ref

    if proc.returncode != 0 or is_error or _contains_auth_error(redacted):
        tkt.status = "FAILED"
        err_msg = redacted or f"Claude CLI exited with status {proc.returncode}."
        return {
            "ok": False,
            "status": "FAILED",
            "errors": [err_msg],
            "ticket": tkt.to_dict(),
            "response": redacted,
            "telda_order_ref": order_ref,
        }

    tkt.status = "DISPATCHED"
    return {
        "ok": True,
        "status": "DISPATCHED",
        "errors": [],
        "ticket": tkt.to_dict(),
        "response": redacted,
        "telda_order_ref": order_ref,
    }


class LocalBlotterStore:
    """Atomic local storage for Telda trade tickets and manual/tracked positions."""

    def __init__(self, blotter_dir: Path | None = None) -> None:
        self._explicit_dir = Path(blotter_dir) if blotter_dir is not None else None
        self._lock = threading.RLock()

    @property
    def blotter_dir(self) -> Path:
        target = self._explicit_dir if self._explicit_dir is not None else (app_data_dir() / "blotter")
        target.mkdir(parents=True, exist_ok=True)
        return target

    @property
    def tickets_path(self) -> Path:
        return self.blotter_dir / "tickets.json"

    @property
    def positions_path(self) -> Path:
        return self.blotter_dir / "positions.json"

    def _load_list(self, path: Path, root_key: str) -> list[dict[str, Any]]:
        if not path.exists():
            return []
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, Mapping) and isinstance(data.get(root_key), list):
                items = data[root_key]
            elif isinstance(data, list):
                items = data
            else:
                raise ValueError(f"Unexpected root structure in {path.name}")
            return [dict(item) for item in items if isinstance(item, Mapping)]
        except Exception as exc:
            backup = path.with_suffix(".corrupt.json")
            try:
                os.replace(path, backup)
            except OSError:
                pass
            _LOG.warning("Recovered corrupt blotter file %s (%s); backup at %s", path.name, exc, backup)
            return []

    def _save_list(self, path: Path, root_key: str, items: list[dict[str, Any]]) -> None:
        _atomic_write_json(path, {"version": 1, root_key: items})

    def save_ticket(self, ticket: TradeTicket | Mapping[str, Any]) -> dict[str, Any]:
        tkt = _coerce_ticket(ticket)
        record = tkt.to_dict()
        with self._lock:
            items = self._load_list(self.tickets_path, "tickets")
            replaced = False
            for idx, existing in enumerate(items):
                if existing.get("ticket_id") == record["ticket_id"]:
                    items[idx] = record
                    replaced = True
                    break
            if not replaced:
                items.append(record)
            self._save_list(self.tickets_path, "tickets", items)
        return dict(record)

    def update_ticket(self, ticket_id: str, **updates: Any) -> dict[str, Any]:
        with self._lock:
            items = self._load_list(self.tickets_path, "tickets")
            for idx, existing in enumerate(items):
                if existing.get("ticket_id") == ticket_id:
                    merged = dict(existing)
                    for key, value in updates.items():
                        if key in TradeTicket.__dataclass_fields__:
                            if key in ("rationale", "claude_response") and isinstance(value, str):
                                merged[key] = _redact_text(value)
                            else:
                                merged[key] = value
                    normalized = TradeTicket.from_dict(merged).to_dict()
                    items[idx] = normalized
                    self._save_list(self.tickets_path, "tickets", items)
                    return dict(normalized)
        raise KeyError(f"Ticket not found: {ticket_id}")

    def list_tickets(
        self,
        *,
        status: str | None = None,
        symbol: str | None = None,
        limit: int | None = None,
    ) -> list[dict[str, Any]]:
        with self._lock:
            items = self._load_list(self.tickets_path, "tickets")
        norm_status = str(status).strip().upper() if status else None
        norm_symbol = _normalize_symbol(symbol) if symbol else None
        result: list[dict[str, Any]] = []
        for item in reversed(items):
            if norm_status and str(item.get("status") or "").strip().upper() != norm_status:
                continue
            if norm_symbol and _normalize_symbol(item.get("symbol")) != norm_symbol:
                continue
            result.append(dict(item))
        if limit is not None:
            result = result[: max(0, int(limit))]
        return result

    def add_position(
        self,
        symbol: str | Mapping[str, Any],
        isin: str = "",
        quantity: int = 0,
        avg_entry_price: float | None = None,
        *,
        entry_price: float | None = None,
        opened_at: str | None = None,
        stop_price: float | None = None,
        target_price: float | None = None,
        t0_eligible: bool = True,
        is_otc: bool = False,
        notes: str = "",
        ticket_id: str = "",
    ) -> dict[str, Any]:
        if isinstance(symbol, Mapping):
            payload = symbol
            sym = _normalize_symbol(payload.get("symbol"))
            isin_val = str(payload.get("isin") or isin).strip().upper()
            qty_raw = payload.get("quantity", payload.get("qty", quantity))
            price_raw = payload.get(
                "avg_entry_price",
                payload.get("entry_price", payload.get("price", avg_entry_price)),
            )
            opened_val = str(payload.get("opened_at") or opened_at or _utc_now_iso())
            stop_val = _finite_float(payload.get("stop_price", stop_price))
            target_val = _finite_float(payload.get("target_price", target_price))
            t0_val = bool(payload.get("t0_eligible", t0_eligible))
            otc_val = bool(payload.get("is_otc", is_otc))
            notes_val = str(payload.get("notes", notes) or "")
            ticket_val = str(payload.get("ticket_id", ticket_id) or "")
        else:
            sym = _normalize_symbol(symbol)
            isin_val = str(isin or "").strip().upper()
            qty_raw = quantity
            price_raw = avg_entry_price if avg_entry_price is not None else entry_price
            opened_val = str(opened_at or _utc_now_iso())
            stop_val = _finite_float(stop_price)
            target_val = _finite_float(target_price)
            t0_val = bool(t0_eligible)
            otc_val = bool(is_otc)
            notes_val = str(notes or "")
            ticket_val = str(ticket_id or "")

        if otc_val:
            raise ValueError("OTC_BLOCKED: OTC positions are strictly prohibited.")
        if not sym:
            raise ValueError("Position symbol is required.")
        if isinstance(qty_raw, bool) or not isinstance(qty_raw, int) or qty_raw <= 0:
            raise ValueError("Position quantity must be a positive integer.")
        px = _finite_float(price_raw)
        if px is None or px <= 0:
            raise ValueError("Position avg_entry_price must be greater than zero.")

        record: dict[str, Any] = {
            "position_id": f"pos-{uuid.uuid4().hex[:10]}",
            "symbol": sym,
            "isin": isin_val,
            "quantity": int(qty_raw),
            "avg_entry_price": round(px, 4),
            "entry_price": round(px, 4),
            "cost_basis_egp": round(px * int(qty_raw), 2),
            "stop_price": round(stop_val, 4) if stop_val is not None and stop_val > 0 else None,
            "target_price": round(target_val, 4) if target_val is not None and target_val > 0 else None,
            "t0_eligible": t0_val,
            "is_otc": False,
            "broker": "Telda",
            "status": "OPEN",
            "opened_at": opened_val,
            "closed_at": None,
            "exit_price": None,
            "realized_pnl_egp": 0.0,
            "realized_pnl_pct": None,
            "ticket_id": ticket_val,
            "notes": _redact_text(notes_val.strip()),
        }
        with self._lock:
            items = self._load_list(self.positions_path, "positions")
            items.append(record)
            self._save_list(self.positions_path, "positions", items)
        return dict(record)

    def close_position(
        self,
        position_id: str,
        exit_price: float,
        *,
        closed_at: str | None = None,
        fee_pct: float = 0.0,
        notes: str = "",
    ) -> dict[str, Any]:
        px = _finite_float(exit_price)
        if px is None or px <= 0:
            raise ValueError("exit_price must be a positive finite number.")
        fee = _finite_float(fee_pct)
        if fee is None or fee < 0:
            raise ValueError("fee_pct must be a non-negative finite number.")

        with self._lock:
            items = self._load_list(self.positions_path, "positions")
            for idx, pos in enumerate(items):
                if pos.get("position_id") == position_id:
                    if str(pos.get("status") or "").upper() == "CLOSED":
                        raise ValueError(f"Position already closed: {position_id}")
                    qty = int(pos["quantity"])
                    entry = float(pos["avg_entry_price"])
                    cost = entry * qty
                    gross_pnl = (px - entry) * qty
                    fee_egp = cost * (fee / 100.0) if fee > 0 else 0.0
                    realized_egp = gross_pnl - fee_egp
                    realized_pct = (realized_egp / cost) * 100.0 if cost > 0 else 0.0

                    updated = dict(pos)
                    updated["status"] = "CLOSED"
                    updated["exit_price"] = round(px, 4)
                    updated["closed_at"] = str(closed_at or _utc_now_iso())
                    updated["realized_pnl_egp"] = round(realized_egp, 2)
                    updated["realized_pnl_pct"] = round(realized_pct, 4)
                    if notes:
                        prev_notes = str(updated.get("notes") or "").strip()
                        clean_note = _redact_text(str(notes).strip())
                        updated["notes"] = f"{prev_notes} | {clean_note}".strip(" |")
                    items[idx] = updated
                    self._save_list(self.positions_path, "positions", items)
                    return dict(updated)
        raise KeyError(f"Position not found: {position_id}")

    def list_positions(
        self,
        *,
        include_closed: bool = True,
        status: str | None = None,
    ) -> list[dict[str, Any]]:
        with self._lock:
            items = self._load_list(self.positions_path, "positions")
        norm_status = str(status).strip().upper() if status else None
        result: list[dict[str, Any]] = []
        for pos in reversed(items):
            pos_status = str(pos.get("status") or "OPEN").strip().upper()
            if norm_status and pos_status != norm_status:
                continue
            if not include_closed and pos_status == "CLOSED":
                continue
            result.append(dict(pos))
        return result

    def compute_portfolio_pnl(
        self,
        quotes_by_isin: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Compute per-position and portfolio-wide cost, market value, unrealized & realized P&L."""
        quotes = quotes_by_isin if isinstance(quotes_by_isin, Mapping) else {}
        with self._lock:
            items = self._load_list(self.positions_path, "positions")

        enriched_rows: list[dict[str, Any]] = []
        total_cost = 0.0
        total_market_value = 0.0
        total_unrealized = 0.0
        total_realized = 0.0
        open_count = 0
        closed_count = 0

        for pos in reversed(items):
            row = dict(pos)
            status = str(pos.get("status") or "OPEN").strip().upper()
            qty = int(pos.get("quantity") or 0)
            entry = float(pos.get("avg_entry_price") or 0.0)
            cost = round(entry * qty, 2)
            isin = str(pos.get("isin") or "").strip().upper()
            sym = _normalize_symbol(pos.get("symbol"))

            if status == "OPEN":
                open_count += 1
                raw_quote = quotes.get(isin)
                if raw_quote is None and sym:
                    raw_quote = quotes.get(sym)

                live_px: float | None = None
                if isinstance(raw_quote, Mapping):
                    for key in ("lastTradePrice", "last_price", "last", "price"):
                        cand = _finite_float(raw_quote.get(key))
                        if cand is not None and cand > 0:
                            live_px = cand
                            break
                else:
                    cand = _finite_float(raw_quote)
                    if cand is not None and cand > 0:
                        live_px = cand

                if live_px is not None:
                    mkt_val = round(live_px * qty, 2)
                    unr_egp = round(mkt_val - cost, 2)
                    unr_pct = round((unr_egp / cost) * 100.0, 4) if cost > 0 else 0.0
                    quote_available = True
                else:
                    mkt_val = cost
                    unr_egp = 0.0
                    unr_pct = 0.0
                    quote_available = False

                total_cost += cost
                total_market_value += mkt_val
                total_unrealized += unr_egp

                row.update(
                    {
                        "entry_price": round(entry, 4),
                        "live_price": round(live_px, 4) if live_px is not None else None,
                        "last_price": round(live_px, 4) if live_px is not None else None,
                        "quote_available": quote_available,
                        "cost_egp": cost,
                        "market_value_egp": mkt_val,
                        "unrealized_egp": unr_egp,
                        "unrealized_pct": unr_pct,
                        "realized_egp": 0.0,
                    }
                )
            else:
                closed_count += 1
                real_egp = _finite_float(pos.get("realized_pnl_egp")) or 0.0
                total_realized += real_egp
                exit_px = _finite_float(pos.get("exit_price"))
                row.update(
                    {
                        "entry_price": round(entry, 4),
                        "live_price": round(exit_px, 4) if exit_px is not None else None,
                        "last_price": round(exit_px, 4) if exit_px is not None else None,
                        "quote_available": exit_px is not None,
                        "cost_egp": cost,
                        "market_value_egp": round(exit_px * qty, 2) if exit_px is not None else 0.0,
                        "unrealized_egp": 0.0,
                        "unrealized_pct": 0.0,
                        "realized_egp": round(real_egp, 2),
                    }
                )

            enriched_rows.append(row)

        total_unrealized_pct = (
            round((total_unrealized / total_cost) * 100.0, 4) if total_cost > 0 else 0.0
        )

        return {
            "positions": enriched_rows,
            "open_count": open_count,
            "closed_count": closed_count,
            "total_cost_egp": round(total_cost, 2),
            "total_market_value_egp": round(total_market_value, 2),
            "total_unrealized_egp": round(total_unrealized, 2),
            "total_unrealized_pct": total_unrealized_pct,
            "total_realized_egp": round(total_realized, 2),
            "total_pnl_egp": round(total_unrealized + total_realized, 2),
        }


__all__ = [
    "CLAUDE_WEB_BASE",
    "DEFAULT_MAX_ORDER_EGP",
    "MAX_DEEPLINK_PROMPT_CHARS",
    "LocalBlotterStore",
    "TradeTicket",
    "build_claude_deeplink",
    "build_isolated_claude_env",
    "build_login_command",
    "build_telda_claude_prompt",
    "dispatch_ticket_via_cli",
    "find_claude_executable",
    "format_telegram_ticket",
    "isolated_claude_config_dir",
    "probe_claude_bridge",
    "validate_claude_url",
    "validate_ticket",
]
