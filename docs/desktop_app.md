# Praecursor Native Windows Desktop Application

## Architecture Overview
Praecursor Desktop (`Praecursor.exe`, v0.5.0) is a genuine native Windows desktop application built with Python and **PySide6 / Qt 6 Widgets** (`src/praecursor/desktop/`).

- **No browser / Chromium / WebEngine wrapper**: All UI chrome, tables, command palette, access dialog, and OHLCV candlestick+volume financial charts (`QPainter`) render natively.
- **Monochrome Charcoal & Silver Visual System**: Graphite dark workspace shell paired with a `#E5E5E5` high-contrast pale plot canvas (`src/praecursor/desktop/theme.py`).
- **Cloud-first Read-Only Projections**: Consumes GitHub Release assets via `WorkspaceFeed` (`workspace_snapshot.py`) and `NewsFeed` (`news.py`) in background `QThreadPool` workers (`controllers/workspace.py`). Opening or refreshing (`F5`) never launches local scanning, model training, or Chromium processes.
- **Persistent User Storage**: Settings, redacted rotating logs, snapshot/news caches, and exported charts/bundles are stored under `%LOCALAPPDATA%\Praecursor\` (overridable via `PRAECURSOR_DATA_DIR`), never inside Program Files or the packaged bundle.

## Workspaces (`Ctrl+1` .. `Ctrl+7`)
1. **Overview (`Ctrl+1`)**: Tracked universe KPIs, Original Top Five shortlist cards, recent disclosures, and latest headlines.
2. **Candidates (`Ctrl+2`)**: Filterable signal table (`Top 5 Shortlist` | `Eligible` | `All Signals`), interactive `#E5E5E5` candlestick+volume chart (`20D/60D/120D`, `Shadow plan`, `Outcome review`, keyboard crosshair, `Table`, PNG export), and Sections A–F plan inspector.
3. **Prediction History (`Ctrl+3`)**: Frozen historical predictions verified against outcomes, outcome status filters, historical chart cutoff verification, and formula-safe CSV / JSON exports.
4. **Research (`Ctrl+4`)**: `Performance`, `Models`, and `Experiments` tabs keeping active scoring strictly separated from `indicator-study-v1` and shadow studies.
5. **News (`Ctrl+5`)**: Official EGX notices and personal-use RSS items with Arabic RTL support, explicit Local AI vs Cloud vs Publisher snippet labels, and safe external link opening.
6. **Operations (`Ctrl+6`)**: Read-only GitHub Actions workflow table with `Africa/Cairo` schedule windows and redacted desktop sync logs.
7. **Settings & About (`Ctrl+7`)**: Layout density (`compact`, `standard`, `comfortable`), text scale, hit target sizing, cache management, opt-in notifications, redacted support diagnostic bundle export, and third-party Qt notices.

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
