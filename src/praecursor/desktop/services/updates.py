"""Bounded, read-only GitHub Release update check service for Praecursor Desktop."""

from __future__ import annotations

import json
import logging
import re
import threading
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

from praecursor.desktop import app_version
from praecursor.desktop.services.settings import redact_secrets

_LOG = logging.getLogger("praecursor.desktop.updates")

REPO = "ahmedwalidd09/Praecursor-EGX"
LATEST_RELEASE_API_URL = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASE_URL_PREFIX = f"https://github.com/{REPO}/releases/"
DEFAULT_TIMEOUT_SECONDS = 6.0
MAX_RESPONSE_BYTES = 256 * 1024
OFFLINE_STATUS_TEXT = "Offline / Unable to check"

_SEMVER_RE = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)$")


def parse_stable_semver(tag: str | None) -> tuple[int, int, int] | None:
    """Parse strict stable semantic version tags (vX.Y.Z or X.Y.Z); reject pre-releases and non-semver tags."""
    if not isinstance(tag, str):
        return None
    cleaned = tag.strip()
    if not cleaned:
        return None
    match = _SEMVER_RE.match(cleaned)
    if match is None:
        return None
    return (int(match.group(1)), int(match.group(2)), int(match.group(3)))


def validate_release_url(url: str | None) -> str | None:
    """Allow only HTTPS release URLs strictly scoped to this repository's GitHub Releases path."""
    if not isinstance(url, str):
        return None
    raw = url.strip()
    if not raw or "\\" in raw or any(ch.isspace() or ord(ch) < 32 for ch in raw):
        return None
    parsed = urlparse(raw)
    if parsed.scheme.lower() != "https" or parsed.netloc.lower() != "github.com":
        return None
    if parsed.username is not None or parsed.password is not None:
        return None
    expected_prefix = f"/{REPO}/releases/"
    if not parsed.path.startswith(expected_prefix) or len(parsed.path) <= len(expected_prefix):
        return None
    if ".." in parsed.path.split("/"):
        return None
    return raw


def _unavailable_result(detail: str | None = None) -> dict[str, Any]:
    return {
        "status": "unavailable",
        "update_available": False,
        "current_version": None,
        "latest_tag": None,
        "release_url": None,
        "published_at": None,
        "status_text": OFFLINE_STATUS_TEXT,
        "detail": redact_secrets(detail) if detail else None,
    }


def evaluate_release_payload(payload: Any, current_version: str) -> dict[str, Any]:
    """Evaluate a GitHub Release API JSON object against the installed desktop version."""
    current_ver = parse_stable_semver(current_version)
    if current_ver is None:
        return _unavailable_result("Installed application version is not a stable semantic version.")
    if not isinstance(payload, dict) or payload.get("draft") or payload.get("prerelease"):
        return _unavailable_result("Latest release metadata is unavailable or non-stable.")

    raw_tag = str(payload.get("tag_name") or "").strip()
    remote_ver = parse_stable_semver(raw_tag)
    if remote_ver is None:
        return _unavailable_result("Latest release tag is not a stable semantic version.")

    latest_tag = f"v{remote_ver[0]}.{remote_ver[1]}.{remote_ver[2]}"
    current_clean = f"{current_ver[0]}.{current_ver[1]}.{current_ver[2]}"
    safe_url = validate_release_url(payload.get("html_url"))
    published_at = str(payload.get("published_at") or "").strip() or None

    if remote_ver > current_ver:
        if safe_url is None:
            return _unavailable_result("Untrusted release URL rejected.")
        return {
            "status": "update_available",
            "update_available": True,
            "current_version": current_clean,
            "latest_tag": latest_tag,
            "release_url": safe_url,
            "published_at": published_at,
            "status_text": f"Update available: {latest_tag} (installed v{current_clean})",
            "detail": None,
        }

    return {
        "status": "up_to_date",
        "update_available": False,
        "current_version": current_clean,
        "latest_tag": latest_tag,
        "release_url": safe_url,
        "published_at": published_at,
        "status_text": f"Up to date (v{current_clean})",
        "detail": None,
    }


class _GitHubApiRedirectHandler(HTTPRedirectHandler):
    """Permit redirects only to HTTPS api.github.com without embedded credentials."""

    def redirect_request(self, req: Request, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> Request | None:
        parsed = urlparse(newurl)
        if parsed.scheme.lower() != "https" or parsed.netloc.lower() != "api.github.com":
            raise URLError("Blocked untrusted redirect")
        if parsed.username is not None or parsed.password is not None:
            raise URLError("Blocked redirect with embedded credentials")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _open_request(req: Request, timeout: float):
    opener = build_opener(_GitHubApiRedirectHandler())
    return opener.open(req, timeout=timeout)


class ReleaseUpdateService:
    """Bounded, read-only checker for stable GitHub Releases (never downloads or runs binaries)."""

    def __init__(
        self,
        *,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        max_bytes: int = MAX_RESPONSE_BYTES,
        api_url: str = LATEST_RELEASE_API_URL,
        current_version_fn: Callable[[], str] = app_version,
    ) -> None:
        self.timeout = max(1.0, min(10.0, float(timeout)))
        self.max_bytes = max(1024, int(max_bytes))
        self.api_url = api_url
        self._current_version_fn = current_version_fn
        self._cancel = threading.Event()

    def cancel(self) -> None:
        self._cancel.set()

    def reset_cancel(self) -> None:
        self._cancel.clear()

    def check_for_updates(self) -> dict[str, Any]:
        """Query GitHub latest release metadata under strict timeout and byte bounds."""
        if self._cancel.is_set():
            return _unavailable_result("Update check cancelled.")

        req = Request(
            self.api_url,
            headers={
                "Accept": "application/vnd.github+json",
                "User-Agent": "Praecursor-EGX-Desktop",
            },
        )
        try:
            with _open_request(req, self.timeout) as resp:
                raw = resp.read(self.max_bytes + 1)
            if self._cancel.is_set():
                return _unavailable_result("Update check cancelled.")
            if len(raw) > self.max_bytes:
                raise ValueError("Release metadata response exceeded byte limit")
            payload = json.loads(raw.decode("utf-8", errors="replace"))
            return evaluate_release_payload(payload, self._current_version_fn())
        except (HTTPError, URLError, TimeoutError, OSError, ValueError, json.JSONDecodeError) as exc:
            redacted = redact_secrets(str(exc))
            _LOG.info("Release update check unavailable: %s", redacted)
            return _unavailable_result(redacted)
