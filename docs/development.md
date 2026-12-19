# Working on Praecursor

Run commands from the repository root in a Python 3.11 development environment.
The packaged app needs none of these tools. Keep the desktop environment separate.

## Routine checks

Install once with `python -m pip install -e ".[dashboard,dev]" httpx` in the existing engine environment. Keep the normal engine requirements installed.

| Command | Behavior |
| --- | --- |
| `python tools/dev.py test tests/test_automation.py` | Run a selected file with short tracebacks. An explicit test selection always runs. |
| `python tools/dev.py test` | Run the engine suite and learn its dependencies with testmon. Subsequent runs select affected tests. Without testmon the full engine suite runs. |
| `python tools/dev.py status` | Compact read-only Git status with RTK if available, otherwise Git. On Windows, install RTK separately with `winget install rtk-ai.rtk`. |
| `python tools/dev.py usage` | Run ccusage on the current user's local Codex logs. Falls back to Node's npx and ccusage 20.1.3, which may prompt to download it. Totals include other projects and exclude sessions unavailable locally. |
| `python tools/dev.py profile tests/test_automation.py` | Record the chosen test under py-spy and write `reports/profile.svg`. Requires OS profiling permissions. |

For desktop keyboard coverage, install `pytest-qt>=4.4,<5` in the desktop venv. Run `.\.venv-desktop\Scripts\python.exe -m pytest tests/desktop -q`.
Before shipping, always run the full desktop suite and `python -m pytest tests --ignore=tests/desktop -q`. Test selection can miss data-only changes. No agent hooks or automatic command rewriting are required.

## Optional research tools

Use a separate environment with `python -m pip install -e ".[research]"`. These reports never write to the trading database, alter a symbol, or promote a model.

- `python -m tools.feature_health` compares missing values in the last two 20-session windows of `data/published_samples.csv` from the learning export. Pass a different CSV as the first argument or change window length with `--sessions 30`. Only current-version, published features are accepted. Incomplete history is reported.
- Add `--drift` to validate turnover and completeness with Pandera and write `reports/feature_drift.html` with Evidently. It compares features that vary in both windows. Distribution changes alone cannot establish a loss of predictive accuracy. Check that the command succeeded before viewing the file.
- `python tools/audit_symbols.py borsa.json` compares an offline [Borsa](https://github.com/7ashraf/borsa) unfiltered `/v1/stocks` JSON export against `config/symbols.csv`. Add `--suggest` for RapidFuzz name suggestions. Confirm every proposed match independently. Catalog entries can be stale and provider feeds can overlap.

## Automatic checks

The engine CI job includes Hypothesis candle tests. Separate jobs run actionlint and exercise research reports on isolated test data. Windows CI includes pytest-qt and the existing package smoke test. No CI job needs live market data for these checks.
