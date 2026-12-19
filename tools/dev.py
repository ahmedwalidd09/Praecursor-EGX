"""Short local development commands. Run from the repository root."""
import argparse
from importlib.util import find_spec
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def command(task, targets):
    if task == "usage":
        if ccusage := shutil.which("ccusage"):
            return [ccusage, "codex", "daily"]
        return [shutil.which("npx") or "npx", "ccusage@20.1.3", "codex", "daily"]
    if task == "status":
        return (["rtk"] if shutil.which("rtk") else []) + ["git", "status", "--short"]
    if task == "profile":
        (ROOT / "reports").mkdir(exist_ok=True)
        return ["py-spy", "record", "-o", "reports/profile.svg", "--", sys.executable,
                "-m", "pytest", "-q", *targets]
    args = [sys.executable, "-m", "pytest", "-q", "--tb=short", "--disable-warnings"]
    if not targets:
        if find_spec("testmon"):
            args.append("--testmon")
        else:
            print("testmon unavailable. Running all engine tests.", flush=True)
        targets = ["tests", "--ignore=tests/desktop"]
    return args + targets


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task", choices=("test", "usage", "status", "profile"))
    parser.add_argument("targets", nargs="*", help="pytest files or node IDs")
    args = parser.parse_args()
    if args.task == "profile" and not args.targets:
        parser.error("Specify a test to profile")
    if args.task in ("usage", "status") and args.targets:
        parser.error("Only test and profile take targets")
    cmd = command(args.task, args.targets)
    try:
        return subprocess.call(cmd, cwd=ROOT)
    except FileNotFoundError:
        parser.error(f"{cmd[0]} is unavailable. See docs/development.md for setup.")


if __name__ == "__main__":
    raise SystemExit(main())
