# Praecursor-EGX Workspace Rules

## Authoritative Paths & Knowledge Hub
- Repo root: `C:\Users\moody\Documents\Codex\Praecursor-EGX`
- Obsidian Knowledge Hub: `C:\Users\moody\Documents\ObsidianVault\10 - Projects\Praecursor-EGX\Praecursor-EGX.md`
  - At the start of Praecursor sessions, consult the Obsidian hub (`Release Ledger & Open Gates.md`, `Incidents & Diagnostics Log.md`, `Decisions (ADRs).md`) via the `obsidian-vault` MCP before re-scanning from scratch.
  - After major releases, fixes, or diagnostics, update `Release Ledger & Open Gates.md` or `Incidents & Diagnostics Log.md` in Obsidian.
  - Never copy source code, `.venv*`, `dist/`, `build/`, `models/`, SQLite `.db` files, or credentials/secrets into Obsidian.

## Standard Commands (Windows)
- Desktop tests (isolated venv): `.\.venv-desktop\Scripts\python.exe -m pytest tests/desktop -v`
- Engine tests: `python -m pytest tests --ignore=tests/desktop -q`
- Build portable Windows desktop bundle: `powershell -ExecutionPolicy Bypass -File .\tools\build_desktop.ps1`
- Install Windows shortcuts: `powershell -ExecutionPolicy Bypass -File .\tools\install_desktop.ps1`

## Non-Negotiable Architecture & Security Boundaries
- **Native Desktop App (`Praecursor.exe`)**: PySide6 / Qt 6 Widgets with custom `QPainter` candlestick+volume charts (Tactical Obsidian `#050505` default + optional Paper Silver `#E5E5E5` mode) and monochrome graphite/silver tokens. Never introduce Chromium, QtWebEngine, local HTTP server launches, PyTorch, XGBoost, or LightGBM into the desktop bundle.
- **Strict Production Authorization**: Every real desktop launch enforces hardware-signed `%LOCALAPPDATA%\Praecursor\settings\whitelist.lic` (or validated migration from `data\whitelist.lic`). Never reintroduce `PRAECURSOR_BYPASS_GATE`; desktop tests use DI hooks (`access_checker`, `gate_factory`) in `praecursor.desktop.app.main`.
- **Cloud-First Read-Only Projection**: Desktop reads `db-latest` / `models-latest` under bounded deadlines (`120s`), validates caches through `workspace_snapshot.decode()`, never deserializes remote model pickles, and never mutates local SQLite DBs on launch/refresh.
- **Research & Data Integrity**:
  - Real saved records only — missing or conflicting evidence stays explicitly unresolved.
  - Keep `Target touched` (`Target touched` / `Target not touched`) strictly separate from trade execution scenarios (`outcome_category()`).
  - Default Prediction History charts to decision-time `feature_session` (`Outcome review` opt-in).
  - Keep shadow trials (`indicator-study-v1`, `structure-excursion-shadow-1`, sequential filter trials, disclosure event study) strictly separate from live scoring.
  - Do not alter `OpportunityScorer` weights (`55` components, `MAX_SCORE = 170.0`) or `FEATURE_VERSION = "3"` (`35` features) unless 40 / 60 / 140 mature session gates explicitly pass.

## Repository Hygiene
- Never stage or commit `.env`, `config/telegram.json`, `*.lic`, `database/*.db`, or personal Telegram chat IDs.
- Preserve unrelated dirty files (such as `data/scan_status.json`) unless explicitly asked to modify them.
- Update `docs/desktop_progress.md` and `docs/desktop_app.md` when shipping desktop changes.

## Small changes and compact output
- Reuse existing project code, the standard library and installed dependencies before adding complexity. Keep tests, validation and error handling intact.
- Start with CodeGraph and the relevant files. Use `python tools/dev.py status` and `python tools/dev.py test tests/test_<area>.py` for short output. With no file, `test` uses testmon when installed. Always run the full sign-off suites below before shipping.
- Prefer `rtk git log` and `rtk git diff` for orientation when RTK is installed. Review the actual diff before publishing. Keep write commands unwrapped.
- For a failing PR, inspect only the failed step and summarize the failing assertion, job URL and test. See docs/development.md for optional tools.

## Fast-Path Execution Protocol
- **Turn-1 Orientation**: Read the Obsidian hub (`Phase 6 Roadmap.md`, `Release Ledger & Open Gates.md`) and `codegraph` skill (`SKILL.md` / `praecursor_egx_graph.md`) in parallel before searching the codebase.
- **Parallel Batching**: Batch independent file reads, Obsidian lookups, and read-only shell commands into a single turn.
- **Fast Verification Ladder**:
  - Inner loop: targeted pytest files (`python -m pytest tests/test_<area>.py -q`, ~2.4s collect) or targeted desktop tests (`.\.venv-desktop\Scripts\python.exe -m pytest tests/desktop/<file>.py -q`).
  - Desktop sign-off: `.\.venv-desktop\Scripts\python.exe -m pytest tests/desktop -v` (~16s).
  - Engine sign-off: `python -m pytest tests --ignore=tests/desktop -q` (~3 min; reserve for pre-ship verification of engine/reporting/scoring/ML changes, never inner loops).
- **Git & CI Fast Paths**: Repo `.git/config` sets `http.sslBackend=openssl`, `core.fsmonitor=true`, `core.untrackedCache=true`, and `fetch.prune=true`; when `gh` is unauthenticated, query GitHub Actions via `Invoke-RestMethod` on `https://api.github.com/repos/ahmedwalidd09/Praecursor-EGX/actions/...` with `-Headers @{"User-Agent"="praecursor-ci-check"}`. Never use shell `sleep` loops for polling.
- **Phase 6 Hot File Map (Steps 2–5)**:
  - Step 2 (Snapshot `<2s` sync): `.github/workflows/daily_scan.yml`, `.github/workflows/model_learning.yml`, `src/praecursor/reporting/workspace_snapshot.py`, `src/praecursor/desktop/services/workspace.py`, `tests/test_workspace_snapshot.py`.
  - Step 3 (Cron drift): `.github/workflows/daily_scan.yml`, `.github/workflows/model_learning.yml`, `.github/workflows/automation_watchdog.yml`, `tools/automation_watchdog.py`.
  - Step 4 (Cleanup): `src/praecursor/ml/kronos_forecaster.py`, `tools/predict_kronos.py`, `src/praecursor/cli/dashboard.py`, `tools/`, `src/praecursor/desktop/main_window.py`.
  - Step 5 (Data quality): `src/praecursor/storage/schema.py`, `src/praecursor/consensus/price_consensus.py`, `config/`.
