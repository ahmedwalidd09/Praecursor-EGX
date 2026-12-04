# Praecursor-EGX: Project Context & Architecture

Praecursor-EGX is an automated Egyptian Exchange (EGX) market scanner, multi-source price consensus engine, conservative ML challenger pipeline, GitHub Actions automation suite, and native Windows desktop research workbench (`Praecursor.exe`, `v0.5.0`).

- **Authoritative Local Repo**: `C:\Users\moody\Documents\Codex\Praecursor-EGX`
- **Obsidian Knowledge Hub**: `C:\Users\moody\Documents\ObsidianVault\10 - Projects\Praecursor-EGX\Praecursor-EGX.md`

---

## Core Architecture

### 1. Multi-Source Data Collection & Consensus Engine
- **Modules**: `src/praecursor/workflows/scanner.py`, `src/praecursor/consensus/price_consensus.py`, `src/praecursor/data/canonical.py`, `src/praecursor/data/validation.py`
- Collects and cross-checks EGX daily OHLCV bars and quote-currency evidence across **TradingView**, **StockAnalysis**, **Mubasher**, and official EGX disclosures.
- Enforces `verified-egp-v1` shortlist eligibility (verified EGP quote agreement, price and turnover floors) while recording provider conflicts, zero-volume rows, and stale coverage explicitly in `praecursor.db`.

### 2. Scoring, Context & Price Plans (`FEATURE_VERSION = "3"`)
- **Modules**: `src/praecursor/scoring/opportunity_score.py`, `src/praecursor/scoring/market_context.py`, `src/praecursor/scoring/next_day.py`, `src/praecursor/scoring/swing.py`, `src/praecursor/scoring/price_plan.py`
- `OpportunityScorer` aggregates **55 `ScoreComponent` terms** (`MAX_SCORE = 170.0`) using honest daily-bar microstructure proxy labels (`Close-Range Volume Proxy`, `Volume/Range Proxy`, `Volume/Progress Proxy`, `Overhead Range Proxy`, `Daily Close Proxy`, `Volume Absorption Proxy`).
- Active plans use `structure-atr-v2` (next session) and `swing-atr-v2` (20 sessions). Market regime and portfolio controls live in `scoring/market_context.py` and `analysis/paper_portfolio.py` (the older `regime.py` and `position_sizing.py` modules were removed).

### 3. Machine Learning Challengers & Maturity Gates
- **Modules**: `src/praecursor/ml/features.py`, `src/praecursor/ml/validation.py`, `src/praecursor/ml/rolling.py`, `tools/retrain_models.py`, `tools/export_learning_samples.py`
- Feature contract: `FEATURE_VERSION = "3"` (**35 synchronized features**).
- Challenger promotion requires chronological, maturity-purged validation (`40` mature sessions for initial holdout / `indicator-study-v1`, `60` resolved prospective paired sessions for filter/adaptive/disclosure trials, and `140` mature sessions + 3 rolling splits for live model promotion). Shadow experiments never alter live rankings.

### 4. Cloud Automation (`GitHub Actions` + `db-latest` / `models-latest`)
- **Workflows**: `.github/workflows/daily_scan.yml`, `model_learning.yml`, `disclosures.yml`, `news.yml`, `weekly_review.yml`, `automation_watchdog.yml`, `automation_alerts.yml`, `ci.yml`, `desktop_checks.yml`.
- Runs autonomously on GitHub-hosted runners (`automation.md`), persists durable state to GitHub Releases (`db-latest`, `models-latest`), and dispatches Telegram briefings and per-symbol charts with separate delivery receipts.

### 5. Native Windows Desktop Application (`Praecursor.exe` v0.5.0)
- **Package**: `src/praecursor/desktop/` (`app.py`, `main_window.py`, `controllers/workspace.py`, `services/`, `pages/`, `widgets/`) + `src/praecursor/reporting/workspace_snapshot.py` + `src/praecursor/security/access_gate.py`.
- Pure **PySide6 / Qt 6 Widgets** (no Chromium/WebEngine, no local HTTP server, no PyTorch/XGBoost/LightGBM).
- Consumes cloud release assets read-only via `WorkspaceFeed` + `workspace_snapshot.decode()`, caches under `%LOCALAPPDATA%\Praecursor\`, enforces hardware-bound `whitelist.lic` authorization, and renders 7 workspaces (`Overview`, `Candidates`, `Prediction History`, `Research`, `News`, `Operations`, `Settings`) with an `#E5E5E5` `QPainter` candlestick+volume chart.

---

## Verification & Packaging Commands

```powershell
# Desktop unit, UIA accessibility, chart, and contract tests
.\.venv-desktop\Scripts\python.exe -m pytest tests/desktop -v

# Engine test suite
python -m pytest tests --ignore=tests/desktop -q

# Build & install native Windows desktop bundle
powershell -ExecutionPolicy Bypass -File .\tools\build_desktop.ps1
powershell -ExecutionPolicy Bypass -File .\tools\install_desktop.ps1
```
