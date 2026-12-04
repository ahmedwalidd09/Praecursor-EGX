# External Deterministic `workflow_dispatch` Pinger

GitHub-hosted `schedule` triggers can queue for **14–25+ hours** during platform load spikes. This lightweight external scheduler dispatches `workflow_dispatch` directly on the exact UTC slots so `model_learning.yml`, `daily_scan.yml`, and `automation_watchdog.yml` start on time while keeping GitHub's native `schedule` triggers as an automatic fallback.

---

## Option A — Cloudflare Worker (Recommended, 3 Steps)

1. **Create a scoped fine-grained GitHub PAT**
   - GitHub → **Settings → Developer settings → Personal access tokens → Fine-grained tokens**.
   - **Repository access**: *Only select repositories* → `ahmedwalidd09/Praecursor-EGX`.
   - **Repository permissions**: `Actions: Read and write` (no other write permissions needed).

2. **Authenticate Wrangler and store the secret** (from `infra/cloudflare_scheduler/`):
   ```powershell
   npx wrangler login
   npx wrangler secret put GITHUB_TOKEN
   ```
   Paste the fine-grained PAT when prompted. Never commit tokens into `wrangler.toml` or `.env`.

3. **Deploy the Worker**:
   ```powershell
   npx wrangler deploy
   ```
   Cloudflare activates the three UTC Cron Triggers declared in `wrangler.toml` (`15 17 * * SUN-THU`, `30 18 * * SAT,SUN,MON,TUE,WED`, `45 19,21 * * *`).

---

## Option B — Zero-CLI Alternative (`cron-job.org`)

Create three free cron jobs targeting `https://api.github.com/repos/ahmedwalidd09/Praecursor-EGX/actions/workflows/<workflow>/dispatches` with HTTP method **`POST`** and headers:
- `Authorization: Bearer <FINE_GRAINED_GITHUB_PAT>`
- `Accept: application/vnd.github+json`
- `X-GitHub-Api-Version: 2022-11-28`
- `Content-Type: application/json`

| Workflow | UTC Schedule | Request Body (JSON) |
| --- | --- | --- |
| `model_learning.yml` | `17:15 UTC` Sun–Thu | `{"ref":"main","inputs":{"scheduled":"true"}}` |
| `daily_scan.yml` | `18:30 UTC` Sat–Wed | `{"ref":"main","inputs":{"scheduled":"true"}}` |
| `automation_watchdog.yml` | `19:45` & `21:45 UTC` Daily | `{"ref":"main","inputs":{"scheduled":"true","dry_run":"false"}}` |

---

## Why Running Both Pinger + Fallback Cron + Watchdog Is Safe

1. **Pre-flight cycle deduplication**: `daily_scan.yml` and `model_learning.yml` run `python3 tools/automation_watchdog.py --check-cycle <workflow>` in a lightweight `preflight` job. If the current due slot already succeeded on `main` (via `"Scheduled dispatch - ..."`, `"Watchdog recovery - ..."`, or `schedule`), a late duplicate fallback run exits cleanly before restoring the DB or sending Telegram.
2. **DB writer serialization**: `run-scanner`, `outcomes`, `disclosures`, and `weekly_review` share the job-level `daily-egx-scan` concurrency group (`cancel-in-progress: false`).
3. **Receipt & session-date anchoring**: `src/praecursor/core/sessions.py` anchors scans on the completed price session, and `src/praecursor/notifications/owner_briefing.py` records `telegram_owner_receipts` + `telegram_owner_charts` to prevent duplicate Telegram deliveries.
