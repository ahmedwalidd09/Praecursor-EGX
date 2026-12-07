"""Cloud-authoritative GitHub Actions daily scan launcher with DPAPI PAT storage and collision lock."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import sys
import threading
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

from praecursor.desktop.services.settings import redact_secrets, settings_dir

_LOG = logging.getLogger("praecursor.desktop.scan_launcher")

REPO = "ahmedwalidd09/Praecursor-EGX"
DAILY_SCAN_WORKFLOW = "daily_scan.yml"
MODEL_LEARNING_WORKFLOW = "model_learning.yml"
DB_WRITER_WORKFLOWS = (DAILY_SCAN_WORKFLOW, MODEL_LEARNING_WORKFLOW)
DISPATCH_REF = "main"

API_BASE = f"https://api.github.com/repos/{REPO}/actions"
DISPATCH_URL = f"{API_BASE}/workflows/{DAILY_SCAN_WORKFLOW}/dispatches"
ACTIONS_DISPATCH_WEB_URL = f"https://github.com/{REPO}/actions/workflows/{DAILY_SCAN_WORKFLOW}"

PAT_FILENAME = "gh_dispatch.bin"
DEFAULT_TIMEOUT_SECONDS = 12.0
MAX_RESPONSE_BYTES = 2 * 1024 * 1024
POLL_INTERVAL_MS = 6000

ACTIVE_RUN_STATUSES = frozenset({"queued", "in_progress", "waiting", "requested", "pending"})
_PIPELINE_SCORE_TRANSITION_SECONDS = 60.0
_DPAPI_ENTROPY = b"Praecursor-EGX-Desktop-GH-Dispatch-v1"
_CRYPTPROTECT_UI_FORBIDDEN = 0x01

STAGE_DEFINITIONS: tuple[tuple[str, str, str], ...] = (
    ("db_restore", "01", "DB RESTORE"),
    ("price_consensus", "02", "PRICE CONSENSUS"),
    ("factor_score", "03", "55-FACTOR SCORE"),
    ("snapshot_gz", "04", "SNAPSHOT GZ"),
    ("telegram", "05", "TELEGRAM"),
)


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_byte)),
    ]


def _dpapi_blobs(data: bytes, entropy: bytes) -> tuple[_DATA_BLOB, _DATA_BLOB, Any, Any]:
    data_buf = ctypes.create_string_buffer(data, len(data)) if data else None
    in_blob = _DATA_BLOB(
        len(data),
        ctypes.cast(data_buf, ctypes.POINTER(ctypes.c_byte)) if data_buf is not None else None,
    )
    ent_buf = ctypes.create_string_buffer(entropy, len(entropy)) if entropy else None
    ent_blob = _DATA_BLOB(
        len(entropy),
        ctypes.cast(ent_buf, ctypes.POINTER(ctypes.c_byte)) if ent_buf is not None else None,
    )
    return in_blob, ent_blob, data_buf, ent_buf


def _configure_dpapi_functions() -> tuple[Any, Any, Any]:
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32

    crypt32.CryptProtectData.argtypes = [
        ctypes.POINTER(_DATA_BLOB),
        wintypes.LPCWSTR,
        ctypes.POINTER(_DATA_BLOB),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(_DATA_BLOB),
    ]
    crypt32.CryptProtectData.restype = wintypes.BOOL

    crypt32.CryptUnprotectData.argtypes = [
        ctypes.POINTER(_DATA_BLOB),
        ctypes.POINTER(wintypes.LPWSTR),
        ctypes.POINTER(_DATA_BLOB),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(_DATA_BLOB),
    ]
    crypt32.CryptUnprotectData.restype = wintypes.BOOL

    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p
    return crypt32, kernel32, None


def dpapi_protect(plaintext: bytes, entropy: bytes = _DPAPI_ENTROPY) -> bytes:
    """Encrypt bytes for the current Windows user via DPAPI CryptProtectData."""
    if sys.platform != "win32":
        raise RuntimeError("Windows DPAPI encryption is only supported on Windows.")
    if not plaintext:
        raise ValueError("Cannot protect empty token payload.")

    crypt32, kernel32, _ = _configure_dpapi_functions()
    in_blob, ent_blob, _buf_a, _buf_b = _dpapi_blobs(plaintext, entropy)
    out_blob = _DATA_BLOB()
    ok = crypt32.CryptProtectData(
        ctypes.byref(in_blob),
        "Praecursor-EGX GitHub Dispatch PAT",
        ctypes.byref(ent_blob) if entropy else None,
        None,
        None,
        _CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(out_blob),
    )
    if not ok:
        raise OSError(f"CryptProtectData failed with WinError {ctypes.GetLastError()}")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        if out_blob.pbData:
            kernel32.LocalFree(ctypes.cast(out_blob.pbData, ctypes.c_void_p))


def dpapi_unprotect(ciphertext: bytes, entropy: bytes = _DPAPI_ENTROPY) -> bytes:
    """Decrypt Windows DPAPI CryptProtectData payload back to plaintext bytes."""
    if sys.platform != "win32":
        raise RuntimeError("Windows DPAPI decryption is only supported on Windows.")
    if not ciphertext:
        raise ValueError("Empty encrypted token payload.")

    crypt32, kernel32, _ = _configure_dpapi_functions()
    in_blob, ent_blob, _buf_a, _buf_b = _dpapi_blobs(ciphertext, entropy)
    out_blob = _DATA_BLOB()
    descr = wintypes.LPWSTR()
    ok = crypt32.CryptUnprotectData(
        ctypes.byref(in_blob),
        ctypes.byref(descr),
        ctypes.byref(ent_blob) if entropy else None,
        None,
        None,
        _CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(out_blob),
    )
    if not ok:
        raise OSError(f"CryptUnprotectData failed with WinError {ctypes.GetLastError()}")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        if descr:
            kernel32.LocalFree(ctypes.cast(descr, ctypes.c_void_p))
        if out_blob.pbData:
            kernel32.LocalFree(ctypes.cast(out_blob.pbData, ctypes.c_void_p))


def _atomic_write_bytes(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.tmp.{os.getpid()}")
    tmp.write_bytes(payload)
    os.replace(tmp, path)


def validate_github_api_url(url: str | None) -> str:
    """Allow only HTTPS URLs strictly scoped to this repository's GitHub Actions API."""
    if not isinstance(url, str):
        raise ValueError("Invalid GitHub API URL.")
    raw = url.strip()
    if not raw or "\\" in raw or any(ch.isspace() or ord(ch) < 32 for ch in raw):
        raise ValueError("Malformed GitHub API URL.")
    parsed = urlparse(raw)
    if parsed.scheme.lower() != "https" or parsed.netloc.lower() != "api.github.com":
        raise ValueError(f"Blocked non-api.github.com URL: {raw}")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("Blocked GitHub API URL containing embedded credentials.")
    expected_prefix = f"/repos/{REPO}/actions"
    if not parsed.path.startswith(expected_prefix):
        raise ValueError(f"Blocked GitHub API path outside {expected_prefix}: {parsed.path}")
    if ".." in parsed.path.split("/"):
        raise ValueError("Blocked path traversal in GitHub API URL.")
    return raw


class _GitHubApiRedirectHandler(HTTPRedirectHandler):
    """Permit GET redirects only within HTTPS api.github.com without leaking auth headers."""

    def redirect_request(self, req: Request, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> Request | None:
        if req.get_method() != "GET":
            raise URLError("Blocked redirect on non-GET GitHub Actions dispatch request")
        parsed = urlparse(newurl)
        if parsed.scheme.lower() != "https" or parsed.netloc.lower() != "api.github.com":
            raise URLError("Blocked untrusted redirect outside api.github.com")
        if parsed.username is not None or parsed.password is not None:
            raise URLError("Blocked redirect with embedded credentials")
        redirected = super().redirect_request(req, fp, code, msg, headers, newurl)
        if redirected is not None and "Authorization" in redirected.headers:
            redirected.remove_header("Authorization")
        return redirected


def _open_request(req: Request, timeout: float):
    opener = build_opener(_GitHubApiRedirectHandler())
    return opener.open(req, timeout=timeout)


def _parse_iso_utc(raw: str | None) -> datetime | None:
    if not raw:
        return None
    txt = str(raw).strip()
    if not txt:
        return None
    if txt.endswith("Z"):
        txt = txt[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(txt)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def compute_elapsed_seconds(started_at: str | None, now_utc: datetime | None = None) -> int:
    """Return non-negative elapsed whole seconds since ISO timestamp ``started_at``."""
    dt = _parse_iso_utc(started_at)
    if dt is None:
        return 0
    ref = (now_utc or datetime.now(timezone.utc)).astimezone(timezone.utc)
    return max(0, int((ref - dt).total_seconds()))


def _format_utc_hms(raw: str | None) -> str:
    dt = _parse_iso_utc(raw)
    if dt is None:
        return "--:--:--"
    return dt.strftime("%H:%M:%S")


def _default_stages() -> list[dict[str, Any]]:
    return [
        {"key": key, "code": code, "label": label, "status": "pending", "detail": ""}
        for key, code, label in STAGE_DEFINITIONS
    ]


def _step_state_to_stage_status(step: dict[str, Any]) -> str:
    status = str(step.get("status") or "").lower()
    conclusion = str(step.get("conclusion") or "").lower()
    if status == "completed":
        if conclusion in ("success", ""):
            return "completed"
        if conclusion in ("skipped", "neutral"):
            return "skipped"
        return "failed"
    if status in ACTIVE_RUN_STATUSES:
        return "active"
    return "pending"


def _classify_step_stage(name: str, *, job_name: str = "", workflow: str = DAILY_SCAN_WORKFLOW) -> int | None:
    low = f"{job_name} {name}".strip().lower()
    if workflow == MODEL_LEARNING_WORKFLOW:
        if any(tok in low for tok in ("checkout", "python", "dependencies", "restore", "preflight", "idempotency")):
            return 0
        if any(tok in low for tok in ("outcome", "verify", "price", "consensus", "feature")):
            return 1
        if any(tok in low for tok in ("train", "challenger", "evaluat", "score", "model")):
            return 2
        if any(tok in low for tok in ("persist", "snapshot", "publish", "upload", "release")):
            return 3
        if any(tok in low for tok in ("telegram", "deliver", "alert", "briefing")):
            return 4
        return None

    if any(
        tok in low
        for tok in (
            "preflight",
            "idempotency",
            "check if current cycle",
            "checkout",
            "set up python",
            "install python",
            "install playwright",
            "restore database",
            "restore accepted models",
        )
    ):
        return 0
    if any(tok in low for tok in ("consensus", "collect", "price", "ohlcv")):
        return 1
    if any(tok in low for tok in ("score", "55-factor", "factor", "rank")):
        return 2
    if "execute autonomous daily pipeline" in low:
        return -1  # Spans Stage 02 (Price Consensus) and Stage 03 (55-Factor Score)
    if any(
        tok in low
        for tok in (
            "persist updated database",
            "pre-projected workspace snapshot",
            "snapshot",
            "upload daily reports",
            "retain recovery snapshot",
        )
    ):
        return 3
    if any(tok in low for tok in ("telegram", "deliver", "briefing")):
        return 4
    return None


def _combine_status(current: str, incoming: str) -> str:
    if current == "failed" or incoming == "failed":
        return "failed"
    if current == "active" or incoming == "active":
        return "active"
    if current == "completed" or incoming == "completed":
        return "completed"
    if current == "skipped" or incoming == "skipped":
        return "skipped"
    return "pending"


def map_jobs_to_stages(
    jobs: list[dict[str, Any]],
    *,
    run_status: str = "queued",
    run_conclusion: str | None = None,
    dry_run: bool = False,
    workflow: str = DAILY_SCAN_WORKFLOW,
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    """Map real GitHub Actions job steps onto the 5 FUI pipeline stages and telemetry feed."""
    stages = _default_stages()
    ref_utc = (now_utc or datetime.now(timezone.utc)).astimezone(timezone.utc)
    telemetry_entries: list[dict[str, Any]] = []
    pipeline_step_state: str | None = None
    pipeline_elapsed = 0.0

    for job in jobs or []:
        job_name = str(job.get("name") or "")
        for step in job.get("steps") or []:
            step_name = str(step.get("name") or "").strip()
            if not step_name or step_name.lower() in ("set up job", "complete job", "post checkout repository"):
                continue
            st_status = _step_state_to_stage_status(step)
            idx = _classify_step_stage(step_name, job_name=job_name, workflow=workflow)

            if idx == -1:
                pipeline_step_state = st_status
                started_dt = _parse_iso_utc(step.get("started_at"))
                if started_dt is not None:
                    pipeline_elapsed = max(0.0, (ref_utc - started_dt).total_seconds())
                if st_status == "active":
                    if pipeline_elapsed < _PIPELINE_SCORE_TRANSITION_SECONDS:
                        stages[0]["status"] = _combine_status(stages[0]["status"], "completed")
                        stages[1]["status"] = _combine_status(stages[1]["status"], "active")
                        stages[1]["detail"] = "ACTIVE"
                    else:
                        stages[0]["status"] = _combine_status(stages[0]["status"], "completed")
                        stages[1]["status"] = _combine_status(stages[1]["status"], "completed")
                        stages[2]["status"] = _combine_status(stages[2]["status"], "active")
                        stages[2]["detail"] = "ACTIVE"
                elif st_status == "completed":
                    stages[0]["status"] = _combine_status(stages[0]["status"], "completed")
                    stages[1]["status"] = _combine_status(stages[1]["status"], "completed")
                    stages[2]["status"] = _combine_status(stages[2]["status"], "completed")
                elif st_status == "failed":
                    target_idx = 2 if pipeline_elapsed >= _PIPELINE_SCORE_TRANSITION_SECONDS else 1
                    stages[target_idx]["status"] = "failed"
                elif st_status == "skipped":
                    stages[1]["status"] = _combine_status(stages[1]["status"], "skipped")
                    stages[2]["status"] = _combine_status(stages[2]["status"], "skipped")
            elif idx is not None and 0 <= idx < len(stages):
                stages[idx]["status"] = _combine_status(stages[idx]["status"], st_status)

            step_prog = 100.0 if st_status == "completed" else (55.0 if st_status == "active" else (0.0 if st_status == "pending" else 100.0))
            telemetry_entries.append(
                {
                    "timestamp": _format_utc_hms(step.get("started_at") or step.get("completed_at") or job.get("started_at")),
                    "tag": step_name.upper(),
                    "message": f"{job_name}: {step_name} [{st_status.upper()}]" if job_name else f"{step_name} [{st_status.upper()}]",
                    "status": st_status,
                    "progress": step_prog,
                }
            )

    norm_run_status = str(run_status or "queued").lower()
    norm_conclusion = str(run_conclusion or "").lower()

    if workflow == MODEL_LEARNING_WORKFLOW:
        stages[4]["status"] = "skipped"
        stages[4]["detail"] = "LEARNING WRITER"

    # When daily_scan.yml runs with dry_run_telegram=true, GitHub skips DB/snapshot persistence & Telegram
    if dry_run and stages[3]["status"] == "skipped" and stages[4]["status"] == "pending":
        stages[4]["status"] = "skipped"
    if dry_run and norm_run_status == "completed" and norm_conclusion == "success":
        if stages[3]["status"] == "pending":
            stages[3]["status"] = "skipped"
        if stages[4]["status"] == "pending":
            stages[4]["status"] = "skipped"

    # Live run completion implies Telegram step inside Execute Autonomous Daily Pipeline completed
    if workflow == DAILY_SCAN_WORKFLOW and not dry_run:
        if norm_run_status == "completed" and norm_conclusion == "success":
            for stage in stages:
                if stage["status"] in ("pending", "active"):
                    stage["status"] = "completed"
        elif (
            stages[3]["status"] == "completed"
            and stages[4]["status"] == "pending"
            and norm_run_status in ACTIVE_RUN_STATUSES
        ):
            stages[4]["status"] = "active"

    # Handle workflow failure before step breakdown or cancellation
    if norm_run_status == "completed" and norm_conclusion in ("failure", "cancelled", "timed_out"):
        if not any(s["status"] == "failed" for s in stages):
            first_incomplete = next((i for i, s in enumerate(stages) if s["status"] in ("active", "pending")), 0)
            stages[first_incomplete]["status"] = "failed"

    # Compute active stage index & progress percentage
    active_idx = next((i for i, s in enumerate(stages) if s["status"] == "active"), None)
    if norm_run_status == "completed" and norm_conclusion == "success":
        progress = 100.0
    elif norm_run_status == "completed" and norm_conclusion in ("failure", "cancelled", "timed_out"):
        completed_count = sum(1 for s in stages if s["status"] in ("completed", "skipped"))
        progress = float(min(95.0, completed_count * 20.0))
    else:
        weights = (20.0, 20.0, 20.0, 25.0, 15.0)
        total = 0.0
        for idx_s, stage in enumerate(stages):
            st = stage["status"]
            w = weights[idx_s]
            if st in ("completed", "skipped"):
                total += w
            elif st == "active":
                if idx_s == 1 and pipeline_step_state == "active":
                    frac = min(0.92, max(0.25, pipeline_elapsed / _PIPELINE_SCORE_TRANSITION_SECONDS))
                    total += w * frac
                elif idx_s == 2 and pipeline_step_state == "active":
                    extra = max(0.0, pipeline_elapsed - _PIPELINE_SCORE_TRANSITION_SECONDS)
                    frac = min(0.92, max(0.25, extra / 90.0))
                    total += w * frac
                else:
                    total += w * 0.5
        if norm_run_status in ACTIVE_RUN_STATUSES and total < 5.0:
            total = 5.0
            if active_idx is None:
                active_idx = 0
                stages[0]["status"] = "active"
        progress = round(min(99.0, total), 1)

    for stage in stages:
        st = stage["status"]
        if not stage["detail"]:
            if st == "completed":
                stage["detail"] = "OK"
            elif st == "active":
                stage["detail"] = "ACTIVE"
            elif st == "skipped":
                stage["detail"] = "SKIP"
            elif st == "failed":
                stage["detail"] = "FAIL"

    return {
        "stages": stages,
        "progress": progress,
        "active_stage_index": active_idx,
        "telemetry_entries": telemetry_entries[-12:],
    }


class ScanLauncherService:
    """Secure GitHub Actions cloud scan dispatcher with DPAPI PAT storage and DB-writer collision lock."""

    def __init__(
        self,
        *,
        pat_path: Path | None = None,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        max_bytes: int = MAX_RESPONSE_BYTES,
    ) -> None:
        self._pat_path = pat_path
        self.timeout = max(2.0, min(30.0, float(timeout)))
        self.max_bytes = max(1024, int(max_bytes))
        self._cancel = threading.Event()

    @property
    def pat_path(self) -> Path:
        return self._pat_path or (settings_dir() / PAT_FILENAME)

    def cancel(self) -> None:
        self._cancel.set()

    def reset_cancel(self) -> None:
        self._cancel.clear()

    def is_cancelled(self) -> bool:
        return self._cancel.is_set()

    def has_pat(self) -> bool:
        path = self.pat_path
        return path.is_file() and path.stat().st_size > 0

    def save_pat(self, token: str) -> None:
        cleaned = str(token or "").strip()
        if not cleaned:
            raise ValueError("GitHub PAT cannot be empty.")
        if any(ch.isspace() or ord(ch) < 32 for ch in cleaned):
            raise ValueError("GitHub PAT contains invalid whitespace or control characters.")
        protected = dpapi_protect(cleaned.encode("utf-8"))
        _atomic_write_bytes(self.pat_path, protected)

    def load_pat(self) -> str | None:
        path = self.pat_path
        if not path.is_file():
            return None
        raw = path.read_bytes()
        if not raw:
            return None
        decrypted = dpapi_unprotect(raw).decode("utf-8").strip()
        return decrypted or None

    def clear_pat(self) -> None:
        path = self.pat_path
        if path.exists():
            path.unlink(missing_ok=True)

    def test_pat(self) -> dict[str, Any]:
        """Verify stored DPAPI-encrypted PAT with a bounded read-only workflow GET request."""
        if self._cancel.is_set():
            return {"ok": False, "status": "cancelled", "message": "PAT check cancelled."}
        try:
            token = self.load_pat()
        except Exception as exc:
            err = redact_secrets(f"Stored PAT unreadable: {exc}")
            _LOG.warning("Failed to decrypt stored GitHub PAT during test: %s", err)
            return {"ok": False, "status": "error", "message": err}
        if not token:
            return {"ok": False, "status": "missing", "message": "No GitHub dispatch PAT stored."}

        url = f"{API_BASE}/workflows/{DAILY_SCAN_WORKFLOW}"
        try:
            status_code, payload = self._github_request(url, method="GET", token=token)
        except HTTPError as exc:
            if exc.code in (401, 403):
                return {
                    "ok": False,
                    "status": "unauthorized",
                    "message": (
                        f"PAT rejected (HTTP {exc.code}) — verify fine-grained "
                        f"Actions: Read and write permission on {REPO}."
                    ),
                }
            err = redact_secrets(f"PAT check failed: HTTP {exc.code}")
            return {"ok": False, "status": "error", "message": err}
        except (URLError, TimeoutError, OSError, ValueError, json.JSONDecodeError) as exc:
            err = redact_secrets(f"PAT check failed: {exc}")
            _LOG.info("GitHub PAT check error: %s", err)
            return {"ok": False, "status": "error", "message": err}

        if status_code != 200:
            return {
                "ok": False,
                "status": "error",
                "message": f"PAT check returned HTTP {status_code}.",
            }
        data = payload if isinstance(payload, dict) else {}
        return {
            "ok": True,
            "status": "ok",
            "workflow": str(data.get("name") or DAILY_SCAN_WORKFLOW),
            "state": str(data.get("state") or "active"),
            "message": "PAT verified against GitHub Actions workflow endpoint (read-only check).",
        }

    def _github_request(
        self,
        url: str,
        *,
        method: str = "GET",
        token: str | None = None,
        body: dict[str, Any] | None = None,
    ) -> tuple[int, dict[str, Any] | None]:
        safe_url = validate_github_api_url(url)
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "Praecursor-EGX-Desktop",
        }
        if token:
            headers["Authorization"] = f"Bearer {token}"

        data: bytes | None = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(body).encode("utf-8")

        req = Request(safe_url, data=data, headers=headers, method=method)
        with _open_request(req, self.timeout) as resp:
            status_code = int(getattr(resp, "status", 200) or 200)
            raw = resp.read(self.max_bytes + 1)
        if len(raw) > self.max_bytes:
            raise ValueError(f"GitHub Actions API response exceeded {self.max_bytes} bytes")
        if not raw:
            return status_code, None
        return status_code, json.loads(raw.decode("utf-8", errors="replace"))

    def check_active_db_writers(self) -> dict[str, Any]:
        """Inspect daily_scan.yml & model_learning.yml for active DB-mutating runs."""
        token: str | None = None
        try:
            token = self.load_pat()
        except Exception:
            token = None

        errors: list[str] = []
        for wf_file in DB_WRITER_WORKFLOWS:
            if self._cancel.is_set():
                return {"locked": False, "lock_reason": None, "active_run": None, "error": "Cancelled"}
            url = f"{API_BASE}/workflows/{wf_file}/runs?per_page=5"
            try:
                _status, payload = self._github_request(url, method="GET", token=token)
            except (HTTPError, URLError, TimeoutError, OSError, ValueError, json.JSONDecodeError) as exc:
                errors.append(redact_secrets(str(exc)))
                continue
            for run in (payload or {}).get("workflow_runs") or []:
                run_status = str(run.get("status") or "").lower()
                if run_status in ACTIVE_RUN_STATUSES:
                    active_run = {
                        "workflow": wf_file,
                        "run_id": int(run["id"]) if run.get("id") is not None else None,
                        "run_number": run.get("run_number"),
                        "run_name": run.get("name"),
                        "status": run_status,
                        "started_at": run.get("run_started_at") or run.get("created_at"),
                        "html_url": run.get("html_url"),
                    }
                    return {
                        "locked": True,
                        "lock_reason": "LOCKED // CLOUD WRITER ACTIVE",
                        "active_run": active_run,
                        "error": None,
                    }
        return {
            "locked": False,
            "lock_reason": None,
            "active_run": None,
            "error": errors[0] if errors else None,
        }

    def dispatch_daily_scan(self, dry_run: bool = False, *, force: bool = True) -> dict[str, Any]:
        """Verify collision lock and dispatch daily_scan.yml via GitHub workflow_dispatch."""
        if self._cancel.is_set():
            return {"state": "cancelled", "dispatched": False, "locked": False, "error": "Dispatch cancelled."}

        try:
            token = self.load_pat()
        except Exception as exc:
            err = redact_secrets(f"Stored PAT unreadable: {exc}")
            _LOG.warning("Failed to decrypt stored GitHub PAT: %s", err)
            return {"state": "pat_required", "dispatched": False, "locked": False, "error": err}

        if not token:
            return {
                "state": "pat_required",
                "dispatched": False,
                "locked": False,
                "error": "No GitHub fine-grained PAT stored for workflow_dispatch.",
            }

        collision = self.check_active_db_writers()
        if collision.get("locked") and isinstance(collision.get("active_run"), dict):
            active = collision["active_run"]
            wf = str(active.get("workflow") or DAILY_SCAN_WORKFLOW)
            run_id = active.get("run_id")
            mapped = map_jobs_to_stages([], run_status=str(active.get("status") or "in_progress"), dry_run=False, workflow=wf)
            return {
                "state": "locked",
                "dispatched": False,
                "locked": True,
                "lock_reason": "LOCKED // CLOUD WRITER ACTIVE",
                "active_run": active,
                "workflow": wf,
                "run_id": run_id,
                "run_number": active.get("run_number"),
                "run_name": active.get("run_name"),
                "status": active.get("status") or "in_progress",
                "conclusion": None,
                "dry_run": False,
                "started_at": active.get("started_at"),
                "html_url": active.get("html_url"),
                "progress": mapped["progress"],
                "stages": mapped["stages"],
                "active_stage_index": mapped["active_stage_index"],
                "telemetry_entries": mapped["telemetry_entries"],
                "error": None,
            }

        payload = {
            "ref": DISPATCH_REF,
            "inputs": {
                "scheduled": "false",
                "recovery": "false",
                "force": "true" if force else "false",
                "dry_run_telegram": "true" if dry_run else "false",
            },
        }
        dispatched_at = datetime.now(timezone.utc).isoformat()
        try:
            status_code, _body = self._github_request(
                DISPATCH_URL,
                method="POST",
                token=token,
                body=payload,
            )
            if status_code not in (200, 201, 202, 204):
                raise ValueError(f"Unexpected HTTP {status_code} from workflow_dispatch")
        except (HTTPError, URLError, TimeoutError, OSError, ValueError, json.JSONDecodeError) as exc:
            err = redact_secrets(str(exc))
            _LOG.info("Cloud scan dispatch failed: %s", err)
            return {
                "state": "error",
                "dispatched": False,
                "locked": False,
                "dry_run": bool(dry_run),
                "error": f"Cloud dispatch failed: {err}",
            }

        mapped = map_jobs_to_stages([], run_status="queued", dry_run=bool(dry_run), workflow=DAILY_SCAN_WORKFLOW)
        return {
            "state": "dispatched",
            "dispatched": True,
            "locked": False,
            "lock_reason": None,
            "workflow": DAILY_SCAN_WORKFLOW,
            "run_id": None,
            "status": "queued",
            "conclusion": None,
            "dry_run": bool(dry_run),
            "dispatched_at": dispatched_at,
            "started_at": dispatched_at,
            "progress": mapped["progress"],
            "stages": mapped["stages"],
            "active_stage_index": mapped["active_stage_index"],
            "telemetry_entries": [
                {
                    "timestamp": _format_utc_hms(dispatched_at),
                    "tag": "DISPATCH_POST",
                    "message": f"DISPATCHED {DAILY_SCAN_WORKFLOW} ({'DRY RUN' if dry_run else 'LIVE'}) ON REF {DISPATCH_REF}",
                    "status": "active",
                    "progress": 25.0,
                }
            ],
            "error": None,
        }

    def poll_run_progress(
        self,
        *,
        run_id: int | None = None,
        workflow: str = DAILY_SCAN_WORKFLOW,
        dispatched_after: str | None = None,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        """Poll GitHub Actions run + job steps and map progress onto the 5 visual stages."""
        if self._cancel.is_set():
            return {"state": "cancelled", "workflow": workflow, "run_id": run_id, "error": "Polling cancelled."}

        token: str | None = None
        try:
            token = self.load_pat()
        except Exception:
            token = None

        try:
            if run_id is None:
                _sc, runs_payload = self._github_request(
                    f"{API_BASE}/workflows/{workflow}/runs?per_page=8",
                    method="GET",
                    token=token,
                )
                candidates = (runs_payload or {}).get("workflow_runs") or []
                after_dt = _parse_iso_utc(dispatched_after)
                chosen: dict[str, Any] | None = None
                for candidate in candidates:
                    if str(candidate.get("event") or "") != "workflow_dispatch":
                        continue
                    c_dt = _parse_iso_utc(candidate.get("created_at"))
                    if after_dt is not None and c_dt is not None and (after_dt - c_dt).total_seconds() > 20.0:
                        continue
                    chosen = candidate
                    break
                if chosen is None:
                    for candidate in candidates:
                        if str(candidate.get("status") or "").lower() in ACTIVE_RUN_STATUSES:
                            chosen = candidate
                            break
                if chosen is None:
                    mapped = map_jobs_to_stages([], run_status="queued", dry_run=bool(dry_run), workflow=workflow)
                    return {
                        "state": "queued",
                        "workflow": workflow,
                        "run_id": None,
                        "status": "queued",
                        "conclusion": None,
                        "dry_run": bool(dry_run),
                        "locked": False,
                        "lock_reason": None,
                        "started_at": dispatched_after,
                        "progress": mapped["progress"],
                        "stages": mapped["stages"],
                        "active_stage_index": mapped["active_stage_index"],
                        "telemetry_entries": mapped["telemetry_entries"],
                        "error": None,
                    }
                run_id = int(chosen["id"])

            _sc_run, run_obj = self._github_request(f"{API_BASE}/runs/{int(run_id)}", method="GET", token=token)
            run_data = run_obj or {}
            _sc_jobs, jobs_obj = self._github_request(
                f"{API_BASE}/runs/{int(run_id)}/jobs?per_page=20",
                method="GET",
                token=token,
            )
            jobs = list((jobs_obj or {}).get("jobs") or [])
        except (HTTPError, URLError, TimeoutError, OSError, ValueError, json.JSONDecodeError) as exc:
            err = redact_secrets(str(exc))
            _LOG.info("Cloud scan poll error: %s", err)
            return {
                "state": "error",
                "workflow": workflow,
                "run_id": run_id,
                "dry_run": bool(dry_run),
                "error": f"GitHub Actions poll unavailable: {err}",
            }

        run_status = str(run_data.get("status") or "queued").lower()
        run_conclusion = str(run_data.get("conclusion") or "").lower() or None
        mapped = map_jobs_to_stages(
            jobs,
            run_status=run_status,
            run_conclusion=run_conclusion,
            dry_run=bool(dry_run),
            workflow=workflow,
        )
        is_active = run_status in ACTIVE_RUN_STATUSES
        is_locked = is_active and workflow != DAILY_SCAN_WORKFLOW
        state_name = "completed" if run_status == "completed" else ("locked" if is_locked else ("running" if run_status == "in_progress" else "queued"))
        return {
            "state": state_name,
            "workflow": workflow,
            "run_id": int(run_id),
            "run_number": run_data.get("run_number"),
            "run_name": run_data.get("name"),
            "status": run_status,
            "conclusion": run_conclusion,
            "dry_run": bool(dry_run),
            "locked": is_locked,
            "lock_reason": "LOCKED // CLOUD WRITER ACTIVE" if is_locked else None,
            "started_at": run_data.get("run_started_at") or run_data.get("created_at") or dispatched_after,
            "html_url": run_data.get("html_url"),
            "progress": mapped["progress"],
            "stages": mapped["stages"],
            "active_stage_index": mapped["active_stage_index"],
            "telemetry_entries": mapped["telemetry_entries"],
            "error": None,
        }
