# Praecursor research progress

## Reliability and data quality

Commit `7e4a938` anchored next-open verification, kept weekly reporting available
after configured Thursday closures, and made watchdog recovery check for work
across all database writers. CI passed 190 tests with 10 skipped. Both previews
completed. Recovery dispatch and deferral were exercised with run fixtures.
[CI](https://github.com/ahmedwalidd09/Praecursor-EGX/actions/runs/42974789548) ·
[Weekly preview](https://github.com/ahmedwalidd09/Praecursor-EGX/actions/runs/42974819909) ·
[Watchdog preview](https://github.com/ahmedwalidd09/Praecursor-EGX/actions/runs/42974815654)

## Horizon and shortlist integrity

An omitted middle session previously let a 21st-session target touch count in a
20-session swing outcome. Dated outcomes now keep every configured session
position. Fixtures cover the close cutoff, missing evidence, a configured
closure, the 20th-session boundary, late candle arrival and frozen outcomes.
[Regression fixtures](../tests/test_cloud_research.py)

The weekly preview regression previously showed three of five saved picks and
included that session in paired returns. Protocol `weekly-2` counts every saved
rank in the first pre-open run, matching dashboard prediction history. Training
eligibility is checked after selecting that run. Short legacy lists keep their
actual ranks. Paired estimates require five eligible picks and complete evidence
across the original eligible benchmark universe. [Weekly review workflow](https://github.com/ahmedwalidd09/Praecursor-EGX/actions/workflows/weekly_review.yml)

Frozen outcomes and weekly snapshots are preserved. Current read paths treat
off-horizon outcomes as unverified, including for training and prospective trial
resolution. The November 11 cloud backup contained 610 horizon-aligned dated
next-day labels, zero resolved swing labels, zero frozen weekly reports and no
active promoted manifests. Two legacy shortlist entries with inferred dates
disagreed with the configured next session and are flagged as unverified.
The label formula and existing promotion gates still apply.
[Durable cloud state](https://github.com/ahmedwalidd09/Praecursor-EGX/releases/tag/db-latest)

## November 12 Telegram incident

The November 12 briefing was skipped after the Wednesday Actions schedule ran
early Thursday Cairo time. The old pipeline applied Thursday's evening scan
guard, logged November 15 as the target, and exited successfully without reaching
Telegram. [Skipped scheduled run](https://github.com/ahmedwalidd09/Praecursor-EGX/actions/runs/43130940924)

The autonomous pipeline now derives the briefing date from the completed price
session and uses the original pre-open shortlist and chart dates. The owner route
uses the Actions credential pair directly. It requires Telegram's message ID and
matching response chat before recording a per-session receipt. Existing opt-in
subscriber tooling remains available separately. A lost response or failed
database persistence can still leave delivery uncertain. [Scanner workflow](https://github.com/ahmedwalidd09/Praecursor-EGX/actions/workflows/daily_scan.yml)

The repaired November 12 cloud run used the November 11 completed price session
and matched the cloud owner settings to the local configuration before sending.
At 08:09 Cairo, Telegram acknowledged the briefing for one owner chat and all
five candidate charts. All six pipeline stages passed. The database backup
contained the five original picks with their reasons and one matching delivery
receipt. CI passed 198 tests with 10 skipped. [Repair commit](https://github.com/ahmedwalidd09/Praecursor-EGX/commit/19ca762) · [Live scanner](https://github.com/ahmedwalidd09/Praecursor-EGX/actions/runs/43165765155) · [CI](https://github.com/ahmedwalidd09/Praecursor-EGX/actions/runs/43165657254)

## Provider and instrument evidence

The November 12 baseline audit counted 207/248 current prices, all single-source,
and 239 currency gaps. Thirteen of the 37 missing or stale symbols were disabled
in the scan config. The cloud collection log recorded 22 StockAnalysis 404s.
Two current TradingView rows had zero volume. ARAB and GTEX showed disagreement
against the provider's two-decimal history table, which can be material for
sub-pound and sub-dollar shares. Those candles remain subject to normal conflict
checks. [Baseline audit](https://github.com/ahmedwalidd09/Praecursor-EGX/actions/runs/43341840542) · [Collection log](https://github.com/ahmedwalidd09/Praecursor-EGX/actions/runs/43322434690) · [ARAB history](https://stockanalysis.com/quote/egx/ARAB/history/) · [GTEX history](https://stockanalysis.com/quote/egx/GTEX/history/)

One impossible StockAnalysis candle could previously invalidate an entire
history response. The parser now omits the individual row and retains the
other validated dates. Currency evidence survives a rejected OHLCV response,
requires a matching EGX symbol, and gives explicit quote currency priority
over reporting currency. The audit now records provider freshness and the
latest known revision of Arabic and English official notices.
[COMI history](https://stockanalysis.com/quote/egx/COMI/history/) · [SAIB quote](https://stockanalysis.com/quote/egx/SAIB/)

After deploying `9be58b4`, a price-only cloud rerun used the same November 12
session. It saved current StockAnalysis observations for 170 symbols (previously
2), with 156 multi-source confirmations (previously zero). Currency gaps fell
from 239 to 53, with 188 EGP and 7 USD observations. Usable coverage fell from
207/248 (83.5%) to 195/248 (78.6%), or 195/235 enabled. Twelve additional
conflicts were exposed, leaving 14 conflicts, two invalid or no-trade rows,
and 37 stale or missing symbols. This measures the quality and completeness
of the evidence. The completed workflow saved the state and ran training behind
the existing promotion gates. CI passed 204 tests with 10 skipped.
[Deployment](https://github.com/ahmedwalidd09/Praecursor-EGX/commit/9be58b4) · [Cloud rerun and audit](https://github.com/ahmedwalidd09/Praecursor-EGX/actions/runs/43420708386) · [CI](https://github.com/ahmedwalidd09/Praecursor-EGX/actions/runs/43420677720)

The official homepage supplies recent notices and the EGX methodology describes
adjustment formulas. Neither establishes a complete historical closure calendar
or per-instrument effective dates and factors. The audit retains these items for
review without applying unverified closures or adjustments.
[Official notices](https://beta.egx.com.eg/en) · [EGX methodology](https://beta.egx.com.eg/api/media/uploads/EGX_100_EWI_Jan_2025_92e823d17f.pdf)

## Source mapping and display precision

The November 12 baseline contained 24 enabled symbols with no current price
observation, two invalid or no-trade rows and 14 provider conflicts. The price
refresh was applying the scoring minimum before reaching the second provider.
TWSA had 243 TradingView bars, below the scoring requirement of 251, while FCMD
had no TradingView response. Both StockAnalysis mappings resolve to the expected
companies. DEIN's public history showed dated rows with no reported trade
volume. These cases require separate evidence from a wrong ticker or a 404.
[Baseline cloud run](https://github.com/ahmedwalidd09/Praecursor-EGX/actions/runs/43420708386) · [TWSA history](https://stockanalysis.com/quote/egx/TWSA/history/) · [FCMD history](https://stockanalysis.com/quote/egx/FCMD/history/) · [DEIN history](https://stockanalysis.com/quote/egx/DEIN/history/)

The price-only refresh now checks the second provider independently and judges
success on a usable candle for the completed session. Scoring still uses the
existing minimum history and eligibility checks. The audit flags conflicts
compatible with the two-decimal HTML display when all four price differences
fit a half-cent interval and reported volume is identical. These cases remain
conflicts for verification. ACGC and ELNA had close disagreements beyond that
interval despite matching intraday ranges. ARAB's saved baseline also had a
volume discrepancy, so it cannot be classified by price rounding alone.

No ticker was remapped from a name match or missing page. ALEX has a historical
issuer delisting statement and a current provider symbol, but the sources leave
current listing status unresolved. StockAnalysis supplies displayed values.
Investing.com requires permission for storing and reusing its market data.
FoudaLens limits automated collection, and its inspected archive did not
cover the target session. No independent full-precision feed was integrated.
[TITAN issuer history](https://titancementegypt.com/about-us/our-history/) · [TradingView ALEX](https://in.tradingview.com/symbols/EGX-ALEX/) · [Investing.com terms](https://www.investing.com/about-us/terms-and-conditions/) · [FoudaLens archive](https://foudalens.com/en/stock/ARAB.CA/trades) · [FoudaLens terms](https://foudalens.com/en/terms)

The November 12 cloud rerun on `9edd017` moved enabled coverage from 195/235
to 199/235. CPME, GOUR, KORA, and TWSA gained usable candles. Enabled symbols
with no current observation fell from 24 to 15, and invalid or no-trade rows
rose from two to seven as missing observations became visible. Currency gaps
fell from 53 to 42 across 248 configured symbols. Eight conflicts fit the
display check, and six had differences beyond it. All 14 remain unresolved.
Outcome Learning completed both jobs. CI passed 207 tests with 10 skipped.
[Cloud audit](https://github.com/ahmedwalidd09/Praecursor-EGX/actions/runs/43422465160) · [CI](https://github.com/ahmedwalidd09/Praecursor-EGX/actions/runs/43422441563)

## Adaptive profit targets and stops

Implemented a prospective comparison of original saved targets and stops with
an adaptive challenger. One- and 20-session estimates use completed price
structure, a gap-aware noise buffer, and observed historical excursions. Both
arms use the same next-open eligibility, risk sizing and friction assumptions.
The trial remains shadow-only while paired evidence accumulates. Neither arm's
trial results enter production labels, model training, or active paper sizing.
[Methodology and archived-data example](adaptive_levels.md)

Deployment `776286a` passed 211 CI tests with 10 skipped. The Telegram-disabled
weekly preview published the new artifact with zero registered or paired
sessions for both horizons. The first qualifying post-deployment shortlist
starts the prospective record. [CI](https://github.com/ahmedwalidd09/Praecursor-EGX/actions/runs/43424847651) · [Weekly preview](https://github.com/ahmedwalidd09/Praecursor-EGX/actions/runs/43424890737)

## Disclosure evidence and incremental study

The collector retains explicit reporting scope, periods, spelled-out currencies
and source excerpts from the official disclosure summaries. The scanner freezes
one prospective consolidated-results comparison per eligible session with a
contemporaneous same-currency technical control. Weekly and dashboard research
report coverage and matched outcomes separately. [Review and protocol](disclosure_study.md)

Deployment `adec667` passed 213 CI tests with 10 skipped. A November 16
public homepage snapshot returned 68 archived rows with 21 distinct resolved
tickers. Of 28 financial-results rows, 16 had parseable stated periods.
These are snapshot rows and may include cross-posts. The cloud weekly preview
reported zero prospective pairs and sent no Telegram message.
[CI](https://github.com/ahmedwalidd09/Praecursor-EGX/actions/runs/43801162317) · [Weekly preview](https://github.com/ahmedwalidd09/Praecursor-EGX/actions/runs/43801186234) · [EGX homepage](https://beta.egx.com.eg/en)

## Cloud operations readiness

The November 16 morning restore drill downloaded the durable release into a
temporary directory and round-tripped it through the SQLite backup and integrity
checks. The frozen payloads matched across the copies. November 15 was the latest
completed price session. Original run 53 had five pre-open November 16 picks;
Telegram accepted the text and all five charts. The backup contained three
owner receipts, one sent weekly report, 10,678 outcome rows and 182,859 price
observations. November 16 evening workflows were not yet due.
[Scanner](https://github.com/ahmedwalidd09/Praecursor-EGX/actions/runs/43772808044) · [Outcome Learning](https://github.com/ahmedwalidd09/Praecursor-EGX/actions/runs/43765433460) · [Weekly report](https://github.com/ahmedwalidd09/Praecursor-EGX/actions/runs/43462631817)

Adaptive levels had two registered cohorts in each horizon. One next-day
cohort was resolved, the second next-day and both swing cohorts were pending.
The disclosure study had zero registrations because both scans preceded its
deployment. The learning run reported insufficient history for both horizons.
These counts establish operational coverage and do not support promotion.

A scheduled watchdog run at 01:22 UTC skipped its previous evening window.
Recovery now checks that cycle before the Cairo prospective cutoff and logs
machine-readable status. Partial chart delivery now fails visibly and restores
per-chart receipts so eligible retries can deliver missing photos without
repeating the text. Ambiguous network acceptance is logged for reconciliation.
Weekly previews leave the release unchanged, and weekly reports include both
experimental coverage counts.
[Delayed watchdog](https://github.com/ahmedwalidd09/Praecursor-EGX/actions/runs/43785871896)

Deployment `156591d` passed 215 CI tests with 10 skipped. The watchdog
preview at 06:10 Cairo found the November 15 scanner, learning, and last
disclosure runs healthy and dispatched nothing. The weekly preview validated
the experiment counts, skipped the release write, and sent no Telegram
message. Partial delivery recovery was exercised offline after a SQLite
backup and restore. [CI](https://github.com/ahmedwalidd09/Praecursor-EGX/actions/runs/43802454787) · [Watchdog preview](https://github.com/ahmedwalidd09/Praecursor-EGX/actions/runs/43802484034) · [Weekly preview](https://github.com/ahmedwalidd09/Praecursor-EGX/actions/runs/43802489392)

## Next work

- Collect prospective disclosure pairs under the frozen protocol and review
  partial-feed coverage before considering any event feature.
- Resolve remaining missing instruments using authoritative listing status and
  provider mappings. Verify a licensed independent full-precision source before
  changing close or low-price conflict rules.
- Obtain authoritative exchange closure dates and corporate-action effective
  dates and factors. Keep collecting prospective evidence under the existing
  promotion gates.

## November 16 research queue checkpoint

- **Data coverage** — The November 15 durable audit found 213 of 235 enabled
  symbols current, 12 conflicting or invalid observations and 42 currency
  gaps across the configured audit universe. Current coverage counts price
  observations before all eligibility gates. The November 12 source comparison
  separately found 199 usable enabled symbols. Keep price and currency gates
  in force. Full-precision independent quotes, authoritative listing status
  and closure coverage, and verified corporate-action effective dates and
  factors remain open. [Source comparison](data_sources.md)
- **Prospective tests** — The restored cloud release held two adaptive cohorts
  per horizon, one resolved next-day and zero resolved swing. The disclosure
  study was deployed after the two preceding scans, so it had zero registered
  pairs. Existing scanner, learning and weekly jobs collect and report the
  next qualifying observations. [Adaptive protocol](adaptive_levels.md) · [Disclosure protocol](disclosure_study.md)
- **Promotion and calibration** — Both challengers report insufficient
  history and the liquidity paper filter remains collecting. The current
  freeze, calibration and approval gates continue to apply as outcomes resolve.
  [Weekly preview](https://github.com/ahmedwalidd09/Praecursor-EGX/actions/runs/43802489392)
- **News** — The separate cloud job collects official exchange notices and
  economic RSS links without reading the production database. The local
  dashboard exposes the News view. [Operation and sources](news.md)

Deployment `fdaf838` refreshed the News index using the prior release as
input and retained the prior snapshot as a backup. All three feeds succeeded,
producing 154 links after canonical URL and verified EGX cross-post
deduplication. Chromium verified the published index, personal headline
lookup, filters, paging, publisher links, and navigation at 320, 390 and
1360 px. [News refresh](https://github.com/ahmedwalidd09/Praecursor-EGX/actions/runs/43805080483) · [Regression checks](https://github.com/ahmedwalidd09/Praecursor-EGX/actions/runs/43805076900)

## Correctness and clarity implementation

1. **Verified EGP shortlist** — Implemented `verified-egp-v1`. Freeze the
   newest observation per provider at actual selection time, use only evidence
   at most seven days old, and require agreement on an EGP quote. Compare
   reference close with EGP 0.20 and mean daily close-times-share-volume with
   EGP 250,000. Both boundaries are inclusive. USD and unverified rows remain in
   secondary research. The dimensionless market breadth calculation stays
   equal-weighted. The paired-shortlist benchmark uses the saved eligibility
   universe and reports legacy and new policy cohorts separately. Existing
   paper EGP and risk gates still apply.
2. **Active plans** — `structure-atr-v2` and `swing-atr-v2` are implemented.
   Next-day measured stop distance uses ATR14 / close within 2.5–6.5%. Measured
   target distance uses 1.5 × ATR14 / close within 4–12%. Eligible structural
   levels retain their original priority. Swing uses close + 3 × ATR14 and
   close − ATR14 when those levels are finite and ordered. Reference reward/risk
   uses the saved close; the net scenario subtracts 25 bps of reference from
   reward and adds it to risk. Executable outcomes use the eligible next open.
   Synthetic ATR and emergency numeric replacements are unavailable in active
   plans. The labeled legacy reconstruction keeps its original formula.
   Historical signals and the adaptive shadow protocol stay frozen.
3. **Cloud workspace** — Next implementation checkpoint. The current overview
   reads the laptop SQLite file and local report JSON. Scope and authenticate
   the cloud projection before publishing it.
4. **News summaries and retention** — Pending.
5. **Indicator comparison** — Pending.
6. **Evidence maturity** — Pending.

An isolated November 16 replay of saved run 53 used the original scan timestamp
and 205 stored rows. The raw-unit technical rules qualified 199 rows. With the
verified-EGP condition, 183 qualified; 15 lacked contemporaneous currency
evidence and one quoted in USD. This comparison is retrospective. The original
five picks and outcome rows were preserved. The focused stage-one checks
passed 45 tests.
[Price source example](https://stockanalysis.com/quote/egx/COMI/history/)

Stage one deployed in `a68a2ed`. The stage-two focused checks passed 60 tests,
including clamp boundaries, invalid inputs, chart and Telegram parity, and
legacy reconstruction.

## November 30, 2026 operational & engineering checkpoint

- **Cloud state verified (`77b59ac`)**: CI passed (`43807231003`, `43806585507`), and
  scheduled `Official disclosures` (`46319013732`), `Outcome learning` (`46321514981`),
  `Praecursor News` (`46328166510`), `Daily scanner` (`46330062249`), and
  `Automation Watchdog` (`46343875906`) all succeeded on November 29–30.
  `db-latest` (`2026-11-30T00:40:11Z`) holds `run_id=63`, `price_session=2026-11-29`,
  `target_session=2026-11-30`, `verified_through=2026-11-29`, 202 signals, 113 history
  rows, 30 disclosure events, 5 paper orders (`Paused: prior paper positions remain unresolved`).
  `models-latest` (`2026-11-29T23:11:30Z`) reports `insufficient_history` (`13` next-day,
  `14` swing labelled sessions vs. 40 required).
- **Cloud workspace synchronization**: Hardened `snapshot_transport.py`, `overview.py`,
  and `workspace_snapshot.py` (tracking both `db-latest` and `models-latest` with SHA-256
  digests, ZIP member path/size checks, read-only `immutable=1` + `PRAGMA trusted_schema=OFF`
  + required-table schema checks, retry/backoff, non-mixing partial failures, atomic cache,
  and dry-run release protection in `daily_scan.yml`). Projected cache size is ~538 KB.
- **News summaries & local retention**: `collectors/news.py` now generates deterministic
  factual summaries/excerpts (`extracted_facts`, `official_excerpt`, `summary_ar`) from
  official EGX disclosures while keeping Arab Finance headlines strictly local under their
  personal-use Terms (`news-local-headlines.json`). Active organization count reports
  2 organizations (Egyptian Exchange + Arab Finance), never 3.
- **Indicator inventory & dead-code cleanup**: Removed zero-reference `position_sizing.py`
  and `regime.py`. Renamed misleading daily-OHLCV presentation labels (`Order Flow` →
  `Close-Range Volume Proxy`, `Liq Vacuum` → `Overhead Range Proxy`, `Distribution` →
  `Volume/Progress Proxy`, `VSA Absorption` → `Volume Absorption Proxy`) while preserving
  all serialized keys. Added `indicator_study.py` (`indicator-study-v1`, comparing
  `actual-active-shortlist` and 4 predeclared `retrospective_component_reconstruction`
  policies per `selection_policy` cohort on maturity-purged chronological splits,
  integrated into `export_learning_samples.py` and `weekly_report.py`); on live
  `db-latest`, `verified-egp-v1` has 1 mature eligible session across 10 eligible
  sessions (`1,785` rows) and `legacy-raw-units` has 2 across 5 (`980` rows) vs. 40
  required, so active weights remain unchanged (`insufficient_history`).
- **Evidence maturity & UI clarity**: Updated `home.html`, `dashboard.js`, `landing.html`,
  and `news.js` to display rank vs. paper eligibility, setup score vs. unvalidated probability,
  active vs. shadow plans, `Unknown` when 0 resolved signals exist, and adaptive/disclosure/filter
  gate maturity counts (`12/11/1` 1d adaptive, `12/0/12` 20d adaptive, `9/4/3` disclosure pairs,
  `13/8` of `60` `liquidity_1m_v1` filter sessions). Detailed ledger: [antigravity_progress.md](antigravity_progress.md).
