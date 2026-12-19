import json
import sys

import pandas as pd
import pytest

from praecursor.ml.features import FEATURES, FEATURE_VERSION
from tools.audit_symbols import compare, main as audit_symbols
from tools.feature_health import drift_report, windows


def samples():
    rows = []
    for day in range(4):
        for i in range(30):
            rows.append(dict.fromkeys(FEATURES, 1.0) | {
                "symbol": f"T{i}", "session": f"2026-11-{15 + day}", "rsi14": i + day,
                "avg_turnover_20": 300_000, "provenance": "published_prediction",
                "feature_version": FEATURE_VERSION, "next_day_target_hit": True,
            })
    return pd.DataFrame(rows)


def test_windows_keep_whole_sessions_and_exclude_labels():
    frame = samples().iloc[::-1]
    frame.loc[0, "rsi14"] = None
    prior, recent = windows(frame, 2)
    assert set(prior.index) == set(range(60))
    assert set(recent.index) == set(range(60, 120))
    assert prior.columns.tolist() == recent.columns.tolist() == FEATURES
    assert pd.isna(prior.loc[0, "rsi14"])
    with pytest.raises(ValueError, match="Need"):
        windows(frame, 3)
    with pytest.raises(ValueError, match="Duplicate"):
        windows(pd.concat([frame, frame]), 2)
    for column, value in [("provenance", "backtest"), ("feature_version", "old"),
                          ("rsi14", float("inf")), ("session", None)]:
        with pytest.raises(ValueError):
            windows(frame.assign(**{column: value}), 2)


def test_drift_export_and_contract(tmp_path, monkeypatch):
    monkeypatch.setenv("EVIDENTLY_DO_NOT_TRACK", "1")
    pytest.importorskip("evidently")
    prior, recent = windows(samples(), 2)
    path = tmp_path / "health.html"
    drift_report(prior, recent, path)
    assert path.stat().st_size > 100
    with pytest.raises(ValueError, match="turnover"):
        drift_report(prior, recent.assign(avg_turnover_20=0.0), tmp_path / "bad.html")
    assert not (tmp_path / "bad.html").exists()


def test_symbol_comparison_only_reports_differences():
    config = [{"egx_symbol": "ABC", "enabled": "False"},
              {"egx_symbol": "XYZ", "enabled": "True"}]
    catalog = [{"symbol": "abc.CA", "name": "One"}, {"symbol": "DEF", "name": "Two"}]
    assert compare(config, catalog) == {
        "shared": 1, "disabled_in_config": ["ABC"], "enabled_only_here": ["XYZ"],
        "catalog_only": {"DEF": "Two"},
    }
    assert config[0]["enabled"] == "False"
    with pytest.raises(ValueError):
        compare(config, [])


def test_name_suggestions_are_advisory(tmp_path, monkeypatch, capsys):
    pytest.importorskip("rapidfuzz")
    path = tmp_path / "symbols.json"
    path.write_text(json.dumps({"count": 1, "symbols": [
        {"symbol": "EXAMPLE", "name": "Commercial International Bank-Egypt (CIB)"}
    ]}), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["audit_symbols.py", str(path), "--suggest"])
    audit_symbols()
    report = json.loads(capsys.readouterr().out)
    assert report["possible_matches_for_review"]["EXAMPLE"][2] == "COMI"
