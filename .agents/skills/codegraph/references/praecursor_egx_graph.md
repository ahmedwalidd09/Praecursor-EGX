# Praecursor-EGX Deep CodeGraph & Symbol Map

Authoritative repository: `C:\Users\moody\Documents\Codex\Praecursor-EGX`

## 1. Feature Map (`FEATURE_VERSION = "3"` — 35 Synchronized Features)

Exact mapping from `src/praecursor/ml/features.py` (`INDICATOR_TO_FEATURE`):

| # | Indicator Key | Feature Name | Description |
| :--- | :--- | :--- | :--- |
| 1 | `RSI14` | `rsi14` | 14-period Relative Strength Index |
| 2 | `RelVolume20` | `rel_volume20` | Current volume / 20-day SMA volume |
| 3 | `MACDHistogram` | `macd_histogram` | MACD minus signal line |
| 4 | `Momentum20` | `momentum20` | 20-day rate of change (%) |
| 5 | `Breakout20` | `breakout20` | 1.0 if close broke 20-day high |
| 6 | `Breakout50` | `breakout50` | 1.0 if close broke 50-day high |
| 7 | `RSIRebound` | `rsi_rebound` | RSI crossed above 30 from oversold |
| 8 | `EMA20Reclaim` | `ema20_reclaim` | Close crossed above 20 EMA |
| 9 | `MACDHistogramImprovement` | `macd_histogram_improvement` | Positive histogram slope |
| 10 | `VolumeSpikeFromWeakness` | `volume_spike_from_weakness` | Volume spike on green bar after selloff |
| 11 | `Momentum5` | `momentum5` | 5-day rate of change (%) |
| 12 | `BBW20` | `bbw20` | Bollinger Band width (compression) |
| 13 | `MTF_Trend` | `mtf_trend` | Multi-timeframe trend score |
| 14 | `VPOC_Distance` | `vpoc_distance` | Percentage-point distance to Volume Point of Control |
| 15 | `ADX14` | `adx14` | Average Directional Index |
| 16 | `ROC10` | `roc10` | 10-day Rate of Change |
| 17 | `StochRSI` | `stoch_rsi` | Stochastic RSI (0–100) |
| 18 | `VWAPMom10` | `vwap_mom10` | VWAP 10-bar momentum |
| 19 | `AvgTurnover20` | `avg_turnover_20` | 20-day mean cash turnover |
| 20 | `ClosedAtLimitUp` | `closed_at_limit_up` | 1.0 if closed at +10% / +20% limit up |
| 21 | `ATRPercent14` | `atr_pct14` | 14-period ATR / Close (%) |
| 22 | `OpportunityScorePct` | `opp_score_pct` | Base OpportunityScorer percentage |
| 23 | `NearCloseHigh250Percent` | `near_high250_pct` | Proximity to 52-week closing high |
| 24 | `CMF20` | `cmf20` | Chaikin Money Flow (20-period) |
| 25 | `MFI14` | `mfi14` | Money Flow Index (14-period) |
| 26 | `RS_vs_EGX30_50` | `rs_vs_index` | Relative strength vs EGX30 proxy |
| 27 | `VolumeConfirmedBreakout` | `vol_confirmed_breakout` | Breakout with relative volume confirmation |
| 28 | `WilliamsR14` | `williams_r14` | Williams %R momentum |
| 29 | `KCSqueeze20` | `kc_squeeze20` | Bollinger Bands inside Keltner Channel |
| 30 | `Ichimoku_Score` | `ichimoku_score` | Ichimoku alignment score |
| 31 | `ElderRay_Score` | `elder_ray_score` | Elder-Ray Bull/Bear score |
| 32 | `ClosingAggression` | `closing_aggression` | Daily Close Proxy (close location in daily range) |
| 33 | `NR7_Compression` | `nr7_compression` | Narrowest Range of 7 days |
| 34 | `VSA_Absorption` | `vsa_absorption` | Volume Absorption Proxy |
| 35 | `SectorSpillover` | `sector_spillover` | Sector peer strength spillover |

---

## 2. Native Windows Desktop Module Map (`src/praecursor/desktop/`, `v0.5.0`)

- **Entry & Window**: `app.py` (DI hooks `access_checker`, `gate_factory`; single-instance focus), `main_window.py`, `navigation.py`, `theme.py` (charcoal/silver tokens, slim 10px monochrome scrollbars, and `#E5E5E5` plot canvas).
- **Controllers & Services**:
  - `controllers/workspace.py` (`QThreadPool` async sync + shutdown cancellation)
  - `services/workspace.py` (`WorkspaceDataService`, validates caches via `workspace_snapshot.decode()`)
  - `services/news.py` (`NewsDataService`, `summary_kind` provenance & local RSS boundary)
  - `services/operations.py` (`WORKFLOW_CATALOG`, UTC→`Africa/Cairo` DST/rollover, 2 MB GitHub API cap + per-workflow fallback)
  - `services/settings.py` (`%LOCALAPPDATA%\Praecursor\` / `PRAECURSOR_DATA_DIR`)
- **Models**: `models/candidates.py`, `models/history.py` (`outcome_category`, `(run_id, session, symbol, horizon)` identity), `models/news.py`.
- **Pages**: `pages/overview.py`, `candidates.py`, `history.py`, `research.py`, `news.py`, `operations.py`, `settings.py`.
- **Widgets**: `widgets/price_chart.py` (native `QPainter` candlesticks + volume + `bar[6]` agreeing sources), `candidate_detail.py`, `access_dialog.py` (off-thread Telegram PIN + 30s cooldown), `session_strip.py`, `command_palette.py`, `navigation_rail.py`, `state_panel.py`, `source_badge.py`.

---

## 3. GitHub Actions Workflows Catalog (`.github/workflows/`)

- `model_learning.yml` — Sun–Thu `17:15 UTC` (verify completed outcomes, export features, evaluate challengers)
- `daily_scan.yml` — Sat–Wed `18:30 UTC` (collect OHLCV, score, update `db-latest`, send Telegram briefing + charts)
- `disclosures.yml` — Sun–Thu hourly `:12` `06–17 UTC` (official EGX notices archive)
- `news.yml` — Daily `06:20, 12:20, 18:20 UTC` (market headlines & regulator topic index)
- `weekly_review.yml` — Thu `20:15 UTC` & Fri `08:15 UTC` (weekly attribution & `indicator-study-v1`)
- `automation_watchdog.yml` — Daily `21:45–23:45 UTC` (missed/failed schedule recovery dispatch)
- `ci.yml` / `desktop_checks.yml` / `automation_alerts.yml` — Offline suites, Windows bundle build + smoke launch + tagged `v*.*.*` release zip (`Praecursor-vX.Y.Z-win64.zip` + `SHA256SUMS.txt`), failure alerts.

---

## 4. Key Test & Packaging Commands

```powershell
.\.venv-desktop\Scripts\python.exe -m pytest tests/desktop -v
python -m pytest tests --ignore=tests/desktop -q
powershell -ExecutionPolicy Bypass -File .\tools\build_desktop.ps1
powershell -ExecutionPolicy Bypass -File .\tools\install_desktop.ps1
```
