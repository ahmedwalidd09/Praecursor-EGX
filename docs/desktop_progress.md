# Praecursor Native Desktop Implementation Ledger

Status: **Complete (Phases 0–5 verified)**
Target Version: `0.5.0`

## Delivered Artifacts
- **Native Executable (Portable One-Dir Windowed Bundle)**: `dist/Praecursor/Praecursor.exe` (`147.4 MB`, zero WebEngine/Chromium, zero PyTorch/XGBoost/LightGBM, zero bundled secrets/DBs)
- **Desktop & Start Menu Shortcuts**:
  - `C:\Users\moody\OneDrive\Desktop\Praecursor EGX.lnk -> C:\Users\moody\Documents\Codex\Praecursor-EGX\dist\Praecursor\Praecursor.exe`
  - `C:\Users\moody\AppData\Roaming\Microsoft\Windows\Start Menu\Programs\Praecursor\Praecursor.lnk`
  - Preserved `Windows Diagnostics Hub.lnk` untouched.
- **Screenshots (`outputs/desktop/`)**:
  - `packaged_running.png`: Real Windows OS capture (`1376x899`) of running `Praecursor.exe`
  - `overview.png`, `candidates.png`, `candidates_compact.png` (`980x660` auto-collapsed rail), `history.png`, `research.png`, `news.png`, `operations.png`, `settings.png`

## Completed Phases
- **Phase 0 (Repo Prep & Isolation)**:
  - Deferred `scikit-learn` import inside `src/praecursor/ml/rolling.py` so workspace snapshot projections stay lightweight.
  - Added explicit `license_path` support in `src/praecursor/security/access_gate.py` so packaged installs persist device authorization under `%LOCALAPPDATA%\Praecursor\settings\whitelist.lic`.
  - Extended `src/praecursor/reporting/workspace_snapshot.py` (`MAX_CHART_SYMBOLS=40`, `MAX_CHART_BARS=120`) with `chart_series()` OHLCV projections and local fallback series.
  - Created isolated build/test venv `.venv-desktop` (`PySide6 6.12.0`, `PyInstaller 6.22.3`, `pytest 9.2.0`).
- **Phase 1 (Native Shell & Services)**:
  - Implemented `src/praecursor/desktop/theme.py` (exact monochrome graphite/silver tokens, `#E5E5E5` plot palette, WCAG contrast helper, Windows high-contrast fallback, density & text scaling).
  - Implemented monochrome icons (`resources/icons.py`, `praecursor.ico`), atomic/recoverable settings + redacted rotating logs (`services/settings.py`), off-thread cloud/cache services (`services/workspace.py`, `services/news.py`, `services/operations.py`), coalesced `QThreadPool` controller (`controllers/workspace.py`), collapsible rail with hysteresis (`navigation_rail.py`), `Ctrl+K` palette (`command_palette.py`), and native fail-closed Access Gate (`access_dialog.py`).
  - Configured single-instance `QLocalServer` focus handoff, Windows `SetCurrentProcessExplicitAppUserModelID`, and clean shutdown (`app.py`, `main_window.py`, `cli/desktop.py`).
- **Phase 2 (Primary Research Journey)**:
  - Built `CandidatesTableModel` / `HistoryTableModel` with numeric `SORT_ROLE` and formula-injection-safe CSV/JSON exports (`models/candidates.py`, `models/history.py`).
  - Built native `QPainter` monochrome candlestick+volume `PriceChartWidget` (`widgets/price_chart.py`) supporting gap markers, `20D/60D/120D` windows, pan/zoom/reset, keyboard cursor + `Escape`, hidden-by-default shadow plans, historical cutoff `"Outcome review"`, accessible OHLCV table toggle, and PNG export.
  - Built `OverviewPage`, `CandidatesPage` (splitter master-detail + Sections A–F inspector), and `HistoryPage`.
- **Phase 3 (Secondary Operational & Research Workspaces)**:
  - Built `ResearchPage` (`Performance` | `Models` | `Experiments` tabs keeping active scoring separate from `indicator-study-v1`), `NewsPage` (Arabic RTL alignment, Local AI vs Cloud vs Publisher labels, safe external links), `OperationsPage` (7 GitHub Actions workflows in `Africa/Cairo` + redacted log viewer), and `SettingsPage` (density/scale/hit-targets, cache folder & confirmed clear, opt-in notifications, previewed redacted diagnostic bundle export, About/LGPLv3 notices).
- **Phase 4 & 5 (Testing, Packaging & CI)**:
  - Desktop test suite `tests/desktop/` (13 tests): **13 passed in 10.26s, exit code 0**.
  - Packaged `Praecursor.exe` verified from `C:\Windows\System32` CWD, a temporary path with spaces (`%TEMP%\Praecursor Test Dir`), fail-closed Access Gate under isolated fresh `PRAECURSOR_DATA_DIR`, single-instance focus handoff (`exit 0`), and clean `WM_CLOSE` teardown (`exit 0`, ~99.7 MB working set).
  - Added `.github/workflows/desktop_checks.yml`, `packaging/desktop/praecursor.spec`, `packaging/desktop/THIRD_PARTY_NOTICES.txt`, `tools/build_desktop.ps1`, and `docs/desktop_app.md`.
