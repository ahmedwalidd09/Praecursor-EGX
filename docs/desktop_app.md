# Praecursor Native Windows Desktop Application

## Architecture Overview
Praecursor Desktop (`Praecursor.exe`, v0.7.0) is a genuine native Windows desktop application built with Python and **PySide6 / Qt 6 Widgets** (`src/praecursor/desktop/`).

- **No browser / Chromium / WebEngine wrapper**: All UI chrome, tables, command palette, access dialog, and OHLCV candlestick+volume financial charts (`QPainter`) render natively.
- **Tactical Monochrome FUI Visual System**: Pitch-black (`#000000`) & obsidian (`#070707`/`#0E0E0E`) workspace shell, `#F5F5F5` solid-white chamfered headers & hazard stripes (`src/praecursor/desktop/theme.py`, `widgets/fui_primitives.py`, `widgets/fui_wireframe.py`), paired with Tactical Obsidian (`#050505`) candlestick+volume charts by default and an optional Paper Silver (`#E5E5E5`) plot mode in Settings.
- **Cloud-first Read-Only Projections**: Consumes GitHub Release assets via `WorkspaceFeed` (`workspace_snapshot.py`) and `NewsFeed` (`news.py`) in background `QThreadPool` workers (`controllers/workspace.py`). Opening or refreshing (`F5`) never launches local scanning, model training, or Chromium processes.
- **Persistent User Storage**: Settings, redacted rotating logs, snapshot/news caches, and exported charts/bundles are stored under `%LOCALAPPDATA%\Praecursor\` (overridable via `PRAECURSOR_DATA_DIR`), never inside Program Files or the packaged bundle.

## Workspaces (`Ctrl+1` .. `Ctrl+7`)
1. **Overview (`Ctrl+1`)**: Tracked universe KPIs, `Wireframe3DWidget("sphere_grid")` + `HarmonicWaveWidget` market regime visualizer, Original Top Five `ChamferedFrame` shortlist cards (observed currency & adaptive precision), recent disclosures, and compact Launch Bay status.
2. **Candidates (`Ctrl+2`)**: Filterable `SIGNAL_MATRIX` (`Top 5 Shortlist` | `Eligible` | `All Signals`) with `LBracketSelectionDelegate` inline `SegmentedBar` meters, horizon toggle (`Next session` | `20 sessions`), interactive candlestick+volume HUD (`20D/60D/120D`, `Shadow plan`, `Outcome review`, keyboard crosshair, `Table`, PNG export), and Sections A–F plan inspector (`RadialArcGauge` `/ 170` + `Wireframe3DWidget("terrain_mesh")`) distinguishing shortlist eligibility from paper scenario eligibility.
3. **Prediction History (`Ctrl+3`)**: Immutable historical predictions verified against outcomes (`Target touched` / `Target not touched` / `Pending` / `Unresolved evidence` kept distinct from trade scenario categories), decision-time cutoff chart by default (`Outcome review` opt-in for target-session/later bars), and formula-safe CSV / JSON exports.
4. **Research (`Ctrl+4`)**: `ChamferedFrame` KPI summary + `Wireframe3DWidget("terrain_mesh")` evidence surface, `40` / `60` / `140` Maturity Gate `RadialArcGauge` + `SegmentedBar` tier cards, and `Performance`, `Models`, and `Experiments` tabs keeping active scoring strictly separated from `indicator-study-v1`, adaptive excursion shadow trials, sequential filter trials, and disclosure event studies.
5. **News (`Ctrl+5`)**: `ChamferedFrame` master/detail reader (`INTEL_FEED` + `DISPATCH_DETAIL`) with Arabic RTL `QTextOption` rendering and diacritic headroom, `summary_kind`-driven `SourceBadge` provenance labels (`Official notice excerpt`, `Official notice — title only`, `Publisher headline/excerpt — stored on this device`, `Cloud topic / link index`), and safe external link opening.
6. **Operations (`Ctrl+6`)**: Sample 3 **Cloud Scan Launch Console** (`MissileLaunchConsole`) + GitHub Actions workflow schedule & telemetry workspace:
   - **Tactical Missile-Firing Console**: Animated hinged diagonal-striped safety cover (`COVER: CLOSED / SAFE` → `COVER: OPEN / ARMED`), mechanically interlocked **`FIRE NEW SCAN`** trigger button, **`DRY RUN` / `LIVE`** rocker switch, bold stencil `HH:MM:SS` elapsed clock, diagonal-striped dispatch warning badge, segmented progress bar + animated chevron stream, and 5 horizontal circuit-connected stage boxes (`01 DB RESTORE` → `02 PRICE CONSENSUS` → `03 55-FACTOR SCORE` → `04 SNAPSHOT GZ` → `05 TELEGRAM`).
   - **Windows DPAPI Encrypted PAT & Collision Lock**: Optional user-supplied fine-grained GitHub PAT (`Actions: Read and write` on `ahmedwalidd09/Praecursor-EGX`) encrypted via Windows `CryptProtectData` at `%LOCALAPPDATA%\Praecursor\settings\gh_dispatch.bin` (never plaintext JSON, never logged, stripped by `redact_secrets()`). Pre-flight collision lock checks active `daily_scan.yml` and `model_learning.yml` DB writers (`LOCKED // CLOUD WRITER ACTIVE`) and attaches directly to live progress polling instead of dispatching duplicates. Live scan completion automatically triggers a `<2s` snapshot refresh.
   - **Schedule & Live Telemetry Split**: `WORKFLOW_SCHEDULE // AFRICA/CAIRO` table (UTC→`Africa/Cairo` DST and day-rollover aware) paired with `LIVE_TELEMETRY_LOG` (real step stream + redacted `desktop.log` toggle + `Wireframe3DWidget("torus")`), plus separate market-output freshness vs device-sync status.
7. **Settings & About (`Ctrl+7`)**: Chamfered configuration workspace covering layout density (`compact`, `standard`, `comfortable`), text scale, `Chart plot mode` (`Tactical Obsidian #050505` vs `Paper Silver #E5E5E5`), `Reduced Motion` toggle, hit target sizing, DPAPI **Cloud Dispatch PAT** (`Save Encrypted PAT`, `Test PAT`, `Clear PAT` with zero plaintext echo), cache management, opt-in notifications, opt-in read-only GitHub Release update check (`ReleaseUpdateService` — manual `"Check for Updates"` or optional on-launch check, strict `vX.Y.Z` vs `app_version()`, strict `https://github.com/ahmedwalidd09/Praecursor-EGX/releases/...` link validation, zero auto-download/execution), redacted support diagnostic bundle export, and third-party Qt notices.

## Device Authorization & Offline Behavior
- **Authorization Boundary**: Every launch checks a hardware-signed license at `%LOCALAPPDATA%\Praecursor\settings\whitelist.lic` (with validated one-time migration from `data\whitelist.lic` when running without `PRAECURSOR_DATA_DIR`). Unapproved installations present a monochrome Sample-3 `AccessGateDialog` ("Praecursor — Device Authorization") for Telegram PIN approval with 30s request throttling and clear recovery instructions without bundled credentials or repo DB fallbacks.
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
