---
name: codegraph
description: >-
  Instant architectural index and dependency graph of the Praecursor-EGX codebase.
  Use this skill to navigate the repository instantly without re-scanning or grepping files.
  Provides complete symbol maps, module hierarchies, scoring pipelines, desktop modules,
  ML feature mappings, database schemas, and CI/build workflows.
---

# CodeGraph: Praecursor-EGX Architecture & Symbol Index

Cached structural reference for `C:\Users\moody\Documents\Codex\Praecursor-EGX`.
- **Obsidian Knowledge Hub**: [Praecursor-EGX.md](file:///C:/Users/moody/Documents/ObsidianVault/10%20-%20Projects/Praecursor-EGX/Praecursor-EGX.md)
- **Workspace Rules**: [AGENTS.md](file:///C:/Users/moody/Documents/Codex/Praecursor-EGX/AGENTS.md)

## Quick Symbol & Location Reference

| Category | Component / Symbol | File Location | Key Functions / Classes |
| :--- | :--- | :--- | :--- |
| **Pipeline Runner** | Autonomous Cloud Pipeline | [`tools/run_autonomous_pipeline.py`](file:///C:/Users/moody/Documents/Codex/Praecursor-EGX/tools/run_autonomous_pipeline.py) | `run_stage()`, `main()` |
| **Scanner Engine** | Core Scanner Workflow | [`src/praecursor/workflows/scanner.py`](file:///C:/Users/moody/Documents/Codex/Praecursor-EGX/src/praecursor/workflows/scanner.py) | `ScannerWorkflow`, `SymbolScanResult`, `ScannerRunResult` |
| **Consensus Engine** | Multi-Source Price Consensus | [`src/praecursor/consensus/price_consensus.py`](file:///C:/Users/moody/Documents/Codex/Praecursor-EGX/src/praecursor/consensus/price_consensus.py) | `PriceConsensusEngine`, `PriceConsensusResult` |
| **Scoring Engine** | 55-Component Scorer | [`src/praecursor/scoring/opportunity_score.py`](file:///C:/Users/moody/Documents/Codex/Praecursor-EGX/src/praecursor/scoring/opportunity_score.py) | `OpportunityScorer`, `OpportunityScore`, `ScoreComponent` |
| **Market Context** | Point-in-Time Regime & Context | [`src/praecursor/scoring/market_context.py`](file:///C:/Users/moody/Documents/Codex/Praecursor-EGX/src/praecursor/scoring/market_context.py) | Market breadth / context helpers |
| **Price Plans** | Next-Day & Swing Plans | [`src/praecursor/scoring/next_day.py`](file:///C:/Users/moody/Documents/Codex/Praecursor-EGX/src/praecursor/scoring/next_day.py), [`swing.py`](file:///C:/Users/moody/Documents/Codex/Praecursor-EGX/src/praecursor/scoring/swing.py), [`price_plan.py`](file:///C:/Users/moody/Documents/Codex/Praecursor-EGX/src/praecursor/scoring/price_plan.py) | `calculate_next_day_prediction`, `structure-atr-v2`, `swing-atr-v2` |
| **Outcome Tracking** | Horizon-Aligned Verification | [`src/praecursor/analysis/accuracy_tracker.py`](file:///C:/Users/moody/Documents/Codex/Praecursor-EGX/src/praecursor/analysis/accuracy_tracker.py) | `track_outcomes_from_db`, `AccuracyTracker` |
| **Paper Portfolio** | Prospective Portfolio Limits | [`src/praecursor/analysis/paper_portfolio.py`](file:///C:/Users/moody/Documents/Codex/Praecursor-EGX/src/praecursor/analysis/paper_portfolio.py) | Paper policy & fill simulation |
| **Research Studies** | Shadow & Disclosure Protocols | [`src/praecursor/analysis/indicator_study.py`](file:///C:/Users/moody/Documents/Codex/Praecursor-EGX/src/praecursor/analysis/indicator_study.py), [`adaptive_levels.py`](file:///C:/Users/moody/Documents/Codex/Praecursor-EGX/src/praecursor/analysis/adaptive_levels.py), [`disclosure_study.py`](file:///C:/Users/moody/Documents/Codex/Praecursor-EGX/src/praecursor/analysis/disclosure_study.py) | `indicator-study-v1`, `structure-excursion-shadow-1` |
| **ML Contract & Gates** | Features & Maturity Validation | [`src/praecursor/ml/features.py`](file:///C:/Users/moody/Documents/Codex/Praecursor-EGX/src/praecursor/ml/features.py), [`validation.py`](file:///C:/Users/moody/Documents/Codex/Praecursor-EGX/src/praecursor/ml/validation.py), [`tools/retrain_models.py`](file:///C:/Users/moody/Documents/Codex/Praecursor-EGX/tools/retrain_models.py) | `FEATURE_VERSION = "3"`, `feature_row`, `INDICATOR_TO_FEATURE` |
| **Snapshot Contract** | Read-Only Cloud Projection | [`src/praecursor/reporting/workspace_snapshot.py`](file:///C:/Users/moody/Documents/Codex/Praecursor-EGX/src/praecursor/reporting/workspace_snapshot.py), [`prediction_history.py`](file:///C:/Users/moody/Documents/Codex/Praecursor-EGX/src/praecursor/reporting/prediction_history.py) | `WorkspaceFeed`, `decode()`, `HISTORY_FIELDS`, `PERFORMANCE_FIELDS` |
| **Desktop App Shell** | Native PySide6 Workbench | [`src/praecursor/desktop/app.py`](file:///C:/Users/moody/Documents/Codex/Praecursor-EGX/src/praecursor/desktop/app.py), [`main_window.py`](file:///C:/Users/moody/Documents/Codex/Praecursor-EGX/src/praecursor/desktop/main_window.py), [`controllers/workspace.py`](file:///C:/Users/moody/Documents/Codex/Praecursor-EGX/src/praecursor/desktop/controllers/workspace.py) | `main()`, `MainWindow`, `WorkspaceController` |
| **Desktop Pages & UI** | 7 Workspaces & Chart Canvas | [`src/praecursor/desktop/pages/`](file:///C:/Users/moody/Documents/Codex/Praecursor-EGX/src/praecursor/desktop/pages), [`widgets/price_chart.py`](file:///C:/Users/moody/Documents/Codex/Praecursor-EGX/src/praecursor/desktop/widgets/price_chart.py) | Overview, Candidates, History, Research, News, Operations, Settings |
| **Device Auth Gate** | Hardware License & PIN Gate | [`src/praecursor/security/access_gate.py`](file:///C:/Users/moody/Documents/Codex/Praecursor-EGX/src/praecursor/security/access_gate.py), [`desktop/widgets/access_dialog.py`](file:///C:/Users/moody/Documents/Codex/Praecursor-EGX/src/praecursor/desktop/widgets/access_dialog.py) | Hardware-signed `whitelist.lic` & Telegram PIN verification |
| **Telegram Dispatch** | Briefings & Chart Receipts | [`src/praecursor/notifications/telegram.py`](file:///C:/Users/moody/Documents/Codex/Praecursor-EGX/src/praecursor/notifications/telegram.py), [`owner_briefing.py`](file:///C:/Users/moody/Documents/Codex/Praecursor-EGX/src/praecursor/notifications/owner_briefing.py) | `dispatch_telegram_scan_briefing`, `TelegramClient` |
| **Database Storage** | SQLite Schema & History | [`src/praecursor/storage/schema.py`](file:///C:/Users/moody/Documents/Codex/Praecursor-EGX/src/praecursor/storage/schema.py), [`signal_history.py`](file:///C:/Users/moody/Documents/Codex/Praecursor-EGX/src/praecursor/storage/signal_history.py) | `SignalHistoryStore`, `PriceCache` |

---

## Cloud Pipeline & Desktop Projection Architecture

```mermaid
graph TD
    A["Market Feeds (TradingView, StockAnalysis, Mubasher, EGX)"] --> B["Price Consensus & Canonical Validation"]
    B --> C["SQLite DB (database/praecursor.db)"]
    C --> D["Scanner Workflow & Scoring (55 components)"]
    C --> E["Accuracy Tracker & Outcome Backfill"]
    E --> F["ML Challengers & Rolling Maturity Gates"]
    D --> G["Telegram Briefing + Per-Symbol Charts"]
    C --> H["GitHub Release Assets: db-latest + models-latest"]
    F --> H
    H --> I["WorkspaceFeed + workspace_snapshot.decode()"]
    I --> J["Praecursor.exe (PySide6 Native Desktop App)"]
```

---

## Core SQLite Tables (`database/praecursor.db`)

1. `source_prices` — Multi-source OHLCV history (`ticker`, `trade_date`, `open`, `high`, `low`, `close`, `volume`, `source`).
2. `scanner_runs` — Recorded scan executions (`id`, `generated_at`, `source_name`, `symbols`, `success_count`).
3. `scanner_signals` / `original_predictions` — Ranked picks, setup scores, saved entry/target/stop levels, `indicator_values_json`.
4. `scanner_signal_outcomes` — Horizon-aligned outcome verification (`next_day` 1-session and `swing` 20-session boundaries).
5. `disclosure_events`, `research_snapshots`, `quality_audits`, `corporate_actions` — Official notice archive, frozen weekly studies, and quality/adjustment records.

---

## Detailed References & Refresh

- See [`praecursor_egx_graph.md`](./references/praecursor_egx_graph.md) for the 35-feature `FEATURE_VERSION = "3"` map, desktop module tree, workflows, and build/test commands.
- Regenerate full machine AST index to `reports/codegraph.json`:
  `python C:\Users\moody\Documents\Codex\Praecursor-EGX\.agents\skills\codegraph\scripts\generate_codegraph.py C:\Users\moody\Documents\Codex\Praecursor-EGX`
