"""Compare our configuration with a Borsa /v1/stocks export. No provider requests or writes."""
import argparse
import csv
import json
from pathlib import Path


def compare(config, catalog):
    local = {row["egx_symbol"].strip().upper(): row for row in config}
    listed = {row["symbol"].strip().upper().removesuffix(".CA"): row["name"] for row in catalog}
    if not local or not listed or "" in listed or "" in local:
        raise ValueError("Missing symbols in catalog or configuration")
    return {
        "shared": len(local.keys() & listed.keys()),
        "catalog_only": {s: listed[s] for s in sorted(listed.keys() - local.keys())},
        "disabled_in_config": sorted(s for s in listed.keys() & local.keys()
                                     if local[s]["enabled"].lower() == "false"),
        "enabled_only_here": sorted(s for s in local.keys() - listed.keys()
                                    if local[s]["enabled"].lower() == "true"),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("catalog", type=Path)
    parser.add_argument("--suggest", action="store_true", help="include possible company name matches")
    args = parser.parse_args()
    with Path(__file__).resolve().parents[1].joinpath("config/symbols.csv").open(
            encoding="utf-8-sig", newline="") as stream:
        config = list(csv.DictReader(stream))
    payload = json.loads(args.catalog.read_text(encoding="utf-8-sig"))
    catalog = payload if isinstance(payload, list) else payload["symbols"]
    if isinstance(payload, dict) and payload.get("count", len(catalog)) != len(catalog):
        parser.error("Catalog count does not match supplied symbols")
    report = compare(config, catalog)
    if args.suggest:
        from rapidfuzz import process, utils

        companies = {row["egx_symbol"]: row["company"] for row in config}
        report["possible_matches_for_review"] = {
            symbol: process.extractOne(name, companies, processor=utils.default_process, score_cutoff=85)
            for symbol, name in report["catalog_only"].items()
        }
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
