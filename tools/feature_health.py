"""Read-only diagnostics for published learning exports. Never train or promote models."""
import argparse
from pathlib import Path

import numpy as np
import pandas as pd

from praecursor.ml.features import FEATURES, FEATURE_VERSION


def windows(frame, sessions):
    """Split on complete observation dates, never by row count."""
    required = {"session", "symbol", "feature_version", "provenance", *FEATURES}
    missing = required.difference(frame)
    if missing:
        raise ValueError(f"Missing columns: {sorted(missing)}")
    if sessions < 1 or frame.empty:
        raise ValueError("Require published data and a positive window length")
    if frame[["symbol", "session", "feature_version", "provenance"]].isna().any().any():
        raise ValueError("Missing sample identity")
    if not (frame["provenance"].eq("published_prediction").all()
            and frame["feature_version"].astype(str).eq(FEATURE_VERSION).all()):
        raise ValueError("Unrecognized provenance or feature version")
    dates = pd.to_datetime(frame["session"], format="%Y-%m-%d", errors="raise")
    if frame.assign(session=dates).duplicated(["session", "symbol"]).any():
        raise ValueError("Duplicate symbol and session")
    unique = dates.drop_duplicates().sort_values()
    if len(unique) < 2 * sessions:
        raise ValueError(f"Need {2 * sessions} distinct sessions, found {len(unique)}. "
                         "Use --sessions with a smaller positive window for a shorter comparison.")
    features = frame[FEATURES].astype(float)
    if np.isinf(features.to_numpy()).any():
        raise ValueError("Infinite feature value")
    return (features[dates.isin(unique.iloc[-2 * sessions:-sessions])],
            features[dates.isin(unique.iloc[-sessions:])])


def drift_report(reference, current, output):
    import os
    os.environ.setdefault("EVIDENTLY_DO_NOT_TRACK", "1")
    import pandera.pandas as pa
    from evidently import Report
    from evidently.presets import DataDriftPreset

    # Recheck the publication gates before measuring shifts in the feature mix.
    schema = pa.DataFrameSchema(
        {"avg_turnover_20": pa.Column(float, pa.Check.ge(250_000))},
        checks=pa.Check(lambda df: df.isna().mean(axis=1) <= .2, ignore_na=False),
    )
    try:
        schema.validate(reference)
        schema.validate(current)
    except pa.errors.SchemaError as exc:
        raise ValueError("Published features fail turnover or completeness checks") from exc
    usable = [c for c in FEATURES if min(reference[c].nunique(), current[c].nunique()) > 1]
    if not usable:
        raise ValueError("No variable features in both windows")
    report = Report([DataDriftPreset(method="psi")])
    result = report.run(current_data=current[usable], reference_data=reference[usable])
    output.parent.mkdir(parents=True, exist_ok=True)
    result.save_html(str(output))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", nargs="?", type=Path, default=Path("data/published_samples.csv"))
    parser.add_argument("--sessions", type=int, default=20, help="sessions per comparison window")
    parser.add_argument("--drift", action="store_true", help="also save a local Evidently report")
    args = parser.parse_args()
    try:
        frame = pd.read_csv(args.csv, dtype={"feature_version": str, "symbol": str})
        reference, current = windows(frame, args.sessions)

        def describe(window):
            days = frame.loc[window.index, "session"]
            return f"{days.min()} to {days.max()} ({len(window)} rows)"

        print(f"Prior {describe(reference)}. Recent {describe(current)}.")
        print("Missing values (%)")
        print((100 * pd.DataFrame({"prior": reference.isna().mean(),
                                    "recent": current.isna().mean()})).round(1).to_string())
        if args.drift:
            path = Path("reports/feature_drift.html")
            drift_report(reference, current, path)
            print(f"Research only. Saved {path}")
    except (OSError, ValueError, ImportError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
