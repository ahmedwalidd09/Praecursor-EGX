"""Offline mocked tests for Halan Borsa DPAPI vault, OAuth PKCE + DCR, MCP HTTP/SSE, WAF guard, and normalizers."""

from __future__ import annotations

import base64
import hashlib
from http.client import HTTPConnection
import io
import json
import logging
import socket
import sys
import threading
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlparse
from urllib.request import Request

import pytest

from praecursor.desktop.services import halan_live as hl
from praecursor.desktop.services.halan_live import (
    ACTIVE_ORDERS_MAX_RESPONSE_BYTES,
    DEFAULT_MAX_RESPONSE_BYTES,
    HALAN_DPAPI_ENTROPY,
    HALAN_MCP_URL,
    HALAN_OAUTH_METADATA_URL,
    HALAN_OAUTH_REGISTER_URL,
    MAX_QUOTES_PER_BATCH,
    MIN_QUOTE_POLL_SECONDS,
    HalanAuthError,
    HalanLiveClient,
    HalanLiveError,
    HalanRateLimitError,
    HalanTokenVault,
    HalanToolError,
    HalanWafBackoffError,
    WafRateGuard,
    _HalanRedirectHandler,
    clean_halan_html,
    is_symbol_otc,
    normalize_bulletin_item,
    normalize_daily_history,
    normalize_intraday_tape,
    normalize_market_activity,
    normalize_order_book,
    normalize_quote,
    parse_mcp_payload,
    validate_halan_url,
)
from praecursor.desktop.services.scan_launcher import dpapi_unprotect
from praecursor.desktop.services.settings import configure_logging, read_log_tail


class _FakeClock:
    def __init__(self, start: float = 1_760_000_000.0) -> None:
        self.now = float(start)

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += float(seconds)


class _FakeHttpResp:
    def __init__(
        self,
        status: int = 200,
        body: bytes | str | dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.status = status
        self.headers = dict(headers or {})
        if body is None:
            self._body = b""
        elif isinstance(body, bytes):
            self._body = body
        elif isinstance(body, str):
            self._body = body.encode("utf-8")
        else:
            self._body = json.dumps(body).encode("utf-8")
            self.headers.setdefault("Content-Type", "application/json")
        self._pos = 0

    def read(self, n: int = -1) -> bytes:
        if n is None or n < 0:
            chunk = self._body[self._pos :]
            self._pos = len(self._body)
            return chunk
        chunk = self._body[self._pos : self._pos + n]
        self._pos += len(chunk)
        return chunk

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


def _http_error(url: str, code: int, body: bytes = b"") -> HTTPError:
    return HTTPError(url, code, f"HTTP {code}", hdrs={}, fp=io.BytesIO(body))


def _mcp_tool_json_resp(
    rpc_id: int,
    payload: Any,
    *,
    structured: bool = False,
    sse: bool = False,
    session_id: str | None = None,
) -> _FakeHttpResp:
    if structured:
        result: dict[str, Any] = {"structuredContent": payload}
    else:
        text = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)
        result = {"content": [{"type": "text", "text": text}]}
    rpc = {"jsonrpc": "2.0", "id": rpc_id, "result": result}
    headers: dict[str, str] = {}
    if session_id:
        headers["Mcp-Session-Id"] = session_id
    if sse:
        headers["Content-Type"] = "text/event-stream"
        raw = (
            ": keep-alive\n\n"
            'event: message\ndata: {"jsonrpc":"2.0","method":"notifications/progress","params":{"progress":1}}\n\n'
            f"event: message\ndata: {json.dumps(rpc, ensure_ascii=False)}\n\n"
        )
        return _FakeHttpResp(200, raw, headers=headers)
    headers["Content-Type"] = "application/json"
    return _FakeHttpResp(200, rpc, headers=headers)


def _seed_valid_tokens(client: HalanLiveClient, clock: _FakeClock, *, ttl: float = 3600.0) -> None:
    client.save_tokens(
        {
            "client_id": "dcr-client-001",
            "access_token": "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJ0ZXN0In0.sig_valid_token_abc123",
            "refresh_token": "rt_secret_refresh_token_xyz987",
            "expires_at": clock() + ttl,
            "token_endpoint": "https://api-redirect.halan.io/ai/brokerage-mcp/oauth/token",
            "authorization_endpoint": "https://api-redirect.halan.io/ai/brokerage-mcp/oauth/authorize",
            "registration_endpoint": HALAN_OAUTH_REGISTER_URL,
            "scope": "brokerage:read",
        }
    )


# ---------------------------------------------------------------------------
# 1. DPAPI Token Vault & Secret Redaction Tests
# ---------------------------------------------------------------------------


@pytest.mark.skipif(sys.platform != "win32", reason="Windows DPAPI test")
def test_dpapi_token_vault_roundtrip_entropy_isolation_and_no_secret_leak(isolated_env):
    clock = _FakeClock()
    vault = HalanTokenVault(clock=clock)
    assert vault.path == isolated_env / "settings" / "halan_oauth.bin"
    assert vault.has_tokens() is False
    assert vault.token_status()["status"] == "MISSING"

    secret_access = "eyJhbGciOiJSUzI1NiJ9.eyJ1c2VyIjoiaGFsYW4ifQ.SUPER_SECRET_ACCESS_999"
    secret_refresh = "rt_live_refresh_SECRET_777888999"
    vault.save_tokens(
        {
            "client_id": "halan-pub-client-42",
            "access_token": secret_access,
            "refresh_token": secret_refresh,
            "expires_at": clock() + 1800.0,
            "token_endpoint": "https://api-redirect.halan.io/ai/brokerage-mcp/oauth/token",
            "authorization_endpoint": "https://api-redirect.halan.io/ai/brokerage-mcp/oauth/authorize",
            "registration_endpoint": HALAN_OAUTH_REGISTER_URL,
            "scope": "read:market",
        }
    )
    assert vault.has_tokens() is True

    # Encrypted on disk — plaintext secrets must never appear
    raw = vault.path.read_bytes()
    assert secret_access.encode("utf-8") not in raw
    assert secret_refresh.encode("utf-8") not in raw
    with pytest.raises(Exception):
        json.loads(raw.decode("utf-8"))

    # Cross-entropy isolation: GitHub PAT default entropy MUST fail to decrypt Halan vault
    with pytest.raises(OSError):
        dpapi_unprotect(raw)

    # Dedicated Halan entropy decrypts cleanly
    loaded = vault.load_tokens()
    assert loaded is not None
    assert loaded["client_id"] == "halan-pub-client-42"
    assert loaded["access_token"] == secret_access
    assert loaded["refresh_token"] == secret_refresh
    assert loaded["scope"] == "read:market"

    # token_status() never exposes secrets
    st = vault.token_status()
    assert st["connected"] is True
    assert st["status"] == "VALID"
    assert st["has_refresh_token"] is True
    assert secret_access not in json.dumps(st)
    assert secret_refresh not in json.dumps(st)

    # Expired with refresh token -> EXPIRED_REFRESHABLE
    clock.advance(1750.0)  # within 60s expiry window
    st_exp = vault.token_status()
    assert st_exp["status"] == "EXPIRED_REFRESHABLE"
    assert st_exp["connected"] is True

    # Redaction in logs & errors
    configure_logging()
    logging.getLogger("praecursor.desktop.halan_live").info(
        'Auth error Authorization: Bearer %s {"refresh_token":"%s"}',
        secret_access,
        secret_refresh,
    )
    tail = read_log_tail(20)
    assert secret_access not in tail
    assert secret_refresh not in tail

    err = HalanLiveError(
        f'failed token={secret_refresh} body={{"access_token":"{secret_access}"}}'
    )
    assert secret_access not in str(err)
    assert secret_refresh not in str(err)

    # Tampered off-host endpoint rejected on save
    with pytest.raises(ValueError):
        vault.save_tokens(
            {
                "access_token": "abc",
                "token_endpoint": "https://evil.example/oauth/token",
            }
        )

    vault.clear_tokens()
    assert vault.has_tokens() is False
    assert vault.load_tokens() is None


# ---------------------------------------------------------------------------
# 2. Strict URL Allowlist & Custom Redirect Handler
# ---------------------------------------------------------------------------


def test_validate_halan_url_allowlist_and_redirect_blocking():
    assert validate_halan_url(HALAN_MCP_URL) == HALAN_MCP_URL
    assert validate_halan_url(HALAN_OAUTH_METADATA_URL) == HALAN_OAUTH_METADATA_URL
    assert validate_halan_url(HALAN_OAUTH_REGISTER_URL) == HALAN_OAUTH_REGISTER_URL

    for bad in (
        "",
        None,
        "http://api-redirect.halan.io/ai/brokerage-mcp",
        "https://evil.example/ai/brokerage-mcp",
        "https://api-redirect.halan.io.evil.com/ai/brokerage-mcp",
        "https://api-redirect.halan.io:8443/ai/brokerage-mcp",
        "https://user:pass@api-redirect.halan.io/ai/brokerage-mcp",
        "https://api-redirect.halan.io/ai/../secret",
        "https://api-redirect.halan.io/ai/brokerage-mcp\nX-Injected: 1",
        "https://api-redirect.halan.io\\ai\\brokerage-mcp",
    ):
        with pytest.raises(ValueError):
            validate_halan_url(bad)  # type: ignore[arg-type]

    handler = _HalanRedirectHandler()
    orig_req = Request(HALAN_MCP_URL, method="GET")

    # Off-host redirect blocked
    with pytest.raises(URLError):
        handler.redirect_request(orig_req, None, 302, "Found", {}, "https://evil.example/phish")

    # HTTP downgrade blocked
    with pytest.raises(URLError):
        handler.redirect_request(
            orig_req, None, 302, "Found", {}, "http://api-redirect.halan.io/ai/brokerage-mcp"
        )

    # Same-host HTTPS redirect permitted
    same_host = handler.redirect_request(
        orig_req, None, 302, "Found", {}, "https://api-redirect.halan.io/ai/brokerage-mcp/v2"
    )
    assert same_host is not None
    assert same_host.full_url == "https://api-redirect.halan.io/ai/brokerage-mcp/v2"


# ---------------------------------------------------------------------------
# 3. OAuth 2.0 PKCE (S256) + DCR + Transient Loopback Server + Auto-Refresh
# ---------------------------------------------------------------------------


@pytest.mark.skipif(sys.platform != "win32", reason="Windows DPAPI OAuth flow test")
def test_oauth_pkce_dcr_loopback_lifecycle_and_socket_cleanup(isolated_env):
    clock = _FakeClock(1_760_000_000.0)
    captured_dcr: dict[str, Any] = {}
    captured_token_form: dict[str, list[str]] = {}
    captured_auth_params: dict[str, list[str]] = {}
    callback_port_holder: list[int] = []

    def fake_opener(req: Request, timeout: float):
        url = req.full_url
        if url == HALAN_OAUTH_METADATA_URL:
            return _FakeHttpResp(
                200,
                {
                    "authorization_endpoint": "https://api-redirect.halan.io/ai/brokerage-mcp/oauth/authorize",
                    "token_endpoint": "https://api-redirect.halan.io/ai/brokerage-mcp/oauth/token",
                    "registration_endpoint": HALAN_OAUTH_REGISTER_URL,
                    "scopes_supported": ["brokerage:read"],
                },
            )
        if url == HALAN_OAUTH_REGISTER_URL:
            captured_dcr.update(json.loads(req.data.decode("utf-8")))
            return _FakeHttpResp(201, {"client_id": "halan-dcr-client-99"})
        if url == "https://api-redirect.halan.io/ai/brokerage-mcp/oauth/token":
            form = parse_qs(req.data.decode("utf-8"))
            captured_token_form.update(form)
            return _FakeHttpResp(
                200,
                {
                    "access_token": "eyJhalan.access.token_live_111",
                    "refresh_token": "rt_halan_live_222",
                    "expires_in": 3600,
                    "scope": "brokerage:read",
                },
            )
        raise AssertionError(f"Unexpected HTTP call: {url}")

    def fake_browser(auth_url: str) -> bool:
        parsed = urlparse(auth_url)
        params = parse_qs(parsed.query)
        captured_auth_params.update(params)
        redirect_uri = params["redirect_uri"][0]
        rp = urlparse(redirect_uri)
        assert rp.hostname == "localhost"
        assert rp.path == "/oauth/callback"
        assert rp.port is not None
        callback_port_holder.append(rp.port)

        # Simulate browser requesting /favicon.ico first (must return 404 and keep waiting!)
        conn1 = HTTPConnection("127.0.0.1", rp.port, timeout=2.0)
        try:
            conn1.request("GET", "/favicon.ico")
            fav_resp = conn1.getresponse()
            assert fav_resp.status == 404
            fav_resp.read()
        finally:
            conn1.close()

        # Now deliver real OAuth callback
        state = params["state"][0]
        conn2 = HTTPConnection("127.0.0.1", rp.port, timeout=2.0)
        try:
            conn2.request("GET", f"/oauth/callback?code=auth_code_xyz&state={state}")
            cb_resp = conn2.getresponse()
            assert cb_resp.status == 200
            html_body = cb_resp.read().decode("utf-8")
            assert "HALAN LINK RECEIVED" in html_body
        finally:
            conn2.close()
        return True

    client = HalanLiveClient(http_opener=fake_opener, clock=clock)
    res = client.start_oauth_login(
        timeout_seconds=10.0,
        open_browser=True,
        browser_opener=fake_browser,
    )
    assert res["ok"] is True
    assert res["status"] == "CONNECTED"
    assert client.has_tokens() is True

    # Verify DCR public client payload
    assert captured_dcr["token_endpoint_auth_method"] == "none"
    assert captured_dcr["grant_types"] == ["authorization_code", "refresh_token"]
    assert captured_dcr["response_types"] == ["code"]
    assert len(captured_dcr["redirect_uris"]) == 1

    # Verify PKCE S256 math matches exactly between authorize & token exchange
    assert captured_auth_params["code_challenge_method"] == ["S256"]
    verifier = captured_token_form["code_verifier"][0]
    expected_challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest())
        .rstrip(b"=")
        .decode("ascii")
    )
    assert captured_auth_params["code_challenge"][0] == expected_challenge
    assert captured_token_form["grant_type"] == ["authorization_code"]
    assert captured_token_form["code"] == ["auth_code_xyz"]
    assert captured_token_form["client_id"] == ["halan-dcr-client-99"]

    # Verify transient loopback server was CLOSED in finally:
    port = callback_port_holder[0]
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(0.5)
        assert probe.connect_ex(("127.0.0.1", port)) != 0


def test_oauth_state_mismatch_cancel_and_timeout_close_server(isolated_env):
    clock = _FakeClock()

    def meta_and_dcr(req: Request, timeout: float):
        if req.full_url == HALAN_OAUTH_METADATA_URL:
            return _FakeHttpResp(
                200,
                {
                    "authorization_endpoint": "https://api-redirect.halan.io/ai/brokerage-mcp/oauth/authorize",
                    "token_endpoint": "https://api-redirect.halan.io/ai/brokerage-mcp/oauth/token",
                    "registration_endpoint": HALAN_OAUTH_REGISTER_URL,
                },
            )
        if req.full_url == HALAN_OAUTH_REGISTER_URL:
            return _FakeHttpResp(201, {"client_id": "client-csrf-test"})
        raise AssertionError(f"Token endpoint must NOT be called on state mismatch: {req.full_url}")

    # 1) State mismatch
    ports: list[int] = []

    def bad_state_browser(auth_url: str) -> bool:
        rp = urlparse(parse_qs(urlparse(auth_url).query)["redirect_uri"][0])
        ports.append(int(rp.port or 0))
        conn = HTTPConnection("127.0.0.1", int(rp.port or 0), timeout=2.0)
        try:
            conn.request("GET", "/oauth/callback?code=abc&state=WRONG_STATE")
            r = conn.getresponse()
            assert r.status == 200
            r.read()
        finally:
            conn.close()
        return True

    client = HalanLiveClient(http_opener=meta_and_dcr, clock=clock)
    res = client.start_oauth_login(timeout_seconds=5.0, browser_opener=bad_state_browser)
    assert res["ok"] is False
    assert res["status"] == "ERROR"
    assert "state mismatch" in (res["error"] or "").lower()
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        assert s.connect_ex(("127.0.0.1", ports[-1])) != 0

    # 2) Cancel event closes server cleanly
    cancel_ev = threading.Event()

    def cancel_browser(auth_url: str) -> bool:
        rp = urlparse(parse_qs(urlparse(auth_url).query)["redirect_uri"][0])
        ports.append(int(rp.port or 0))
        cancel_ev.set()
        return True

    res_cancel = client.start_oauth_login(
        timeout_seconds=10.0, cancel_event=cancel_ev, browser_opener=cancel_browser
    )
    assert res_cancel["ok"] is False
    assert res_cancel["status"] == "CANCELLED"
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        assert s.connect_ex(("127.0.0.1", ports[-1])) != 0

    # 3) Timeout closes server cleanly
    def noop_browser(auth_url: str) -> bool:
        rp = urlparse(parse_qs(urlparse(auth_url).query)["redirect_uri"][0])
        ports.append(int(rp.port or 0))
        return True

    res_timeout = client.start_oauth_login(timeout_seconds=0.25, browser_opener=noop_browser)
    assert res_timeout["ok"] is False
    assert res_timeout["status"] == "TIMEOUT"
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        assert s.connect_ex(("127.0.0.1", ports[-1])) != 0


@pytest.mark.skipif(sys.platform != "win32", reason="Windows DPAPI refresh concurrency test")
def test_auto_refresh_thread_safe_single_flight(isolated_env):
    clock = _FakeClock(1_760_000_000.0)
    refresh_calls = 0
    refresh_lock = threading.Lock()

    def fake_opener(req: Request, timeout: float):
        nonlocal refresh_calls
        assert req.full_url == "https://api-redirect.halan.io/ai/brokerage-mcp/oauth/token"
        form = parse_qs(req.data.decode("utf-8"))
        assert form["grant_type"] == ["refresh_token"]
        with refresh_lock:
            refresh_calls += 1
        return _FakeHttpResp(
            200,
            {
                "access_token": f"refreshed_token_{refresh_calls}",
                "refresh_token": "rt_rotated_999",
                "expires_in": 3600,
            },
        )

    client = HalanLiveClient(http_opener=fake_opener, clock=clock)
    _seed_valid_tokens(client, clock, ttl=30.0)  # <= 60s before expiry -> triggers refresh

    tokens_got: list[str] = []
    barrier = threading.Barrier(5)

    def worker():
        barrier.wait()
        tokens_got.append(client.ensure_valid_access_token())

    threads = [threading.Thread(target=worker) for _ in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=5.0)

    assert refresh_calls == 1
    assert tokens_got == ["refreshed_token_1"] * 5
    stored = client.load_tokens()
    assert stored is not None
    assert stored["refresh_token"] == "rt_rotated_999"


# ---------------------------------------------------------------------------
# 4. MCP Streamable HTTP Transport: Init, SSE/JSON, Caps, 401 Retry
# ---------------------------------------------------------------------------


@pytest.mark.skipif(sys.platform != "win32", reason="Windows DPAPI MCP transport test")
def test_mcp_streamable_http_init_session_sse_json_structured_and_401_retry(isolated_env):
    clock = _FakeClock()
    seen_requests: list[dict[str, Any]] = []
    force_one_401 = {"armed": False}

    def fake_opener(req: Request, timeout: float):
        url = req.full_url
        if url.endswith("/oauth/token"):
            return _FakeHttpResp(
                200,
                {
                    "access_token": "refreshed_after_401",
                    "refresh_token": "rt_after_401",
                    "expires_in": 3600,
                },
            )
        assert url == HALAN_MCP_URL
        body = json.loads(req.data.decode("utf-8"))
        seen_requests.append(
            {
                "method": body.get("method"),
                "tool": (body.get("params") or {}).get("name"),
                "auth": req.get_header("Authorization"),
                "accept": req.get_header("Accept"),
                "session_id": req.get_header("Mcp-session-id"),
            }
        )
        if force_one_401["armed"]:
            force_one_401["armed"] = False
            raise _http_error(url, 401)

        method = body.get("method")
        if method == "initialize":
            return _FakeHttpResp(
                200,
                {"jsonrpc": "2.0", "id": body["id"], "result": {"protocolVersion": "2025-03-26"}},
                headers={"Content-Type": "application/json", "Mcp-Session-Id": "sess-xyz-77"},
            )
        if method == "notifications/initialized":
            return _FakeHttpResp(202, b"")
        if method == "tools/call":
            tool_name = body["params"]["name"]
            if tool_name == "is_market_open":
                return _mcp_tool_json_resp(
                    body["id"],
                    {"isOpen": True, "timestamp": 1760000100, "willCloseAt": 1760010000},
                    sse=True,
                )
            if tool_name == "structured_demo":
                return _mcp_tool_json_resp(body["id"], {"ok": True, "source": "structured"}, structured=True)
            if tool_name == "tool_err":
                return _FakeHttpResp(
                    200,
                    {
                        "jsonrpc": "2.0",
                        "id": body["id"],
                        "result": {"isError": True, "content": [{"type": "text", "text": "Bad ISIN"}]},
                    },
                )
        raise AssertionError(f"Unhandled MCP payload: {body}")

    client = HalanLiveClient(http_opener=fake_opener, clock=clock)
    _seed_valid_tokens(client, clock)

    # First call auto-initializes session and parses SSE response
    open_state = client.is_market_open()
    assert open_state["isOpen"] is True
    assert open_state["willCloseAt"] == 1760010000
    assert [r["method"] for r in seen_requests] == ["initialize", "notifications/initialized", "tools/call"]
    assert seen_requests[0]["accept"] == "application/json, text/event-stream"
    assert seen_requests[1]["session_id"] == "sess-xyz-77"
    assert seen_requests[2]["session_id"] == "sess-xyz-77"

    # Second call reuses existing session without re-initializing; extracts structuredContent
    structured = client.call_tool("structured_demo", {})
    assert structured == {"ok": True, "source": "structured"}
    assert len(seen_requests) == 4

    # 401 triggers single token refresh + re-init + retry
    force_one_401["armed"] = True
    open_state_2 = client.is_market_open()
    assert open_state_2["isOpen"] is True
    assert seen_requests[-1]["auth"] == "Bearer refreshed_after_401"

    # Tool error raises HalanToolError
    with pytest.raises(HalanToolError):
        client.call_tool("tool_err", {})


@pytest.mark.skipif(sys.platform != "win32", reason="Windows DPAPI bounded cap test")
def test_mcp_bounded_response_caps(isolated_env):
    clock = _FakeClock()

    def make_client(payload_size: int):
        big_pad = "x" * payload_size

        def fake_opener(req: Request, timeout: float):
            body = json.loads(req.data.decode("utf-8"))
            if body.get("method") == "initialize":
                return _FakeHttpResp(200, {"jsonrpc": "2.0", "id": body["id"], "result": {}})
            if body.get("method") == "notifications/initialized":
                return _FakeHttpResp(202, b"")
            return _mcp_tool_json_resp(body["id"], {"bids": [], "asks": [], "pad": big_pad})

        c = HalanLiveClient(http_opener=fake_opener, clock=clock)
        _seed_valid_tokens(c, clock)
        return c

    # 600KB is ALLOWED for get_active_orders (<= 2,000,000 bytes)
    c_ok = make_client(600_000)
    book = c_ok.get_order_book("EGS60121C018")
    assert book["bids"] == []

    # 600KB is REJECTED for regular tools (<= 512,000 bytes)
    c_rej = make_client(600_000)
    with pytest.raises(HalanLiveError, match="bounded cap"):
        c_rej.call_tool("get_stock_quotes", {"isins": ["EGS60121C018"]})

    # > 2,000,000 bytes is REJECTED even for get_active_orders
    c_too_big = make_client(ACTIVE_ORDERS_MAX_RESPONSE_BYTES + 10_000)
    with pytest.raises(HalanLiveError, match="bounded cap"):
        c_too_big.get_order_book("EGS60121C018")


# ---------------------------------------------------------------------------
# 5. WAF-Safe Rate Limiter & Exponential Backoff Circuit Breaker
# ---------------------------------------------------------------------------


@pytest.mark.skipif(sys.platform != "win32", reason="Windows DPAPI WAF guard test")
def test_waf_rate_guard_exponential_backoff_and_html_block_detection(isolated_env):
    clock = _FakeClock(1_760_000_000.0)
    guard = WafRateGuard(clock=clock)
    assert guard.status == "OK"

    # Escalating schedule: 60s -> 180s -> 300s -> capped at 300s
    d1 = guard.record_waf_block("HTTP 429", status_code=429)
    assert d1 == 60.0
    assert guard.status == "BACKOFF"
    assert guard.backoff_until == pytest.approx(clock() + 60.0)

    with pytest.raises(HalanWafBackoffError) as exc1:
        guard.check_allowed()
    assert exc1.value.retry_after == pytest.approx(60.0)

    # Advance past first backoff -> recovers to OK, next block escalates to 180s
    clock.advance(61.0)
    assert guard.status == "OK"
    d2 = guard.record_waf_block("HTTP 403", status_code=403)
    assert d2 == 180.0
    clock.advance(181.0)

    d3 = guard.record_waf_block("HTTP 503", status_code=503)
    assert d3 == 300.0
    clock.advance(301.0)

    d4 = guard.record_waf_block("HTTP 429 again", status_code=429)
    assert d4 == 300.0
    clock.advance(301.0)

    # A clean success resets escalation back to 60s
    guard.record_success()
    assert guard.record_waf_block("fresh block") == 60.0

    # Verify non-JSON WAF HTML response triggers BACKOFF inside HalanLiveClient
    def html_waf_opener(req: Request, timeout: float):
        body = json.loads(req.data.decode("utf-8"))
        if body.get("method") == "initialize":
            return _FakeHttpResp(
                200,
                "<!DOCTYPE html><html><title>Access Denied</title><body>Cloudflare WAF</body></html>",
                headers={"Content-Type": "text/html"},
            )
        raise AssertionError("Should not proceed past HTML WAF block")

    client = HalanLiveClient(http_opener=html_waf_opener, clock=clock)
    _seed_valid_tokens(client, clock)
    with pytest.raises(HalanWafBackoffError):
        client.is_market_open()
    assert client.waf.status == "BACKOFF"
    assert client.waf.backoff_until is not None
    assert "HTML" in (client.waf.last_error or "")


# ---------------------------------------------------------------------------
# 6. Verified Live Halan Tool Methods & Exact Schema Normalization
# ---------------------------------------------------------------------------


@pytest.mark.skipif(sys.platform != "win32", reason="Windows DPAPI symbol resolution test")
def test_resolve_symbol_ca_quirk_fallback_disk_cache_and_offline_seed(isolated_env):
    clock = _FakeClock()
    search_queries: list[str] = []

    def fake_opener(req: Request, timeout: float):
        body = json.loads(req.data.decode("utf-8"))
        if body.get("method") == "initialize":
            return _FakeHttpResp(200, {"jsonrpc": "2.0", "id": body["id"], "result": {}})
        if body.get("method") == "notifications/initialized":
            return _FakeHttpResp(202, b"")
        assert body["params"]["name"] == "search_symbols"
        q = body["params"]["arguments"]["query"]
        search_queries.append(q)

        # Reproduce verified live Halan quirk: "COMI" returns empty, "COMI.CA" returns match!
        if q == "COMI":
            return _mcp_tool_json_resp(body["id"], {"items": []})
        if q == "COMI.CA":
            return _mcp_tool_json_resp(
                body["id"],
                {
                    "items": [
                        {
                            "reuters": "COMI.CA",
                            "isin": "EGS60121C018",
                            "engName": "Commercial International Bank",
                            "arbName": "البنك التجاري الدولي",
                            "sectorEngDesc": "Banks",
                            "marketCap": 260000000000,
                            "eps": 16.5,
                            "peRatio": 5.3,
                            "dividendYieldPct": 2.9,
                            "openPrice": 85.0,
                            "high52Week": 92.5,
                            "low52Week": 68.0,
                            "livePrice": 86.2,
                        }
                    ]
                },
            )
        if q == "Talaat Moustafa":
            return _mcp_tool_json_resp(
                body["id"],
                {
                    "items": [
                        {
                            "reuters": "TMGH.CA",
                            "isin": "EGS691S1C011",
                            "engName": "Talaat Moustafa Group Holding",
                            "arbName": "مجموعة طلعت مصطفى القابضة",
                            "sectorEngDesc": "Real Estate",
                            "livePrice": 59.1,
                        }
                    ]
                },
            )
        return _mcp_tool_json_resp(body["id"], {"items": []})

    client = HalanLiveClient(http_opener=fake_opener, clock=clock)
    _seed_valid_tokens(client, clock)

    # 1) Bare ticker queries COMI.CA FIRST
    rec = client.resolve_symbol("COMI")
    assert rec is not None
    assert search_queries == ["COMI.CA"]
    assert rec["symbol"] == "COMI"
    assert rec["reuters"] == "COMI.CA"
    assert rec["isin"] == "EGS60121C018"
    assert rec["peRatio"] == 5.3
    assert rec["high52Week"] == 92.5

    # 2) Second call served strictly from disk cache (zero additional MCP calls)
    client2 = HalanLiveClient(http_opener=fake_opener, clock=clock)
    rec2 = client2.resolve_symbol("COMI")
    assert rec2 is not None
    assert rec2["isin"] == "EGS60121C018"
    assert search_queries == ["COMI.CA"]

    # 3) Fallback chain: TMGH.CA -> TMGH -> company_name ("Talaat Moustafa")
    rec_tmgh = client.resolve_symbol("TMGH", company_name="Talaat Moustafa")
    assert rec_tmgh is not None
    assert rec_tmgh["symbol"] == "TMGH"
    assert rec_tmgh["isin"] == "EGS691S1C011"
    assert search_queries[1:] == ["TMGH.CA", "TMGH", "Talaat Moustafa"]

    # 4) Offline built-in seed resolves COMI even with zero cache & no tokens
    offline_client = HalanLiveClient(
        symbol_cache_path=isolated_env / "cache" / "empty_sym_cache.json",
        clock=clock,
    )
    seed_rec = offline_client.resolve_symbol("COMI", allow_network=False)
    assert seed_rec is not None
    assert seed_rec["isin"] == "EGS60121C018"
    assert seed_rec["symbol"] == "COMI"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows DPAPI quote batch & cadence test")
def test_get_stock_quotes_chunking_enrichment_and_30s_cadence(isolated_env):
    clock = _FakeClock(1_760_000_000.0)
    batch_sizes: list[int] = []

    def fake_opener(req: Request, timeout: float):
        body = json.loads(req.data.decode("utf-8"))
        if body.get("method") == "initialize":
            return _FakeHttpResp(200, {"jsonrpc": "2.0", "id": body["id"], "result": {}})
        if body.get("method") == "notifications/initialized":
            return _FakeHttpResp(202, b"")
        assert body["params"]["name"] == "get_stock_quotes"
        isins = body["params"]["arguments"]["isins"]
        batch_sizes.append(len(isins))
        items = [
            {
                "isin": code,
                "lastTradePrice": 102.0,
                "highPrice": 103.0,
                "lowPrice": 99.5,
                "closePrice": 100.0,
                "refPrice": 100.0,
                "cumVolume": 500000,
                "cumTradeValue": 51000000.0,
                "cumNumTransact": 420,
                "currency": "EGP",
            }
            for code in isins
        ]
        return _mcp_tool_json_resp(body["id"], {"items": items})

    client = HalanLiveClient(http_opener=fake_opener, clock=clock)
    _seed_valid_tokens(client, clock)

    isins_25 = [f"EGS60000C{i:03d}" for i in range(25)]
    quotes = client.get_stock_quotes(isins_25)
    assert len(quotes) == 25
    assert batch_sizes == [MAX_QUOTES_PER_BATCH, 5]

    sample = quotes[isins_25[0]]
    assert sample["change_egp"] == pytest.approx(2.0)
    assert sample["change_pct"] == pytest.approx(2.0)
    assert sample["dist_to_halt_5pct"] == pytest.approx((105.0 - 102.0) / 102.0 * 100.0, rel=1e-4)
    assert sample["dist_to_limit_10pct"] == pytest.approx((110.0 - 102.0) / 102.0 * 100.0, rel=1e-4)

    # Within 30s: cached ISINs served without hitting MCP
    cached = client.get_stock_quotes([isins_25[0]])
    assert cached[isins_25[0]]["lastTradePrice"] == 102.0
    assert len(batch_sizes) == 2

    # Within 30s: forced/uncached quote poll raises HalanRateLimitError
    clock.advance(10.0)
    with pytest.raises(HalanRateLimitError) as rl_exc:
        client.get_stock_quotes(["EGS99999C001"])
    assert rl_exc.value.retry_after == pytest.approx(MIN_QUOTE_POLL_SECONDS - 10.0)

    # After 30s: fresh poll succeeds
    clock.advance(21.0)
    fresh = client.get_stock_quotes(["EGS99999C001"])
    assert "EGS99999C001" in fresh
    assert batch_sizes == [20, 5, 1]


def test_normalize_market_activity_order_book_intraday_tape_and_otc_detection():
    # 1) Market activity
    act = normalize_market_activity(
        {
            "items": [
                {"description": "ADVANCED", "trades": 12000, "volume": 150000000, "value": 900000000, "symbolsTraded": 33},
                {"description": "DECLINED", "trades": 45000, "volume": 400000000, "value": 2500000000, "symbolsTraded": 135},
                {"description": "UNCHANGED", "trades": 5000, "volume": 30000000, "value": 150000000, "symbolsTraded": 21},
                {"description": "TOTAL", "trades": 62000, "volume": 580000000, "value": 3550000000, "symbolsTraded": 189},
            ]
        }
    )
    assert act["advanced"] == 33
    assert act["declined"] == 135
    assert act["unchanged"] == 21
    assert act["total"] == 189
    assert act["symbols_traded"] == 189
    assert act["total_trades"] == 62000
    assert act["total_value_egp"] == 3550000000.0
    assert act["adv_ratio"] == pytest.approx(33 / 189, rel=1e-5)

    # 2) Order book L3 -> L2 aggregation with strict NOPL filtering
    raw_book = {
        "bids": [
            {"price": 85.00, "qty": 1000, "orderNumber": 1, "market": "NOPL", "expiry": "DAY", "orderType": "LIMIT"},
            {"price": 85.00, "qty": 2500, "orderNumber": 2, "market": "NOPL", "expiry": "DAY", "orderType": "LIMIT"},
            {"price": 84.90, "qty": 1500, "orderNumber": 3, "market": "NOPL", "expiry": "DAY", "orderType": "LIMIT"},
            {"price": 90.00, "qty": 9999, "orderNumber": 4, "market": "OTC", "expiry": "DAY", "orderType": "LIMIT"},
        ],
        "asks": [
            {"price": 85.20, "qty": 1000, "orderNumber": 5, "market": "NOPL", "expiry": "DAY", "orderType": "LIMIT"},
            {"price": 85.30, "qty": 1000, "orderNumber": 6, "market": "NOPL", "expiry": "DAY", "orderType": "LIMIT"},
            {"price": 85.10, "qty": 500, "orderNumber": 7, "market": "DEAL", "expiry": "DAY", "orderType": "LIMIT"},
        ],
    }
    book = normalize_order_book("EGS60121C018", raw_book, max_levels=15)
    assert book["is_otc"] is False
    assert len(book["bids"]) == 2
    assert book["bids"][0] == {"price": 85.0, "qty": 3500, "orders": 2, "cum_qty": 3500}
    assert book["bids"][1] == {"price": 84.9, "qty": 1500, "orders": 1, "cum_qty": 5000}
    assert book["asks"][0] == {"price": 85.2, "qty": 1000, "orders": 1, "cum_qty": 1000}
    assert book["best_bid"] == 85.0
    assert book["best_ask"] == 85.2
    assert book["mid_price"] == pytest.approx(85.1)
    assert book["spread_egp"] == pytest.approx(0.2)
    assert book["spread_pct"] == pytest.approx(0.2 / 85.1 * 100.0, rel=1e-4)
    assert book["bid_depth_top5"] == 5000
    assert book["ask_depth_top5"] == 2000
    assert book["imbalance_ratio"] == pytest.approx((5000 - 2000) / 7000, rel=1e-5)

    # Only non-NOPL orders -> is_otc=True!
    otc_book = normalize_order_book(
        "EGSOTC000001",
        {
            "bids": [{"price": 1.25, "qty": 5000, "orderNumber": 10, "market": "OTC"}],
            "asks": [],
        },
    )
    assert otc_book["is_otc"] is True
    assert otc_book["bids"] == []
    assert otc_book["imbalance_ratio"] == 0.0
    assert is_symbol_otc(meta=None, book=otc_book, tape=None) is True
    assert is_symbol_otc(meta={"marketCode": "NOPL"}, book=book, tape=None) is False
    assert is_symbol_otc(meta={"marketCode": "NILE"}, book=None, tape=None) is True

    # 3) Intraday tape: NOPL filter, aggressor inference, VWAP, 5-min OHLCV oldest -> newest
    raw_trades = {
        "items": [
            # Newest first!
            {
                "isin": "EGS60121C018",
                "marketCode": "NOPL",
                "ticketNumber": 104,
                "price": 86.0,
                "volume": 300,
                "value": 25800.0,
                "execTime": "10:07:30",
                "buyOrderNumber": "2005",
                "sellOrderNumber": "2001",  # BUY
            },
            {
                "isin": "EGS60121C018",
                "marketCode": "NOPL",
                "ticketNumber": 103,
                "price": 85.5,
                "volume": 200,
                "value": 17100.0,
                "execTime": "10:06:10",
                "buyOrderNumber": "1990",
                "sellOrderNumber": "2000",  # SELL
            },
            {
                "isin": "EGS60121C018",
                "marketCode": "NOPL",
                "ticketNumber": 102,
                "price": 85.8,
                "volume": 500,
                "value": 42900.0,
                "execTime": "10:03:45",
                "buyOrderNumber": "1800",
                "sellOrderNumber": "1700",  # BUY
            },
            {
                "isin": "EGS60121C018",
                "marketCode": "NOPL",
                "ticketNumber": 101,
                "price": 85.0,
                "volume": 100,
                "value": 8500.0,
                "execTime": "10:01:05",
                "buyOrderNumber": "1500",
                "sellOrderNumber": "1500",  # NEUTRAL
            },
            {
                "isin": "EGS60121C018",
                "marketCode": "OTC",
                "ticketNumber": 100,
                "price": 99.0,
                "volume": 5000,
                "value": 495000.0,
                "execTime": "10:00:01",
                "buyOrderNumber": "1002",
                "sellOrderNumber": "1001",
            },
        ]
    }
    tape = normalize_intraday_tape("EGS60121C018", raw_trades, candle_minutes=5)
    assert tape["is_otc"] is False
    assert tape["trade_count"] == 4
    assert tape["buy_volume"] == 800
    assert tape["sell_volume"] == 200
    assert tape["neutral_volume"] == 100
    assert tape["aggressor_buy_pct"] == pytest.approx(0.8)
    assert tape["net_delta_pct"] == pytest.approx(0.6)
    expected_vwap = (86.0 * 300 + 85.5 * 200 + 85.8 * 500 + 85.0 * 100) / 1100.0
    assert tape["vwap"] == pytest.approx(expected_vwap, rel=1e-4)

    # 5-min bars sorted oldest -> newest: 10:00 then 10:05
    assert tape["bars"] == [
        ["10:00", 85.0, 85.8, 85.0, 85.8, 600, 1],
        ["10:05", 85.5, 86.0, 85.5, 86.0, 500, 1],
    ]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows DPAPI daily/index/bulletin/T0 test")
def test_daily_history_indices_bulletins_news_and_t0_caching(isolated_env):
    clock = _FakeClock(1_760_000_000.0)
    tool_calls: list[tuple[str, dict[str, Any]]] = []
    sleeps: list[float] = []

    def fake_opener(req: Request, timeout: float):
        body = json.loads(req.data.decode("utf-8"))
        if body.get("method") == "initialize":
            return _FakeHttpResp(200, {"jsonrpc": "2.0", "id": body["id"], "result": {}})
        if body.get("method") == "notifications/initialized":
            return _FakeHttpResp(202, b"")
        name = body["params"]["name"]
        args = body["params"]["arguments"]
        tool_calls.append((name, args))

        if name == "get_symbol_history":
            return _mcp_tool_json_resp(
                body["id"],
                {
                    "items": [
                        {
                            "tradeDate": 1759881600000,  # 2025-10-08 UTC
                            "openPrice": 84.0,
                            "highPrice": 85.5,
                            "lowPrice": 83.5,
                            "closePrice": 85.0,
                            "tradeVolume": 1200000,
                        },
                        {
                            "tradeDate": 1759795200000,  # 2025-10-07 UTC
                            "openPrice": 82.0,
                            "highPrice": 84.2,
                            "lowPrice": 81.8,
                            "closePrice": 84.0,
                            "tradeVolume": 950000,
                        },
                    ]
                },
            )
        if name == "list_index_history":
            code = args["indexCode"]
            vals = {
                "EGX30": (31000.0, 31310.0),
                "EGX70 EWI": (8200.0, 8118.0),
                "SHARIAH": (3400.0, 3434.0),
            }[code]
            return _mcp_tool_json_resp(
                body["id"],
                {
                    "items": [
                        {"tradeDate": "2025-10-08", "closePrice": vals[1]},
                        {"tradeDate": "2025-10-07", "closePrice": vals[0]},
                    ]
                },
            )
        if name == "list_bulletins":
            return _mcp_tool_json_resp(
                body["id"],
                {
                    "items": [
                        {
                            "id": "b-1",
                            "isin": "EGS60121C018",
                            "headingEn": "",
                            "headingAr": "",
                            "contentEn": "تعلن إدارة البورصة<BR>عن إيقاف التداول مؤقتاً &amp; استئنافه<br/>الساعة 11:00",
                            "contentAr": "",
                            "publishedAt": 1759917600000,
                        }
                    ]
                },
            )
        if name == "list_news":
            return _mcp_tool_json_resp(
                body["id"],
                {
                    "items": [
                        {
                            "id": "n-1",
                            "headingEn": "CIB Q3 Earnings<br>Beat Consensus",
                            "contentEn": "<p>Net profit rose 28% YoY.</p>",
                        }
                    ]
                },
            )
        if name == "get_category_symbols":
            cat = args.get("category", "A")
            page = args.get("pageNumber", 1)
            if cat == "A":
                if page == 1:
                    return _mcp_tool_json_resp(
                        body["id"],
                        {
                            "totalPages": 2,
                            "items": [
                                {"isin": f"EGS6000A{i:04d}", "marketCode": "NOPL"} for i in range(10)
                            ]
                            + [{"isin": "EGSOTC000099", "marketCode": "OTC"}],
                        },
                    )
                return _mcp_tool_json_resp(
                    body["id"],
                    {
                        "totalPages": 2,
                        "items": [
                            {"isin": "EGS60121C018", "marketCode": "NOPL"},
                            {"isin": "EGS691S1C011", "marketCode": "NOPL"},
                        ],
                    },
                )
            if cat == "B":
                # Real Halan live payload shape: flat string ISIN list under "symbols"
                return _mcp_tool_json_resp(
                    body["id"],
                    {
                        "symbols": ["EGS38331C014", "EGS65071C019"],
                        "pageSize": 10,
                        "pageNumber": 1,
                        "returnedCount": 2,
                    },
                )
        raise AssertionError(f"Unexpected tool: {name}")

    client = HalanLiveClient(http_opener=fake_opener, clock=clock, sleep_fn=sleeps.append)
    _seed_valid_tokens(client, clock)

    # 1) Daily history sorted oldest -> newest + 15-min memory & disk cache
    bars = client.get_daily_history("EGS60121C018", days=90)
    assert len(bars) == 2
    assert bars[0][0] < bars[1][0]
    assert bars[1] == [bars[1][0], 84.0, 85.5, 83.5, 85.0, 1200000, 1]
    assert sum(1 for n, _ in tool_calls if n == "get_symbol_history") == 1

    # Fresh client reads from disk cache within 15 min (0 MCP calls)
    client_fresh = HalanLiveClient(http_opener=fake_opener, clock=clock, sleep_fn=sleeps.append)
    _seed_valid_tokens(client_fresh, clock)
    assert client_fresh.get_daily_history("EGS60121C018", days=90) == bars
    assert sum(1 for n, _ in tool_calls if n == "get_symbol_history") == 1

    # 2) Index snapshot + 5-min cache
    indices = client.get_index_snapshot()
    assert [idx["code"] for idx in indices] == ["EGX30", "EGX70 EWI", "SHARIAH"]
    assert indices[0]["close"] == 31310.0
    assert indices[0]["change_pct"] == pytest.approx(1.0)
    assert indices[1]["change_pct"] == pytest.approx(-1.0)
    # Cached within 5 min
    client.get_index_snapshot()
    assert sum(1 for n, _ in tool_calls if n == "list_index_history") == 3

    # 3) Bulletins & news HTML stripping + Arabic-in-contentEn fallback
    bulletins = client.get_bulletins(isin="EGS60121C018")
    assert len(bulletins) == 1
    assert "<BR>" not in bulletins[0]["body"]
    assert "<br" not in bulletins[0]["body"]
    assert "&amp;" not in bulletins[0]["body"]
    assert "تعلن إدارة البورصة" in bulletins[0]["title"]
    assert bulletins[0]["is_arabic"] is True

    news = client.get_news()
    assert len(news) == 1
    assert news[0]["title"] == "CIB Q3 Earnings\nBeat Consensus"
    assert news[0]["body"] == "Net profit rose 28% YoY."
    assert news[0]["is_arabic"] is False

    # 4) T+0 Category A + B pagination + string symbols + OTC exclusion + 24h disk cache
    t0 = client.get_t0_eligible_isins(page_size=10, page_delay_seconds=0.25)
    assert "EGS60121C018" in t0
    assert "EGS691S1C011" in t0
    assert "EGS38331C014" in t0  # Category B string ISIN
    assert "EGS65071C019" in t0
    assert "EGSOTC000099" not in t0
    assert sleeps == [0.25, 0.25]

    # Second client within 24h reads halan_t0_cache.json with zero MCP calls
    before_t0_calls = sum(1 for n, _ in tool_calls if n == "get_category_symbols")
    t0_cached = client_fresh.get_t0_eligible_isins(page_size=10)
    assert t0_cached == t0
    assert sum(1 for n, _ in tool_calls if n == "get_category_symbols") == before_t0_calls


def test_clean_halan_html_and_parse_mcp_payload_helpers():
    assert clean_halan_html("Line 1<BR>Line 2<br />&nbsp;&amp; Line 3") == "Line 1\nLine 2\n& Line 3"
    sse_raw = (
        b"event: message\n"
        b'data: {"jsonrpc":"2.0","id":1,"result":{"ok":false}}\n\n'
        b"event: message\n"
        b'data: {"jsonrpc":"2.0","id":2,"result":{"ok":true}}\n\n'
    )
    assert parse_mcp_payload(sse_raw, "text/event-stream", expected_id=2)["result"] == {"ok": True}
    assert parse_mcp_payload(b'{"jsonrpc":"2.0","id":3,"result":{"x":1}}', "application/json")["id"] == 3
