# Indicator inventory and bounded comparison study

Active `OpportunityScorer` weights and `FEATURE_VERSION = "3"` (35 ML features)
remain **unchanged**. Valid mature prospective history is currently insufficient to
promote any weight or feature-removal change.

## What daily OHLCV measures vs. what is unobserved

Daily OHLCV bars (`open`, `high`, `low`, `close`, `volume`) record only session summary
prices and total traded share volume. They do **not** observe order-book depth, queue
position, aggressive buyer vs. seller trade direction, closing-auction imbalances, or
institutional/block-trade counterparty identity.

- Presentation names for daily-bar microstructure proxies use honest proxy labels while
  preserving serialized `indicator_values_json` keys for historical compatibility:
  - `OrderFlowImbalance` → **Close-Range Volume Proxy**
  - `RecentBlockTrade` → **Volume/Range Proxy**
  - `DistributionExhaustion` → **Volume/Progress Proxy**
  - `LiquidityVacuumScore` → **Overhead Range Proxy**
  - `ClosingAggression` → **Daily Close Proxy**
  - `VSA_Absorption` → **Volume Absorption Proxy**
- Confirmed dead modules removed after zero-reference checks:
  - `src/praecursor/scoring/position_sizing.py` (replaced by `paper_portfolio.py` and
    explicitly unfabricated `kelly_fraction = 0.0` in `next_day.py`)
  - `src/praecursor/scoring/regime.py` (replaced by point-in-time `market_context.py`)

## Active scoring inventory (55 components)

`OpportunityScorer` aggregates 55 `ScoreComponent` terms (`MAX_SCORE = 170.0`) across:

1. **Trend structure**: EMA Alignment (20/50/200), Kalman Trend, Trend Strength, ADX14, SuperTrend10, Ichimoku, Elder Ray
2. **Momentum oscillators**: RSI14, RSI14 Z-Score, MFI14, Williams %R, StochRSI, Fisher10
3. **MACD**: MACD & MACD Histogram
4. **Price momentum**: Momentum20, Momentum20 Z-Score, Momentum5, ROC10, VWAP Mom10
5. **Volume & daily-bar flow proxies**: Relative Volume20, CMF20, Force Index13, Volume/Range Proxy (`RecentBlockTrade`), Volume/Progress Proxy (`DistributionExhaustion`), Close-Range Volume Proxy (`OrderFlowImbalance`), Turnover (`AvgTurnover20`)
6. **Breakouts & channels**: Donchian, Keltner, BBW20, Breakout setup (20/50/250d + volume confirmation)
7. **Volatility & squeeze**: Volatility (`ATRPercent14`), Vol Expansion, BB Squeeze, NR7 Compression
8. **Reversal & market structure**: RSI Rebound, EMA20 Reclaim, MACD Improvement, Vol Spike, MTF Trend, VPOC, VWAP Proximity, Overhead Range Proxy (`LiquidityVacuumScore`), Relative Strength vs EGX30, ATH Magnetic, NearHigh Mom, Limit Up
9. **Daily proxies & context**: V-MACD, VSA No Demand, EVM, TSI, Sector Sympathy, Anchored VWAP, Daily Close Proxy (`ClosingAggression`), Volume Absorption Proxy (`VSA_Absorption`), Sector Spillover

## Predeclared comparison protocol (shadow only)

Implemented in `src/praecursor/analysis/indicator_study.py` (`indicator-study-v1`),
automated via `tools/export_learning_samples.py` (`reports/indicator_study.json` and
`research_snapshots`) and `src/praecursor/analysis/weekly_report.py` (`weekly_review.json`),
and surfaced in the dashboard under **Experimental protocols and gate maturity**.
Cohorts are separated by `selection_policy` (`verified-egp-v1` vs. `legacy-raw-units`),
evaluated over `original_predictions` filtered by `eligible_features` (`next_day` horizon,
25 bps net return scenario) using chronological 60/20/20 fit/tune/test splits, maturity
purging (`resolved_session < next_split_start`), and equal-weighted complete-session means
matching `block_mean_interval`:

1. `actual-active-shortlist` (`published_prediction`) — actual saved top-5 shortlist (`candidate_rank` 1–5)
2. `existing-opportunity-v1` (`retrospective_component_reconstruction`) — active 55-component `OpportunityScorer` baseline
3. `core-grouped-v1` (`retrospective_component_reconstruction`) — 9 representative core daily OHLCV families (`EMA Alignment`, `ADX`, `RSI14 momentum`, `MACD confirmation`, `Momentum20`, `Relative Volume20`, `Breakout setup`, `Volatility`, `Turnover`)
4. `drop-ohlcv-microstructure-proxies-v1` (`retrospective_component_reconstruction`) — baseline minus the 6 daily-bar microstructure proxies
5. `drop-overlapping-oscillators-v1` (`retrospective_component_reconstruction`) — baseline minus 7 overlapping oscillator/momentum transforms

## November 30, 2026 live cloud state

Evaluated on `db-latest` (`2026-11-30T00:40:11Z`), active selection policy `verified-egp-v1`:
- `verified-egp-v1`: **1** completely mature eligible session (`10` eligible sessions, `1,785` rows)
- `legacy-raw-units`: **2** completely mature eligible sessions (`5` eligible sessions, `980` rows)
- Minimum required mature sessions before held-out comparison: **40**
- Decision: `insufficient_history` — active scoring remains unchanged; forward evidence
  continues collecting automatically.
