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
- **Native Desktop App (`Praecursor.exe`)**: PySide6 / Qt 6 Widgets with custom `QPainter` `#E5E5E5` candlestick+volume charts and monochrome graphite/silver tokens. Never introduce Chromium, QtWebEngine, local HTTP server launches, PyTorch, XGBoost, or LightGBM into the desktop bundle.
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
