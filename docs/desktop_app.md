# Praecursor Native Windows Desktop Application

## Architecture Overview
Praecursor Desktop (`Praecursor.exe`, v0.6.0) is a genuine native Windows desktop application built with Python and **PySide6 / Qt 6 Widgets** (`src/praecursor/desktop/`).

- **No browser / Chromium / WebEngine wrapper**: All UI chrome, tables, command palette, access dialog, and OHLCV candlestick+volume financial charts (`QPainter`) render natively.
- **Monochrome Charcoal & Silver Visual System**: Graphite dark workspace shell paired with a `#E5E5E5` high-contrast pale plot canvas (`src/praecursor/desktop/theme.py`).
- **Cloud-first Read-Only Projections**: Consumes GitHub Release assets via `WorkspaceFeed` (`workspace_snapshot.py`) and `NewsFeed` (`news.py`) in background `QThreadPool` workers (`controllers/workspace.py`). Opening or refreshing (`F5`) never launches local scanning, model training, or Chromium processes.
- **Persistent User Storage**: Settings, redacted rotating logs, snapshot/news caches, and exported charts/bundles are stored under `%LOCALAPPDATA%\Praecursor\` (overridable via `PRAECURSOR_DATA_DIR`), never inside Program Files or the packaged bundle.

## Workspaces (`Ctrl+1` .. `Ctrl+7`)
1. **Overview (`Ctrl+1`)**: Tracked universe KPIs, Original Top Five shortlist cards (observed currency & adaptive precision), recent disclosures, and latest headlines.
2. **Candidates (`Ctrl+2`)**: Filterable signal table (`Top 5 Shortlist` | `Eligible` | `All Signals`) with horizon toggle (`Next session` | `20 sessions`), interactive `#E5E5E5` candlestick+volume chart (`20D/60D/120D`, `Shadow plan`, `Outcome review`, keyboard crosshair, `Table`, PNG export), and Sections A–F plan inspector distinguishing shortlist eligibility from paper scenario eligibility.
3. **Prediction History (`Ctrl+3`)**: Immutable historical predictions verified against outcomes (`Target touched` / `Target not touched` / `Pending` / `Unresolved evidence` kept distinct from trade scenario categories), decision-time cutoff chart by default (`Outcome review` opt-in for target-session/later bars), and formula-safe CSV / JSON exports.
4. **Research (`Ctrl+4`)**: `Performance`, `Models`, and `Experiments` tabs keeping active scoring strictly separated from `indicator-study-v1`, adaptive excursion shadow trials, and disclosure event studies, grouped by selection policy.
5. **News (`Ctrl+5`)**: Official EGX notices and personal-use RSS items with Arabic RTL support, `summary_kind`-driven provenance labels (`Official notice excerpt`, `Official notice — title only`, `Publisher headline/excerpt — stored on this device`, `Cloud topic / link index`), and safe external link opening.
6. **Operations (`Ctrl+6`)**: Read-only GitHub Actions workflow table with UTC→`Africa/Cairo` target windows (EET/EEST DST and day-rollover aware), observed run IDs/commits/conclusions, separate market-output freshness vs device-sync status, and redacted desktop sync logs.
7. **Settings & About (`Ctrl+7`)**: Layout density (`compact`, `standard`, `comfortable`), text scale, hit target sizing, cache management, opt-in notifications, opt-in read-only GitHub Release update check (`ReleaseUpdateService` — manual `"Check for Updates"` or optional on-launch check, strict `vX.Y.Z` vs `app_version()`, strict `https://github.com/ahmedwalidd09/Praecursor-EGX/releases/...` link validation, zero auto-download/execution), redacted support diagnostic bundle export, and third-party Qt notices.

## Device Authorization & Offline Behavior
- **Authorization Boundary**: Every launch checks a hardware-signed license at `%LOCALAPPDATA%\Praecursor\settings\whitelist.lic` (with validated one-time migration from `data\whitelist.lic` when running without `PRAECURSOR_DATA_DIR`). Unapproved installations present a native Telegram PIN approval dialog with request throttling and clear recovery instructions without bundled credentials or repo DB fallbacks.
- **Offline & Bounded Cache**: On startup, cached snapshots are re-validated through `workspace_snapshot.decode()` (schema, date, size, and finite-number bounds) before display. Corrupt or invalid caches are safely ignored. Stale, partial, and unavailable sync states are surfaced explicitly in the session strip and status bar without blocking window shutdown. Optional GitHub Release update checks (`releases/latest`) run under a bounded `<=10s` timeout and `256 KiB` response cap, failing quietly to `Offline / Unable to check` without blocking startup or shutdown.

## Keyboard Shortcuts
- `Ctrl+K`: Quick Switcher (workspaces, EGX symbols, safe actions)
- `Ctrl+F`: Focus filter/search inside active workspace
- `Ctrl+1`..`Ctrl+7`: Switch directly to workspaces 1–7
- `F5`: Coalesced cloud/cache view refresh
- `Alt+Left`: Back in workspace history
- `Left` / `Right` / `Home` / `End` / `Escape` (on chart): Navigate OHLCV bar cursor or clear crosshair

## Development, Testing & Windows Packaging
```powershell
# Run desktop unit, accessibility, chart, and smoke tests
.\.venv-desktop\Scripts\python.exe -m pytest tests/desktop -v

# Launch directly from the isolated desktop venv
.\.venv-desktop\Scripts\python.exe -m praecursor.desktop

# Build native Windows one-dir package (dist\Praecursor\Praecursor.exe)
powershell -ExecutionPolicy Bypass -File .\tools\build_desktop.ps1

# Install desktop and Start Menu shortcut pointing to Praecursor.exe
powershell -ExecutionPolicy Bypass -File .\tools\install_desktop.ps1
```
