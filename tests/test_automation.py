from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
import re
import sqlite3
import subprocess
import tomllib
from unittest.mock import Mock, patch

import pandas as pd
import pytest

from praecursor.collectors.fake_market_data_source import FakeMarketDataSource
from praecursor.collectors.collection_result import CollectionResult
from praecursor.storage.price_cache import PriceCache
from praecursor.workflows.scanner import ScannerWorkflow
from tools import automation_watchdog
from tools.database_state import check_database, backup_database
from tools.notify_workflow_failure import failure_message
from tools.run_autonomous_pipeline import run_pipeline
from tools.track_outcomes import track_outcomes


def test_prices_only_collects_without_scoring_or_publishing(tmp_path):
    scorer = Mock()
    scorer.score.side_effect = AssertionError("Prices refresh must not score")
    workflow = ScannerWorkflow(lookback_days=450, minimum_bars=200,
        source_name="fake_market_data", market_data_source=FakeMarketDataSource(),
        price_cache=PriceCache(database_path=tmp_path / "prices.db"),
        enable_consensus=False, scorer=scorer)
    with patch.object(workflow.report_writer, "write") as reports, \
         patch.object(workflow.dashboard_writer, "write") as dashboard, \
         patch.object(workflow.history_store, "save_run") as history:
        result = workflow.run(symbols=["COMI", "HRHO"], end_date=date(2026, 7, 27), prices_only=True)
    assert result.success_count == 2 and not result.errors
    assert result.history_run_id is None and result.report_path is None
    assert workflow.price_cache.count("COMI", "fake_market_data") > 200
    for operation in (scorer.score, reports, dashboard, history):
        operation.assert_not_called()


@pytest.mark.parametrize("primary_count", [0, 1])
def test_price_refresh_accepts_short_histories_and_checks_secondary(tmp_path, primary_count):
    session = date(2026, 7, 27)
    primary = FakeMarketDataSource()
    secondary = FakeMarketDataSource("secondary")
    bar = primary._create_price_bar(session, 0)
    primary.fetch_history = Mock(return_value=CollectionResult("COMI", primary.name, [bar] * primary_count))
    secondary.fetch_history = Mock(return_value=CollectionResult("COMI", secondary.name, [bar]))
    cache = PriceCache(tmp_path / "prices.db")
    workflow = ScannerWorkflow(minimum_bars=251, source_name=primary.name, market_data_source=primary,
                               consensus_data_sources=[secondary], price_cache=cache)
    result = workflow.run(symbols=["COMI"], end_date=session, prices_only=True)
    assert result.success_count == 1 and result.history_run_id is None
    assert result.symbol_results[0].verification_sources == primary_count + 1
    assert cache.count("COMI", primary.name) == primary_count
    assert cache.count("COMI", secondary.name) == 1
    secondary.fetch_history.assert_called_once()


def test_consensus_reports_the_wrong_session_instead_of_using_an_older_close():
    primary = FakeMarketDataSource()
    early = primary._create_price_bar(date(2026, 7, 26), 0)
    current = primary._create_price_bar(date(2026, 7, 27), 1)
    result, message = ScannerWorkflow._calculate_consensus(
        object.__new__(ScannerWorkflow), "COMI",
        CollectionResult("COMI", "primary", [early, current]),
        [CollectionResult("COMI", "secondary", [early])])
    assert result is None
    assert "2026-07-27" in message and "secondary through 2026-07-26" in message


def test_database_backup_requires_real_history_and_preserves_it(tmp_path):
    source, backup = tmp_path / "state.db", tmp_path / "backup.db"
    with pytest.raises(sqlite3.OperationalError):
        check_database(source)
    assert not source.exists()
    with sqlite3.connect(source) as conn:
        for table in ("source_prices", "scanner_signals", "scanner_runs"):
            conn.execute(f"CREATE TABLE {table} (id)")
            conn.execute(f"INSERT INTO {table} VALUES (1)")
    backup_database(source, backup)
    check_database(backup)
    with sqlite3.connect(source) as conn:
        conn.execute("DELETE FROM scanner_signals")
    with pytest.raises(ValueError, match="scanner_signals"):
        backup_database(source, backup)
    check_database(backup)
    source.write_bytes(b"corrupted")
    with pytest.raises(sqlite3.DatabaseError):
        check_database(source)


def test_scoring_failure_excludes_symbol_without_aborting_scan(tmp_path):
    workflow = ScannerWorkflow(lookback_days=450, minimum_bars=200,
        source_name="fake_market_data", market_data_source=FakeMarketDataSource(),
        price_cache=PriceCache(database_path=tmp_path / "prices.db"),
        enable_consensus=False, enable_history=False, enable_archive_reports=False)
    real_score = workflow.scorer.score
    def score(stock):
        if stock.symbol == "COMI":
            raise ValueError("Invalid indicator input")
        return real_score(stock)
    with patch.object(workflow.scorer, "score", side_effect=score) as scorer, \
         patch.object(workflow.report_writer, "write"), \
         patch.object(workflow.markdown_report_writer, "write"), \
         patch.object(workflow.dashboard_writer, "write"):
        result = workflow.run(symbols=["COMI", "HRHO"], end_date=date(2026, 7, 27))
    assert result.success_count == 1 and result.errors == {"COMI": "Invalid indicator input"}
    assert scorer.call_count == 2  # One scoring pass after market context is available.


def test_outcome_errors_are_not_reported_as_success(tmp_path):
    with pytest.raises(sqlite3.OperationalError):
        track_outcomes(tmp_path / "missing.db")
    with patch("tools.track_outcomes.check_database"), \
         patch("tools.track_outcomes.AccuracyTracker.evaluate_outcomes", side_effect=RuntimeError("broken")):
        with pytest.raises(RuntimeError, match="broken"):
            track_outcomes(tmp_path / "missing.db")
    with patch("tools.run_autonomous_pipeline.run_stage", side_effect=[True, False, True, True, True]):
        assert run_pipeline(tmp_path, tmp_path / "logs", run_date=date(2026, 11, 7)) == 1
    assert not json.loads((tmp_path / "data/scan_status.json").read_text())["completed"]


def test_training_reuses_same_input_but_reacts_to_labels_and_protocol(tmp_path, monkeypatch):
    from tools import retrain_models as training
    original_root = training.ROOT
    for name in ("src/praecursor/ml/validation.py", "src/praecursor/ml/features.py",
                 "src/praecursor/analysis/outcomes.py", "src/praecursor/ml/rolling.py", "tools/retrain_models.py"):
        target = tmp_path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((original_root / name).read_bytes())
    monkeypatch.setattr(training, "ROOT", tmp_path)
    trainer = Mock(side_effect=lambda *args, **kwargs: dict(status="evaluated", promoted=False))
    monkeypatch.setattr(training, "train_validate", trainer)
    frame = pd.DataFrame(dict(session=["2026-11-05", "2026-11-04"], symbol=["A", "B"],
                              next_day_target_hit=[1, 0], swing_target_hit=[None, None]))
    training.train_published_if_changed(frame, "next_day")
    assert training.train_published_if_changed(frame.iloc[::-1], "next_day")["reused_validation"]
    frame.loc[0, "swing_target_hit"] = 1
    training.train_published_if_changed(frame, "next_day")
    assert trainer.call_count == 1
    frame.loc[0, "next_day_target_hit"] = 0
    training.train_published_if_changed(frame, "next_day")
    assert trainer.call_count == 2
    with (tmp_path / "src/praecursor/ml/validation.py").open("a") as f:
        f.write("\n# revised protocol\n")
    training.train_published_if_changed(frame, "next_day")
    assert trainer.call_count == 3
    assert trainer.call_args_list[1].kwargs["input_fingerprint"] != trainer.call_args_list[2].kwargs["input_fingerprint"]


def test_alert_escapes_workflow_text():
    assert "Scanner &lt;failed&gt;" in failure_message("Scanner <failed>", "https://github.com/run")


def test_watchdog_recognizes_scheduled_dispatch_and_grace_window():
    due = datetime(2026, 11, 10, 18, 30, tzinfo=timezone.utc)
    scheduled_dispatch = {
        "created_at": "2026-11-10T18:28:00Z",
        "status": "completed",
        "conclusion": "success",
        "event": "workflow_dispatch",
        "display_title": "Scheduled dispatch - scanner",
        "head_branch": "main",
    }
    assert not automation_watchdog.needs_recovery([scheduled_dispatch], due)

    manual_preview = {
        **scheduled_dispatch,
        "display_title": "Daily scanner",
    }
    assert automation_watchdog.needs_recovery([manual_preview], due)

    # Grace window suppresses racing an on-time trigger when no runs exist yet,
    # but recovers immediately if a run in the window already failed.
    assert not automation_watchdog.needs_recovery([], due, now=due + timedelta(minutes=5))
    failed_early = {**scheduled_dispatch, "created_at": "2026-11-10T18:31:00Z", "conclusion": "failure"}
    assert automation_watchdog.needs_recovery([failed_early], due, now=due + timedelta(minutes=5))
    assert automation_watchdog.needs_recovery([], due, now=due + timedelta(minutes=20))


def test_watchdog_recovers_learning_before_scanner_and_defers_when_busy(monkeypatch):
    sunday = datetime(2026, 11, 15, 19, 45, tzinfo=timezone.utc)
    monkeypatch.setattr(
        automation_watchdog,
        "datetime",
        Mock(
            now=Mock(return_value=sunday),
            combine=datetime.combine,
            fromisoformat=datetime.fromisoformat,
        ),
    )
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repo")
    monkeypatch.delenv("PREVIEW", raising=False)

    learning_runs: list[dict] = []
    scanner_runs: list[dict] = []
    dispatched: list[list[str]] = []

    def gh(command, **kwargs):
        if command[1] == "api":
            path = command[2]
            if "/model_learning.yml/" in path:
                runs = learning_runs
            elif "/daily_scan.yml/" in path:
                runs = scanner_runs
            else:
                runs = []
            return Mock(stdout=json.dumps({"workflow_runs": runs}))
        dispatched.append(command)
        return Mock(stdout="")

    monkeypatch.setattr(automation_watchdog.subprocess, "run", gh)

    # Both model_learning.yml and daily_scan.yml missing -> learning recovers first.
    automation_watchdog.main([])
    assert dispatched == [
        ["gh", "workflow", "run", "model_learning.yml", "--repo", "owner/repo", "--ref", "main", "-f", "recovery=true"]
    ]

    # Once model_learning.yml has succeeded via Scheduled dispatch, daily_scan.yml recovers next.
    dispatched.clear()
    learning_runs.append(
        {
            "created_at": "2026-11-15T17:15:30Z",
            "status": "completed",
            "conclusion": "success",
            "event": "workflow_dispatch",
            "display_title": "Scheduled dispatch - learning",
            "head_branch": "main",
        }
    )
    automation_watchdog.main([])
    assert dispatched == [
        ["gh", "workflow", "run", "daily_scan.yml", "--repo", "owner/repo", "--ref", "main", "-f", "recovery=true"]
    ]

    # If any DB workflow is active, defer recovery cleanly without overlapping DB writes.
    dispatched.clear()
    scanner_runs.append({"status": "in_progress", "head_branch": "main"})
    automation_watchdog.main([])
    assert dispatched == []


def test_preflight_cycle_already_completed_skips_redundant_schedule_and_handles_edge_cases(tmp_path, monkeypatch):
    tue_completed = {
        "id": 1001,
        "created_at": "2026-11-10T18:30:10Z",
        "status": "completed",
        "conclusion": "success",
        "event": "workflow_dispatch",
        "display_title": "Scheduled dispatch - scanner",
        "head_branch": "main",
    }

    # Delayed fallback schedule run same evening or next morning -> skip=True
    for delayed_now in (
        datetime(2026, 11, 10, 19, 0, tzinfo=timezone.utc),
        datetime(2026, 11, 11, 10, 30, tzinfo=timezone.utc),
    ):
        skip, info = automation_watchdog.cycle_already_completed(
            "daily_scan.yml", [tue_completed], delayed_now, current_run_id="2002"
        )
        assert skip is True
        assert info["completed_run_id"] == 1001

    # Self run ID is ignored
    skip_self, _ = automation_watchdog.cycle_already_completed(
        "daily_scan.yml", [tue_completed], datetime(2026, 11, 10, 19, 0, tzinfo=timezone.utc), current_run_id=1001
    )
    assert skip_self is False

    # Failed run or manual preview does not skip
    for non_prod in (
        {**tue_completed, "conclusion": "failure"},
        {**tue_completed, "display_title": "Daily scanner"},
    ):
        skip_non_prod, _ = automation_watchdog.cycle_already_completed(
            "daily_scan.yml", [non_prod], datetime(2026, 11, 10, 19, 0, tzinfo=timezone.utc), current_run_id=2002
        )
        assert skip_non_prod is False

    # Early external trigger at Wed 18:29:00Z anchors to Wed 18:30Z (not Tue 18:30Z)
    skip_next_day, info_next = automation_watchdog.cycle_already_completed(
        "daily_scan.yml",
        [tue_completed],
        datetime(2026, 11, 11, 18, 29, tzinfo=timezone.utc),
        current_run_id=2003,
    )
    assert skip_next_day is False
    assert info_next["slot"] == "2026-11-11T18:30:00+00:00"

    # CLI writes GITHUB_OUTPUT=true on match and fails open on gh api errors
    gh_out = tmp_path / "github_output.txt"
    monkeypatch.setenv("GITHUB_OUTPUT", str(gh_out))
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repo")
    monkeypatch.setenv("GITHUB_RUN_ID", "2002")
    monkeypatch.setattr(
        automation_watchdog,
        "datetime",
        Mock(
            now=Mock(return_value=datetime(2026, 11, 10, 19, 0, tzinfo=timezone.utc)),
            combine=datetime.combine,
            fromisoformat=datetime.fromisoformat,
        ),
    )

    with patch.object(
        automation_watchdog.subprocess,
        "run",
        return_value=Mock(stdout=json.dumps({"workflow_runs": [tue_completed]})),
    ):
        assert automation_watchdog.main(["--check-cycle", "daily_scan.yml"]) == 0
    assert gh_out.read_text(encoding="utf-8").splitlines()[-1] == "skip=true"

    with patch.object(
        automation_watchdog.subprocess,
        "run",
        side_effect=subprocess.CalledProcessError(1, ["gh", "api"]),
    ):
        assert automation_watchdog.main(["--check-cycle", "daily_scan.yml"]) == 0
    assert gh_out.read_text(encoding="utf-8").splitlines()[-1] == "skip=false"


def test_step3_workflows_yaml_and_cloudflare_scheduler_contract():
    yaml = pytest.importorskip("yaml")
    root = Path(__file__).resolve().parents[1]
    wf_dir = root / ".github" / "workflows"

    parsed = {}
    for name in ("daily_scan.yml", "model_learning.yml", "automation_watchdog.yml"):
        parsed[name] = yaml.safe_load((wf_dir / name).read_text(encoding="utf-8"))
        # Note: PyYAML parses unquoted `on:` as boolean True in YAML 1.1.
        triggers = parsed[name].get("on") or parsed[name].get(True)
        assert "scheduled" in triggers["workflow_dispatch"]["inputs"]

    # Preflight wiring and preserved DB concurrency + Step 2 snapshot steps
    for wf_name, main_job in (("daily_scan.yml", "run-scanner"), ("model_learning.yml", "outcomes")):
        jobs = parsed[wf_name]["jobs"]
        assert "preflight" in jobs
        assert jobs[main_job]["needs"] == "preflight"
        assert "needs.preflight.outputs.skip != 'true'" in jobs[main_job]["if"]
        assert jobs[main_job]["concurrency"]["group"] == "daily-egx-scan"
        assert jobs[main_job]["concurrency"]["cancel-in-progress"] is False
        all_step_runs = "\n".join(str(step.get("run", "")) for step in jobs[main_job]["steps"])
        assert "workspace-snapshot.json.gz" in all_step_runs

    assert "workspace-snapshot.json.gz" in "\n".join(
        str(step.get("run", "")) for step in parsed["model_learning.yml"]["jobs"]["train"]["steps"]
    )

    # Cloudflare Worker wrangler.toml + index.js contract against GitHub workflows
    wrangler_path = root / "infra" / "cloudflare_scheduler" / "wrangler.toml"
    worker_path = root / "infra" / "cloudflare_scheduler" / "src" / "index.js"
    wrangler = tomllib.loads(wrangler_path.read_text(encoding="utf-8"))
    worker_src = worker_path.read_text(encoding="utf-8")

    crons = wrangler["triggers"]["crons"]
    assert len(crons) == 3
    for cron_expr in crons:
        assert f'"{cron_expr}"' in worker_src
        block_match = re.search(
            rf'"{re.escape(cron_expr)}":\s*Object\.freeze\(\{{(.*?)\}}\)',
            worker_src,
            re.DOTALL,
        )
        assert block_match is not None, f"Missing dispatch block for {cron_expr}"
        block = block_match.group(1)
        wf_match = re.search(r'workflow:\s*"([^"]+)"', block)
        assert wf_match is not None
        target_wf = wf_match.group(1)
        assert (wf_dir / target_wf).is_file()
        triggers = parsed[target_wf].get("on") or parsed[target_wf].get(True)
        allowed_inputs = set(triggers["workflow_dispatch"]["inputs"])
        input_keys = set(re.findall(r'(\w+):\s*"[^"]*"', block.split("inputs:", 1)[1]))
        assert input_keys.issubset(allowed_inputs)


def test_weekly_review_workflow_publishes_workspace_snapshot():
    yaml = pytest.importorskip("yaml")
    root = Path(__file__).resolve().parents[1]
    wf_path = root / ".github" / "workflows" / "weekly_review.yml"
    parsed = yaml.safe_load(wf_path.read_text(encoding="utf-8"))

    assert parsed["concurrency"]["group"] == "daily-egx-scan"
    assert parsed["concurrency"]["cancel-in-progress"] is False

    steps = parsed["jobs"]["review"]["steps"]
    install_runs = "\n".join(str(step.get("run", "")) for step in steps if "pip install" in str(step.get("run", "")))
    assert "beautifulsoup4" in install_runs

    by_name = {step.get("name"): idx for idx, step in enumerate(steps) if step.get("name")}
    persist_idx = by_name["Persist Outcomes and Delivery Receipt"]
    snapshot_idx = by_name["Build and Publish Pre-Projected Workspace Snapshot"]
    assert snapshot_idx > persist_idx

    expected_if = "always() && steps.restore.outcome == 'success' && inputs.dry_run != true"
    assert steps[persist_idx]["if"] == expected_if
    snapshot_step = steps[snapshot_idx]
    assert snapshot_step["if"] == expected_if
    snapshot_run = str(snapshot_step.get("run", ""))
    assert "tools/build_workspace_snapshot.py" in snapshot_run
    assert "--db-archive database/praecursor.db.gz" in snapshot_run
    assert "--models-archive data/model-state.zip" in snapshot_run
    assert "models-latest" in snapshot_run
    assert "gh release upload db-latest database/workspace-snapshot.json.gz --clobber" in snapshot_run


def test_vendored_tvdatafeed_and_no_dead_git_dependency():
    from praecursor.collectors._tvdatafeed import Interval, TvDatafeed
    from praecursor.collectors.tradingview_source import TradingViewSource

    assert TradingViewSource is not None
    assert Interval.in_daily.value == "1D"
    assert Interval.in_15_minute.value == "15"

    raw = '{"s":[{"i":0,"v":[1700000000,10.0,11.0,9.5,10.5,12345]}]}'
    df = TvDatafeed._TvDatafeed__create_df(raw, "EGX:COMI")
    assert df is not None
    assert list(df.columns) == ["symbol", "open", "high", "low", "close", "volume"]
    assert len(df) == 1
    assert df.iloc[0]["symbol"] == "EGX:COMI"
    assert df.iloc[0]["open"] == 10.0
    assert df.iloc[0]["high"] == 11.0
    assert df.iloc[0]["low"] == 9.5
    assert df.iloc[0]["close"] == 10.5
    assert df.iloc[0]["volume"] == 12345.0

    root = Path(__file__).resolve().parents[1]
    for name in ("pyproject.toml", "requirements.txt"):
        assert "rongardF/tvdatafeed" not in (root / name).read_text(encoding="utf-8")


def test_desktop_checks_publish_release_sets_repo_context():
    yaml = pytest.importorskip("yaml")
    root = Path(__file__).resolve().parents[1]
    wf_path = root / ".github" / "workflows" / "desktop_checks.yml"
    parsed = yaml.safe_load(wf_path.read_text(encoding="utf-8"))

    steps = parsed["jobs"]["publish-windows-release"]["steps"]
    publish_step = next(s for s in steps if s.get("name") == "Publish tagged Windows release assets")
    assert publish_step["env"]["GH_REPO"] == "${{ github.repository }}"
    run_script = str(publish_step["run"])
    for subcmd in ("gh release view", "gh release upload", "gh release create"):
        assert f'{subcmd} "$TAG"' in run_script
        assert '--repo "$GH_REPO"' in run_script
