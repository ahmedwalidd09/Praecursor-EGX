# Automated operation

The watchdog checks the preceding UTC evening cycle when GitHub starts it
after midnight and before 09:00 Cairo. Its log includes a JSON status record
with due times, the latest successful run timestamps and the recovery decision.
Manual weekly previews restore a temporary runner copy and leave the durable
release intact.

New Telegram briefings keep separate text and per-symbol chart receipts.
A missing chart can be sent on recovery using the saved message as its parent.
Accepted and uncertain requests are skipped. An uncertain chart needs manual
reconciliation. A partial chart delivery fails the stage so the ordinary
alert and recovery paths can see it. Legacy text receipts suppress resends
because their chart delivery state is unknown. If a runner dies after Telegram
accepts but before the database reaches the release, acceptance may exist only
in Telegram. Use retained artifacts and owner-visible message history to
reconcile before any manual resend.

GitHub Actions runs the scanner without the laptop being on. The existing encrypted
`TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` secrets supply the bot credentials.

| Workflow | Schedule (UTC) | Work |
| --- | --- | --- |
| Outcome Learning | Sunday–Thursday, 17:15 | Refresh completed prices, verify saved predictions, export their original features, train and validate next-day and swing challengers. |
| Autonomous Scanner | Saturday–Wednesday, 18:30 | Collect prices, scan, save five eligible candidates with reasons, generate charts/dashboard, send the next-session Telegram briefing. Saturday prepares Sunday. |
| Official Disclosures | Sunday–Thursday, hourly at minute 12 from 06:00–17:00 | Archive partial official homepage disclosures and feed health. |
| Weekly Review | Thursday 20:15; Friday 08:15 recovery | Freeze the week's original top-five results, publish JSON/Markdown reports and send an owner Telegram review. Successful deliveries are recorded to suppress routine duplicates. |
| Automation Watchdog | Daily 19:45, 20:45, 21:45, 22:45, 23:45 | Check scheduled runs (`model_learning.yml` before `daily_scan.yml`); dispatch one missing/failed workflow per check after the 15-minute post-due grace window, at most one recovery per workflow/day. Active cloud jobs defer recovery to avoid replacing pending database writes. |
| Checks | Relevant pushes and pull requests | Run the offline regression suite. |
| Automation Alerts | Failed scanner, learning, disclosure, weekly, watchdog or check run | Send the configured owner a Telegram alert linking to the failed run. |

Cairo winter times are 19:15 for learning and 20:30 for the briefing; summer times
are one hour later. GitHub `schedule` triggers can be delayed 14–25+ hours under
platform load, so `infra/cloudflare_scheduler/` provides a deterministic external
`workflow_dispatch` pinger (`scheduled=true`) targeting the exact UTC slots while
keeping GitHub's native crons as fallbacks. Both `daily_scan.yml` and
`model_learning.yml` run a lightweight `preflight` check (`tools/automation_watchdog.py --check-cycle`)
so delayed fallback `schedule` runs skip cleanly when the current cycle already
succeeded, and both workflows also support manual **Run workflow** from Actions.

All work above executes on GitHub-hosted Ubuntu runners. The laptop, desktop
shortcut and local Python server can be off. A platform-wide GitHub outage can
also delay the watchdog; cron is not a guaranteed delivery deadline.

Each scan independently refreshes missing/stale quote-currency evidence for its
five candidates before paper sizing. Scanner and Outcome Learning collection
also save explicit, symbol-matched StockAnalysis quote currencies even when
the price response is unusable. Malformed StockAnalysis candles are omitted
individually so valid rows from the same response can be validated and saved.
Data audits show enabled and configured coverage, each provider's latest
session, canonical source, conflicts and invalid or zero-volume observations.
The audit queues the latest known official notice revision in Arabic and English.
Price-only learning checks both providers even when the primary history is too
short for scoring. Refresh success requires a usable candle for the requested
completed session. Audits label two-decimal display compatibility only when both
providers have the same volume and all four prices fit the displayed rounding
interval. These observations remain unresolved under the canonical price rules.
Public-feed gaps remain unresolved until there is evidence for an exchange
closure or adjustment. Uncertain symbols remain watch-only under existing rules.

Outcome verification keeps every configured session in a dated prediction's
one- or twenty-session horizon. Missing or conflicting evidence occupies its
original position. Resolved observations stay frozen, and later vendor
corrections remain in the price journal. A stored maturity outside the expected
horizon remains unresolved in current measurement and training exports.

Weekly reviews and dashboard prediction history use the first saved pre-open run
for each target session. All saved ranks 1–5 remain visible even when features
are missing or ineligible for training. Reports distinguish target touches from
trade scenarios. Paired performance requires five eligible picks and resolved
outcomes across the matched eligible published universe. Weekly snapshots are
immutable and include the protocol hash, costs, uncertainty and paper drawdown.
Their JSON/Markdown artifacts are retained for 90 days; snapshots persist in the DB.
The weekly period ends on Thursday at the 16:00 Cairo publication cutoff, including
weeks with a configured Thursday closure.

Filter trials run sequentially: observed-EGP turnover >= 1m, then positive
20-session momentum in >=60% of the saved universe. Original five picks and
filter decisions are frozen before the next open; excluded slots stay cash.
The first 60 trial sessions must all resolve, including conservative stop-first
returns for ambiguous barriers. Approval requires positive excess in at least
two 20-session blocks, a positive block-bootstrap lower bound and positive
returns after extra costs. Only approved filters affect future paper eligibility;
the most recently approved filter replaces the prior filter rather than stacking
untested rules. Its definition and approval timestamp enter each paper policy
snapshot. Live rankings are unchanged; model promotion uses its separate gates.
No trial is backfilled, thresholds are not tuned on the evaluation period, and
missing data cannot be silently skipped to reach 60 sessions.

Database-changing jobs share a concurrency group. Training runs separately and
does not hold that database lock, so the briefing can use the last accepted model
while a challenger is training. Price-only learning avoids scoring and publishing
a second set of predictions. Unchanged training inputs, protocol, and library
versions reuse the previous validation decision.

Only compatible features saved before the target session enter training. Missing
or unsettled outcomes stay pending. Chronological, maturity-purged validation,
calibration, and promotion gates remain mandatory; insufficient history or a
failed challenger keeps the incumbent. The initial holdout needs at least 40
sessions; promotion additionally requires three rolling tests, at least 140 mature
sessions and sufficient examples in every purged block. Collecting feedback
does not guarantee that a new model will be promoted each day.

The existing `db-latest` and `models-latest` release assets are mandatory state.
Missing downloads or corrupt/empty history fail the job instead of resetting it.
SQLite backups are checked before upload. Each database job retains a seven-day
recovery snapshot in its artifacts; reports/logs last 30 days and model evaluation
reports last 90 days. Recovery from a damaged release asset is a manual restore
from a successful run's snapshot, avoiding automatic rollback that could discard
newer predictions.

The local desktop dashboard projects a read-only allowlisted research snapshot from
the existing `db-latest` and `models-latest` release assets (never modifying the
local SQLite database, never deserializing remote model pickles, and caching the
validated projection atomically in `data/workspace-cache.json`), with honest fallback
to cached cloud data, local database data, or an explicit unavailable state. Cloud
runs still publish generated HTML/CSV artifacts as Actions artifacts, and preview
or dry-run dispatches do not overwrite production releases.

Detailed implementation phases and remaining evidence gates: [institutional research roadmap](institutional_roadmap.md).
