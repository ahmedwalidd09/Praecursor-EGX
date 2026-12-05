# Praecursor Native Desktop Implementation Ledger

Status: **Shipped `v0.6.0` on `main` & GitHub Releases**
Target Version: `0.6.0`
Shipped Commits: `ca59667` (`v0.5.0` desktop release acceptance fixes & CI packaging), `2b77733` (workspace rules, `.gitignore` hardening, `codegraph` refresh, scratch cleanup), `eef39f5` (Phase 6 Step 2 pre-projected `workspace-snapshot.json.gz` builder, workflow publishing, and SHA-256-verified snapshot-first sync), `12e1d5e` (Phase 6 Step 3 cron drift pinger, preflight dedup, tightened watchdog), `a81e2b6` (Phase 6 Step 4 dead Kronos/tools/dashboard cleanup + codegraph refresh), `5223e99` (compact `980x660` scrollbar overlap fix + tagged Windows release zip CI packaging), `4ff67a1` (Phase 6 Step 5 verified EGX closures, corporate actions support, currency/conflict hardening), `74ad2e0` (`weekly_review.yml` snapshot publishing + `0.6.0` version bump), `7d11851` (vendored MIT `tvDatafeed` client after upstream `rongardF/tvdatafeed` 404), `ef0c95f` (`GH_REPO` context fix for `publish-windows-release` in `desktop_checks.yml`)

## Delivered Artifacts
- **Tagged GitHub Release (`v0.6.0`, published `2026-12-05T18:44:07Z`)**:
  - **Release URL**: [`v0.6.0`](https://github.com/ahmedwalidd09/Praecursor-EGX/releases/tag/v0.6.0)
  - **`Praecursor-v0.6.0-win64.zip`**: `66,628,770` bytes (`sha256:0d1d1d8cc9f671e31bb8cb5bdf00890ac32697bcdd807cbc6a53574c963c8f05`)
  - **`SHA256SUMS.txt`**: `188` bytes (`sha256:df7557f29f1264b481cf6da500414ccb2c95b8a852ed35dd0d488ee96053f5b7`)
- **Remote Windows CI Build & Artifacts (Latest — `v0.6.0` `ef0c95f`)**:
  - **Workflow Run (Tag `v0.6.0`)**: `Desktop Verification CI` run [`47555208213`](https://github.com/ahmedwalidd09/Praecursor-EGX/actions/runs/47555208213) (`head_sha`: `ef0c95f48b4878d8e9ec9dff8005534cf012b5ce`, `conclusion`: `success`; `desktop-build-and-test` job [`145783754813`](https://github.com/ahmedwalidd09/Praecursor-EGX/actions/runs/47555208213/job/145783754813) + `publish-windows-release` job [`145784488287`](https://github.com/ahmedwalidd09/Praecursor-EGX/actions/runs/47555208213/job/145784488287))
  - **Workflow Runs (`main`)**: `Desktop Verification CI` run [`47555198212`](https://github.com/ahmedwalidd09/Praecursor-EGX/actions/runs/47555198212) (`conclusion`: `success`) and `Praecursor Checks` run [`47555198195`](https://github.com/ahmedwalidd09/Praecursor-EGX/actions/runs/47555198195) (`conclusion`: `success`)
  - **Uploaded Artifacts**:
    - Portable bundle: `praecursor-windows-desktop-ef0c95f48b4878d8e9ec9dff8005534cf012b5ce` (Artifact ID `15947257186`, `66,357,905` bytes compressed, [Download / Inspect in Run Artifacts](https://github.com/ahmedwalidd09/Praecursor-EGX/actions/runs/47555208213/artifacts/15947257186))
    - Release zip + checksums (`Praecursor-v0.6.0-win64.zip` + `SHA256SUMS.txt`): `praecursor-windows-release-zip-ef0c95f48b4878d8e9ec9dff8005534cf012b5ce` (Artifact ID `15948055156`, `66,339,823` bytes compressed, [Download / Inspect in Run Artifacts](https://github.com/ahmedwalidd09/Praecursor-EGX/actions/runs/47555208213/artifacts/15948055156))
- **Remote Windows CI Build & Artifact (Phase 6 Step 4 `5223e99`)**:
  - **Workflow Run**: `Desktop Verification CI` run [`47353042653`](https://github.com/ahmedwalidd09/Praecursor-EGX/actions/runs/47353042653) (job [`145110218612`](https://github.com/ahmedwalidd09/Praecursor-EGX/actions/runs/47353042653/job/145110218612), `head_sha`: `5223e992e7c4ff5d65f9c0cabe4e66ee4975ebfd`, `conclusion`: `success`)
  - **Uploaded Artifacts**:
    - Portable bundle: `praecursor-windows-desktop-5223e992e7c4ff5d65f9c0cabe4e66ee4975ebfd` (Artifact ID `15851041892`, `66,343,714` bytes compressed, [Download / Inspect in Run Artifacts](https://github.com/ahmedwalidd09/Praecursor-EGX/actions/runs/47353042653/artifacts/15851041892))
    - Release zip + checksums (`Praecursor-v0.5.0-win64.zip` + `SHA256SUMS.txt`): `praecursor-windows-release-zip-5223e992e7c4ff5d65f9c0cabe4e66ee4975ebfd` (Artifact ID `15852000168`, `66,326,427` bytes compressed, [Download / Inspect in Run Artifacts](https://github.com/ahmedwalidd09/Praecursor-EGX/actions/runs/47353042653/artifacts/15852000168))
- **Remote Windows CI Build & Artifact (Phase 6 Step 2 `eef39f5`)**:
  - **Workflow Run**: `Desktop Verification CI` run [`47343826369`](https://github.com/ahmedwalidd09/Praecursor-EGX/actions/runs/47343826369) (job [`145078212515`](https://github.com/ahmedwalidd09/Praecursor-EGX/actions/runs/47343826369/job/145078212515), `head_sha`: `eef39f50d49bbfa4c29a1c5959d3bc14a7fbe102`, `conclusion`: `success`)
  - **Uploaded Artifact**: `praecursor-windows-desktop-eef39f50d49bbfa4c29a1c5959d3bc14a7fbe102` (Artifact ID `15847376283`, `67,108,623` bytes compressed, [Download / Inspect in Run Artifacts](https://github.com/ahmedwalidd09/Praecursor-EGX/actions/runs/47343826369/artifacts/15847376283))
- **Remote Windows CI Build & Artifact (`v0.5.0` Baseline)**:
  - **Workflow Run**: `Desktop Verification CI` run [`47340184831`](https://github.com/ahmedwalidd09/Praecursor-EGX/actions/runs/47340184831) (job [`145065710155`](https://github.com/ahmedwalidd09/Praecursor-EGX/actions/runs/47340184831/job/145065710155), `head_sha`: `2b77733c5582097551262b3d7c77ee55df39c8e5`, `conclusion`: `success`)
  - **Uploaded Artifact**: `praecursor-windows-desktop-2b77733c5582097551262b3d7c77ee55df39c8e5` (Artifact ID `15843022985`, `67,104,845` bytes compressed, [Download / Inspect in Run Artifacts](https://github.com/ahmedwalidd09/Praecursor-EGX/actions/runs/47340184831/artifacts/15843022985))
- **Native Executable (Portable One-Dir Windowed Bundle, `v0.6.0` built on `7d11851`)**: `dist/Praecursor/Praecursor.exe` (`13.21 MB` exe / `147.43 MB` total bundle, zero WebEngine/Chromium, zero PyTorch/XGBoost/LightGBM, zero bundled secrets/DBs)
- **Executable SHA-256**: `55059501b46db547d746e56eebba3e020afb588fa4ca78592273652ed3334103` (`dist/Praecursor/SHA256SUMS.txt`, `dist/Praecursor/BUILD_INFO.json`)
- **Desktop & Start Menu Shortcuts**:
  - `C:\Users\moody\OneDrive\Desktop\Praecursor EGX.lnk -> C:\Users\moody\Documents\Codex\Praecursor-EGX\dist\Praecursor\Praecursor.exe` (working dir `%LOCALAPPDATA%\Praecursor`)
  - `C:\Users\moody\AppData\Roaming\Microsoft\Windows\Start Menu\Programs\Praecursor\Praecursor.lnk -> C:\Users\moody\Documents\Codex\Praecursor-EGX\dist\Praecursor\Praecursor.exe`
  - `Windows Diagnostics Hub.lnk` preserved untouched.
- **Packaged Live Window Captures (`outputs/desktop/`)**:
  - `packaged_live_overview.png` (`1376x899`): Live Run 65 (`feature=2026-12-02`, `price/target/verified=2026-12-03`) synced from `db-latest` / `models-latest` (`EFID`, `ARAB`, `AJWA`, `ICID`, `FAIT`).
  - `packaged_live_candidates.png` (`1376x899`): Run 65 Candidates table, `#E5E5E5` candlestick chart (`2 agreeing sources`), and Sections A–F inspector (`structure-atr-v2`).
  - `packaged_live_history_decision.png` (`1376x899`): Live Prediction History in decision-time mode (`Outcome review` unchecked, chart truncated at `2026-12-02` decision cutoff, `Target not touched` / `Losing scenario` kept distinct).
  - `packaged_live_compact.png` (`980x660`): Auto-collapsed rail compact view.

## Release Acceptance Fixes Implemented
1. **Production Authorization Boundary**:
   - Removed `PRAECURSOR_BYPASS_GATE` from `src/` (never accepted in production), `.github/workflows/desktop_checks.yml`, and `tests/desktop/conftest.py`.
   - Added dependency-injection hooks (`access_checker`, `gate_factory`) to `desktop/app.py` (`main`), validated legacy migration (`migrate_validated_legacy_license` in `access_dialog.py` and `tools/install_desktop.ps1`), off-thread `QThreadPool` Telegram approval with 30s request throttling, and clean `done()`/`closeEvent()` pool teardown.
2. **Bounded Sync, Cache Validation & Cancellation**:
   - Raised `release_asset` download deadline from `45s` to `120s` (with `timeout=15` and `_CANCEL_LOCAL` cooperative cancellation on app close) in `src/praecursor/reporting/workspace_snapshot.py`.
   - Added sanitized `sync_error` / `sync_error_stage` reporting and `allow_default_local_db` isolation in `WorkspaceFeed`.
   - Re-validated startup caches in `WorkspaceDataService.read_cached_only()` via `workspace_snapshot.decode()` and in `NewsDataService.read_cached_only()` via `collectors.news.load_snapshot`; fixed `NewsDataService.clear_cache()` (`self._feed.snapshot = None`).
3. **Engine-to-Desktop Data Alignment**:
   - **History & Cutoff**: Extended `reporting/prediction_history.py` and `HISTORY_FIELDS` (`run_id`, `feature_session`, `horizon`, `stop`, `plan_version`, `selection_policy`, `resolved_session`). Aligned `HistoryTableModel`, `HistoryPage`, and CSV/JSON exports to engine fields, preserved numeric `0.0`, separated Target Touch from Trade Category (`outcome_category`), defaulted chart to decision-time `feature_session` (explicit `cutoff_missing` guard when absent), and preserved selection by `(run_id, session, symbol, horizon)`.
   - **Candidates, Detail, Overview & Chart**: Added `Next session` / `20 sessions` horizon selector, observed currency & adaptive precision (removed hardcoded `EGP`), shortlist vs paper eligibility distinction, list/dict `adaptive_levels` rendering, `bar[6]` agreeing-sources readout, and KPI/shortlist wrapping on Overview.
   - **Research**: Rewired `ResearchPage` (`Performance`, `Models`, `Experiments`) to `PERFORMANCE_FIELDS`, `DISCLOSURE_STUDY_FIELDS`, `validation`, `indicator_study` (policy cohorts), `adaptive_levels`, and `shadow_experiments`; removed fabricated `"isotonic"` default.
   - **News**: Mapped `classify_summary_origin()` directly to producer `summary_kind` (`extracted_facts`, `official_excerpt`, `official_title_only`, `personal_rss_excerpt`, `personal_rss_headline`, `cloud_topic_index`); removed `"Local AI summary"`.
   - **Operations**: Reconciled `WORKFLOW_CATALOG` crons with `.github/workflows/*.yml`, added UTC-to-`Africa/Cairo` DST (EET/EEST) and day-rollover schedule conversion, raised API read limit to 2 MB with per-workflow fallback, and separated schedule windows, observed runs, market freshness, and device sync.
4. **Tests, Packaging & CI**:
   - Added `tests/desktop/test_engine_projection_contract.py` exercising real `engine_projection()` -> `validate()` -> `WorkspaceDataService` -> `MainWindow` / pages.
   - Hardened `tools/build_desktop.ps1` (staged build, forbidden-file check, `BUILD_INFO.json`, `SHA256SUMS.txt`, previous-bundle preservation).
   - Extended `.github/workflows/desktop_checks.yml` to build the portable Windows bundle from `.[desktop]`, smoke-launch `Praecursor.exe` with bounded `WM_CLOSE`, upload the approved artifact, package `Praecursor-vX.Y.Z-win64.zip` + `SHA256SUMS.txt`, and auto-publish tagged (`v*.*.*`) GitHub Releases.
5. **Compact `980x660` Scrollbar & Cleanup (`a81e2b6`, `5223e99`)**:
   - Eliminated horizontal `QScrollArea` overflow (`overflow=0` verified on `overview`, `candidates`, `research`, and `settings` at `980x660`) via `QSizePolicy.Policy.Ignored` on wrapping labels (`state_panel.py`, `overview.py`, `research.py`, `settings.py`, `candidate_detail.py`) and slim 10px monochrome scrollbars (`theme.py`), with compact assertions in `tests/desktop/test_ui_smoke_and_perf.py`.
6. **Weekly Snapshot Publishing, Dependency Resilience & `v0.6.0` Release (`74ad2e0`, `7d11851`, `ef0c95f`)**:
   - Extended `.github/workflows/weekly_review.yml` (with `beautifulsoup4` and `data/` setup) to build, verify, and upload `workspace-snapshot.json.gz` to `db-latest` alongside `praecursor.db.gz` under `daily-egx-scan` concurrency.
   - Vendored MIT-licensed `tvDatafeed 2.1.0` into `src/praecursor/collectors/_tvdatafeed.py` after upstream `github.com/rongardF/tvdatafeed` went `404` on `2026-12-05`, replacing the dead Git dependency with `websocket-client>=1.6.0` and `requests>=2.28.0`.
   - Fixed `publish-windows-release` in `.github/workflows/desktop_checks.yml` to pass `GH_REPO` / `--repo` when publishing tagged releases without a local `.git` checkout.

## Verification Results (Post-Final-Edit)
- **Remote Windows CI (`windows-latest`, `v0.6.0` / `ef0c95f`)**: Run [`47555208213`](https://github.com/ahmedwalidd09/Praecursor-EGX/actions/runs/47555208213) passed `desktop-build-and-test` (`145783754813`) and `publish-windows-release` (`145784488287`), uploaded `15947257186` + `15948055156`, and published GitHub Release [`v0.6.0`](https://github.com/ahmedwalidd09/Praecursor-EGX/releases/tag/v0.6.0) (`Praecursor-v0.6.0-win64.zip` `66,628,770` bytes + `SHA256SUMS.txt` `188` bytes). `Desktop Verification CI` (`main`) run [`47555198212`](https://github.com/ahmedwalidd09/Praecursor-EGX/actions/runs/47555198212) and `Praecursor Checks` run [`47555198195`](https://github.com/ahmedwalidd09/Praecursor-EGX/actions/runs/47555198195) also succeeded.
- **Desktop Suite (`7d11851`)**: `.venv-desktop\Scripts\python.exe -m pytest tests/desktop -v` -> **19 passed in 15.81s**.
- **Engine Regression Suite (`7d11851` / `ef0c95f`)**: `python -m pytest tests --ignore=tests/desktop -q` -> **269 passed, 10 skipped in 135.47s** (plus `tests/test_automation.py` `15 passed` after `ef0c95f` `desktop_checks.yml` fix).
- **Local `v0.6.0` Smoke-Launch (`7d11851`)**: Rebuilt `dist\Praecursor\Praecursor.exe` (`55059501b46db547d746e56eebba3e020afb588fa4ca78592273652ed3334103`, `13.21 MB` exe / `147.43 MB` bundle) and verified clean `WM_CLOSE` exit `0` under isolated temp `PRAECURSOR_DATA_DIR`, `PRAECURSOR_DISABLE_LOCAL_DB=1`, and `C:\Windows\System32` CWD.
- **Live Cloud Snapshot & Schedule Status (`2026-12-05T18:44Z`)**: `db-latest` still holds `praecursor.db.gz` (`41,035,772` bytes from `weekly_review.yml` run `47382214204` at `2026-12-04T17:01:01Z`); `workspace-snapshot.json.gz` is not yet live because post-Phase-6 `daily_scan.yml` (`18:30 UTC` Sat–Wed), `model_learning.yml` (`17:15 UTC` Sun–Thu), and `weekly_review.yml` (`20:15 UTC` Thu / `08:15 UTC` Fri) have not executed yet (GitHub `schedule` queue latency remains active until the external `workflow_dispatch` pinger is deployed).
- **Prior Runs**: Phase 6 Step 4 (`5223e99`) CI Run [`47353042653`](https://github.com/ahmedwalidd09/Praecursor-EGX/actions/runs/47353042653) (`19 passed` desktop, `261 passed, 10 skipped` engine); Step 2 (`eef39f5`) CI Run [`47343826369`](https://github.com/ahmedwalidd09/Praecursor-EGX/actions/runs/47343826369) (`19 passed` desktop, `258 passed, 10 skipped` engine); `v0.5.0` baseline (`2b77733`) Run [`47340184831`](https://github.com/ahmedwalidd09/Praecursor-EGX/actions/runs/47340184831) (`18 passed` desktop, `244 passed, 10 skipped` engine).
- **External Packaged Verification** (`%TEMP%\Praecursor Rélease Build\Praecursor.exe`, read-only ACL, CWD=`C:\Windows\System32`, `PRAECURSOR_DISABLE_LOCAL_DB=1`, isolated `PRAECURSOR_DATA_DIR`):
  - Unapproved gate: `Praecursor — Device Authorization` shown in `3108.3 ms`, clean `WM_CLOSE` exit `0` (`184.6 ms`).
  - Approved live Run 65 sync: cold launch `2186.1 ms`, cloud snapshot arrival `29.52 s` (`run_id=65`, `feature_session=2026-12-02`, `price_session=2026-12-03`, `target_session=2026-12-03`, `verified_through=2026-12-03`, `ranked=['EFID','ARAB','AJWA','ICID','FAIT']`, `history=118`), second-launch focus handoff exit `0`, 60s idle CPU `0.013%`, working set `191.6 MB`, clean `WM_CLOSE` `266.6 ms`.
  - Warm cached offline startup: `2536.5 ms`, `157.1 MB`, close `248.0 ms`, exit `0`.
  - Close mid-refresh: `235.8 ms`, exit `0`.
  - DPI scaling (`QT_SCALE_FACTOR` `1.0` / `1.25` / `1.5` / `2.0`): `2739 / 2695 / 3173.5 / 3257.1 ms` launch, all exited `0` cleanly.
  - UIA accessibility: 30 accessible element names verified; UIA `InvokePattern` navigation verified across all 7 workspaces.

## Explicit Open / Unverified Gates
- **Code Signing**: Local `Praecursor.exe` is unsigned (no code-signing certificate purchased/applied).
- **Manual Narrator Audio Review & OS-Level Display DPI**: UIA tree and `QT_SCALE_FACTOR` (`100%–200%`) were verified programmatically; interactive human-listened Windows Narrator playback and changing system-wide Windows Display Settings DPI were not exercised manually.
- **Unrelated Workspace Files Preserved**: `data/scan_status.json`, `docs/antigravity_handoff.md`, and `docs/native_desktop_master_prompt.md` remain untouched.
