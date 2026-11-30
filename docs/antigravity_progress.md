# Antigravity Progress Ledger — Praecursor-EGX

Updated: 2026-11-30 (Africa/Cairo)  
Base commit: `77b59ac` (stages 1–2 verified deployed & green in CI and Nov 29–30 scheduled runs)  
Data as-of: `db-latest` (`2026-11-30T00:40:11Z`, `price_session=2026-11-29`, `run_id=63`), `models-latest` (`2026-11-29T23:11:30Z`), `news-latest` (`2026-11-30T00:19:35Z`)

| Item | Status | Files & Evidence | Data As-Of | Blocker / Next Action |
| :--- | :--- | :--- | :--- | :--- |
| **Prompt A — Cloud workspace sync** | `verified` | `snapshot_transport.py`, `workspace_snapshot.py`, `overview.py`, `dashboard.py`, `dashboard.js`, `landing.html`, `daily_scan.yml`, `.gitignore`, `tests/test_workspace_snapshot.py` (8 passed; Playwright 320/390/1360 px + keyboard Tab/Enter/Escape + landing verified; local DB unchanged). | `2026-11-30T00:40:11Z` | Push to `main` & observe CI. |
| **Prompt B — Authorized news summaries & retention** | `verified` | `collectors/news.py`, `reporting/news.py`, `news.html`, `news.js`, `theme.css`, `docs/news.md`, `tests/test_news.py` (11 passed with disclosures; live collect 180 items / 2 orgs / 73/80 EGX summaries; Playwright 320/390/1360 px verified). Arab Finance Terms restrict circulation to personal use; headlines stay in local `data/news-local-headlines.json`. CBE WAF blocks automated requests. | `2026-11-30` | External: publisher permission if cloud editorial summaries are ever desired; current personal-use split is compliant. |
| **Prompt C — Indicator study & honest naming** | `verified` | Removed dead `position_sizing.py`, `regime.py`; renamed misleading labels in `opportunity_score.py`, `vsa_absorption.py`, `order_flow_imbalance.py` preserving serialized keys; added `analysis/indicator_study.py`, `docs/indicator_study.md`, `tests/test_indicator_study.py` (17 scoring/study tests passed). | `2026-11-30T00:40:11Z` | `waiting_evidence`: 3 mature eligible sessions (15 eligible sessions total) vs 40 required; active weights unchanged. |
| **Prompt D — Evidence maturity & clarity** | `verified` | `home.html`, `dashboard.js`, `overview.py`; Playwright verified shortlist rank vs paper eligibility, active vs shadow, `Unknown` at 0 resolved signals, and experiment maturity counts (`12/11/1` 1d adaptive, `12/0/12` 20d adaptive, `9/4/3` disclosure pairs, `13/8` of `60` `liquidity_1m_v1`). | `2026-11-30T00:40:11Z` | Complete. |
| **Prompt E — Integration, CI, deploy & docs** | `in_progress` | `docs/research_progress.md`, `docs/automation.md`, `docs/news.md`, `docs/indicator_study.md`, `docs/antigravity_progress.md`. `data/scan_status.json` preserved uncommitted. | `2026-11-30` | Finish full `pytest -q`, commit & push owned changes, observe CI & release workflow runs. |

## Unfinished External / Evidence Gates (Automated Collection Continues)

1. **ML Model Promotion (`models-latest`)**: `13` next-day / `14` swing labelled sessions vs `40` holdout minimum and `140` rolling minimum (`insufficient_history`).
2. **Adaptive Levels Shadow Trial (`structure-excursion-shadow-1`)**: 1-session (`12` registered, `11` paired, `1` awaiting, `0` adaptive fills); 20-session (`12` registered, `0` paired, `12` awaiting).
3. **Sequential Paper Filter (`liquidity_1m_v1`)**: `13` collected / `8` resolved out of `60` required unseen sessions (`collecting`).
4. **Disclosure Study (`consolidated-results-1`)**: `9` sessions / `4` pairs / `3` resolved / `1` unresolved out of `60` required pairs.
5. **Indicator Weight Comparison**: `3` completely mature eligible sessions (`15` eligible total) vs `40` minimum.
6. **External Data Feeds**: Independent full-precision price source, authoritative listing/delisting status, official exchange closure calendar & corporate-action effective dates/factors, and CBE / broader publisher reuse permissions.
