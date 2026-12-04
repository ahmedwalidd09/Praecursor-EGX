"""Recover missing/failed scheduled cloud work once; never depend on a desktop process."""
import argparse
from datetime import datetime, time, timedelta, timezone
import json
import os
import subprocess
import sys
from zoneinfo import ZoneInfo


DATABASE_WORKFLOWS = ("model_learning.yml", "daily_scan.yml", "weekly_review.yml", "disclosures.yml")
SCHEDULED_DISPATCH_GRACE = timedelta(minutes=5)
RECOVERY_GRACE = timedelta(minutes=15)
PRODUCTION_TITLE_PREFIXES = ("Watchdog recovery", "Scheduled dispatch")


def _cycle_slots(cycle):
    day = cycle.weekday()
    slots = []
    if day in (6, 0, 1, 2, 3):
        slots.extend([("model_learning.yml", time(17, 15)), ("disclosures.yml", time(17, 12))])
    if day in (5, 6, 0, 1, 2):
        slots.append(("daily_scan.yml", time(18, 30)))
    if day in (3, 4):
        slots.append(("weekly_review.yml", time(20, 15) if day == 3 else time(8, 15)))
    return slots


def due_workflows(now):
    # GitHub may start the evening watchdog after UTC midnight. Check its
    # preceding evening cycle while the scanner can still publish pre-open.
    cycle = now.date()
    local = now.astimezone(ZoneInfo("Africa/Cairo"))
    if local.time() < time(9):
        cycle = local.date() - timedelta(days=1)
    due = _cycle_slots(cycle)
    return [(name, datetime.combine(cycle, stamp, timezone.utc)) for name, stamp in due
            if datetime.combine(cycle, stamp, timezone.utc) <= now]


def latest_due_slot(workflow: str, now: datetime, lookahead: timedelta = timedelta(0)) -> datetime | None:
    cutoff = now + lookahead
    base_date = cutoff.date()
    candidates = []
    for day_offset in range(-1, 8):
        cycle = base_date - timedelta(days=day_offset)
        for name, stamp in _cycle_slots(cycle):
            if name != workflow:
                continue
            slot = datetime.combine(cycle, stamp, timezone.utc)
            if slot <= cutoff:
                candidates.append(slot)
    return max(candidates, default=None)


def _parse_timestamp(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def is_production_run(run: dict) -> bool:
    return run.get("head_branch") == "main" and (
        run.get("event") == "schedule"
        or str(run.get("display_title", "")).startswith(PRODUCTION_TITLE_PREFIXES)
    )


def _in_due_window(run: dict, due: datetime, *, allow_schedule_grace: bool = False) -> bool:
    created_raw = run.get("created_at")
    if not created_raw:
        return False
    created = _parse_timestamp(created_raw)
    if allow_schedule_grace or str(run.get("display_title", "")).startswith("Scheduled dispatch"):
        return created >= due - SCHEDULED_DISPATCH_GRACE
    return created >= due


def needs_recovery(runs, due, now=None):
    recent = [r for r in runs if is_production_run(r) and _in_due_window(r, due)]
    if any(r.get("status") != "completed" or r.get("conclusion") == "success" for r in recent):
        return False
    if any(str(r.get("display_title", "")).startswith("Watchdog recovery") for r in recent):
        return False
    if now is not None and not recent and now < due + RECOVERY_GRACE:
        return False
    return True


def cycle_already_completed(
    workflow: str,
    runs: list[dict],
    now: datetime,
    current_run_id: int | str | None = None,
) -> tuple[bool, dict]:
    slot = latest_due_slot(workflow, now, lookahead=SCHEDULED_DISPATCH_GRACE)
    if slot is None:
        return False, {"skip": False, "workflow": workflow, "slot": None, "reason": "no_due_slot"}
    for run in runs:
        if current_run_id is not None and str(run.get("id")) == str(current_run_id):
            continue
        if not is_production_run(run):
            continue
        if not _in_due_window(run, slot, allow_schedule_grace=True):
            continue
        if run.get("status") == "completed" and run.get("conclusion") == "success":
            return True, {
                "skip": True,
                "workflow": workflow,
                "slot": slot.isoformat(),
                "completed_run_id": run.get("id"),
                "completed_at": run.get("created_at"),
                "display_title": run.get("display_title"),
            }
    return False, {
        "skip": False,
        "workflow": workflow,
        "slot": slot.isoformat(),
        "reason": "cycle_not_yet_completed",
    }


def _write_github_output(skip: bool) -> None:
    output_path = os.environ.get("GITHUB_OUTPUT")
    if not output_path:
        return
    with open(output_path, "a", encoding="utf-8") as handle:
        handle.write(f"skip={'true' if skip else 'false'}\n")


def check_cycle_cli(workflow: str) -> int:
    now = datetime.now(timezone.utc)
    try:
        repo = os.environ["GITHUB_REPOSITORY"]
        current_run_id = os.environ.get("GITHUB_RUN_ID")
        response = subprocess.run(
            ["gh", "api", f"repos/{repo}/actions/workflows/{workflow}/runs?per_page=30"],
            check=True,
            capture_output=True,
            text=True,
        )
        runs = json.loads(response.stdout)["workflow_runs"]
        skip, payload = cycle_already_completed(workflow, runs, now, current_run_id=current_run_id)
    except (subprocess.SubprocessError, OSError, KeyError, json.JSONDecodeError) as exc:
        skip = False
        payload = {
            "skip": False,
            "workflow": workflow,
            "reason": "api_error_fail_open",
            "error": str(exc),
        }
    print(json.dumps(payload), flush=True)
    _write_github_output(skip)
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="Praecursor-EGX Cloud Automation Watchdog")
    parser.add_argument("--check-cycle", dest="check_cycle", metavar="WORKFLOW",
                        help="Check if WORKFLOW already succeeded for the current due slot.")
    parser.add_argument("--dry-run", action="store_true",
                        help="Check schedules without dispatching recovery runs.")
    args = parser.parse_args([] if argv is None else argv)

    if args.check_cycle:
        return check_cycle_cli(args.check_cycle)

    repo = os.environ["GITHUB_REPOSITORY"]
    now = datetime.now(timezone.utc)
    preview = args.dry_run or os.environ.get("PREVIEW") == "true"
    due_by_workflow = dict(due_workflows(now))
    candidates = []
    statuses = {}
    busy = False
    for workflow in DATABASE_WORKFLOWS:
        response = subprocess.run(["gh", "api", f"repos/{repo}/actions/workflows/{workflow}/runs?per_page=30"],
                                  check=True, capture_output=True, text=True)
        runs = json.loads(response.stdout)["workflow_runs"]
        busy = busy or any(r.get("status") != "completed" for r in runs)
        due = due_by_workflow.get(workflow)
        production = [r for r in runs if is_production_run(r)]
        last_success = max((r["created_at"] for r in production if r.get("conclusion") == "success"), default=None)
        recover = due is not None and needs_recovery(runs, due, now=now)
        status = dict(due_at=due.isoformat() if due else None, last_success_run_created_at=last_success,
                      state="outside_due_window", reason=None)
        if due is not None:
            recent = [r for r in production if _in_due_window(r, due)]
            if any(r.get("conclusion") == "success" for r in recent):
                status["state"] = "healthy"
            elif any(r.get("status") != "completed" for r in recent):
                status["state"] = "waiting"
            elif not recent and now < due + RECOVERY_GRACE:
                status.update(state="waiting", reason="Within post-due grace window")
            else:
                status.update(state="failed", reason="Scheduled run missing or unsuccessful" if recover else "Recovery attempt exhausted")
        statuses[workflow] = status
        if recover:
            candidates.append(workflow)
    # GitHub concurrency holds only one pending job. Never flood the shared database queue.
    action = ("defer_active_writer" if busy and candidates else "preview_recovery" if candidates and preview
              else "dispatch_recovery" if candidates else "none")
    print(json.dumps(dict(as_of=now.isoformat(), workflows=statuses, action=action,
                          next_workflow=candidates[0] if candidates else None)), flush=True)
    if action == "dispatch_recovery":
        subprocess.run(["gh", "workflow", "run", candidates[0], "--repo", repo, "--ref", "main",
                        "-f", "recovery=true"], check=True)
    elif busy:
        print("Cloud work is still active; recovery deferred to the next watchdog check")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
