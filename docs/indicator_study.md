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

Implemented in `src/praecursor/analysis/indicator_study.py` over `original_predictions`
filtered by `eligible_features` (`verified-egp-v1` universe, `next_day` horizon, 25 bps
net return scenario) with chronological 60/20/20 fit/tune/test splits, maturity purging
(`resolved_session < next_split_start`), and overlap-aware block-bootstrap intervals:

1. `existing-opportunity-v1` — active 55-component baseline
2. `core-grouped-v1` — 9 representative core daily OHLCV families (`EMA Alignment`, `ADX`, `RSI14 momentum`, `MACD confirmation`, `Momentum20`, `Relative Volume20`, `Breakout setup`, `Volatility`, `Turnover`)
3. `drop-ohlcv-microstructure-proxies-v1` — baseline minus the 6 daily-bar microstructure proxies
4. `drop-overlapping-oscillators-v1` — baseline minus 7 overlapping oscillator/momentum transforms

## November 30, 2026 live cloud state

Evaluated on `db-latest` (`2026-11-30T00:40:11Z`):
- Eligible sessions observed: **15** (`2,765` eligible symbol-session rows)
- Completely mature resolved eligible sessions: **3**
- Minimum required before held-out comparison: **40**
- Decision: `insufficient_history` — active scoring remains unchanged; forward evidence
  continues collecting automatically.
