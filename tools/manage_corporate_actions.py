"""Manage and audit authoritative corporate_actions records."""
from __future__ import annotations

import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from praecursor.analysis.corporate_actions import (
    DEFAULT_MANIFEST,
    audit_corporate_actions,
    sync_corporate_actions,
    upsert_corporate_action,
)
from praecursor.storage.database import DATABASE, connect


def _open_readonly(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True)
    conn.execute("PRAGMA trusted_schema=OFF")
    return conn


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Audit or sync authoritative EGX corporate_actions records.")
    parser.add_argument("--db", type=Path, default=DATABASE, help="SQLite database path.")
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST, help="Path to corporate_actions.json manifest.")
    parser.add_argument("--sync", action="store_true", help="Sync manifest and disclosure_events into corporate_actions.")
    parser.add_argument("--no-disclosures", action="store_true", help="Skip scanning disclosure_events during --sync.")
    parser.add_argument("--audit", action="store_true", help="Run read-only audit of corporate_actions and price jumps.")
    parser.add_argument("--add", action="store_true", help="Add or update a single corporate action record.")
    parser.add_argument("--symbol", type=str, help="EGX symbol (for --add).")
    parser.add_argument("--effective-session", type=str, help="Effective ex-date YYYY-MM-DD (for --add).")
    parser.add_argument("--action-type", type=str, default="stock_split", help="Action type (for --add).")
    parser.add_argument("--price-factor", type=float, default=0.0, help="Split adjustment factor (for --add).")
    parser.add_argument("--source-url", type=str, help="Authoritative https:// URL (for --add).")
    parser.add_argument("--ratio-text", type=str, default=None, help="Human-readable ratio text (for --add).")
    parser.add_argument("--notes", type=str, default=None, help="Audit notes (for --add).")
    parser.add_argument("--verified", action="store_true", help="Mark added record as verified (requires factor > 0).")
    args = parser.parse_args(argv)

    if not (args.sync or args.audit or args.add):
        parser.error("Specify at least one of --sync, --audit, or --add.")

    if args.audit and not (args.sync or args.add):
        if not args.db.exists():
            print(json.dumps({"error": f"Database not found: {args.db}"}))
            return 1
        with closing(_open_readonly(args.db)) as conn:
            print(json.dumps(audit_corporate_actions(conn), indent=2, ensure_ascii=False))
        return 0

    with closing(connect(args.db)) as conn:
        result: dict = {}
        if args.sync:
            result["sync"] = sync_corporate_actions(
                conn,
                manifest_path=args.manifest,
                include_disclosures=not args.no_disclosures,
            )
        if args.add:
            missing = [name for name, val in (("--symbol", args.symbol), ("--effective-session", args.effective_session), ("--source-url", args.source_url)) if not val]
            if missing:
                parser.error(f"--add requires: {', '.join(missing)}")
            status = upsert_corporate_action(
                conn,
                {
                    "symbol": args.symbol,
                    "effective_session": args.effective_session,
                    "action_type": args.action_type,
                    "price_factor": args.price_factor,
                    "source_url": args.source_url,
                    "ratio_text": args.ratio_text,
                    "notes": args.notes,
                    "verified": args.verified,
                    "status": "verified" if args.verified else "unresolved",
                },
            )
            conn.commit()
            result["add"] = status
        if args.audit:
            result["audit"] = audit_corporate_actions(conn)
        print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
