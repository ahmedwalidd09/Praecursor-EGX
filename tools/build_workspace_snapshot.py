"""Build and self-verify the pre-projected cloud workspace snapshot (.json.gz)."""
import argparse
from datetime import datetime, timezone
import gzip
from hashlib import file_digest
import json
from pathlib import Path

from praecursor.reporting.workspace_snapshot import (
    MAX_BYTES,
    SNAPSHOT_ASSET_BYTES,
    atomic_write,
    copy_bounded,
    decode,
    projection,
    validate,
)
from time import monotonic
import io


def sha256_digest(path: Path) -> str:
    """Return GitHub-compatible sha256:<hex> digest for a file."""
    with Path(path).open("rb") as handle:
        return "sha256:" + file_digest(handle, "sha256").hexdigest()


def build_workspace_snapshot(
    database,
    validation_dir,
    output,
    *,
    db_archive=None,
    models_archive=None,
    as_of=None,
):
    """Project, validate, compress, atomically write, and verify workspace-snapshot.json.gz."""
    now = as_of or datetime.now(timezone.utc)
    database_path = Path(database)
    validation_path = Path(validation_dir)
    output_path = Path(output)

    source_digests = {}
    if db_archive is not None and Path(db_archive).is_file():
        source_digests["db"] = sha256_digest(Path(db_archive))
    if models_archive is not None and Path(models_archive).is_file():
        source_digests["models"] = sha256_digest(Path(models_archive))

    has_validation = any(
        (validation_path / f"{horizon}_validation.json").is_file()
        for horizon in ("next_day", "swing")
    )
    partial_failures = (
        ["Model validation metadata unavailable"]
        if not has_validation and "models" not in source_digests
        else []
    )

    asset_identity = (
        f"preprojected:{source_digests.get('db', 'local')}"
        f"|{source_digests.get('models', 'models:unavailable')}"
    )
    state = projection(
        database_path,
        validation_path,
        now,
        asset_identity,
        partial_failures=partial_failures,
    )
    if source_digests:
        state["source_digests"] = source_digests
    state = validate(state, now)

    payload = json.dumps(
        state,
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
    ).encode("utf-8")
    if len(payload) > MAX_BYTES:
        raise ValueError(f"Projected workspace snapshot exceeds {MAX_BYTES} byte limit ({len(payload)} bytes)")
    decode(payload, now)

    compressed = gzip.compress(payload, compresslevel=9, mtime=0)
    if not 0 < len(compressed) <= SNAPSHOT_ASSET_BYTES:
        raise ValueError(
            f"Compressed workspace snapshot outside bounds (1..{SNAPSHOT_ASSET_BYTES} bytes, got {len(compressed)})"
        )

    atomic_write(output_path, compressed)

    digest = sha256_digest(output_path)
    buf = io.BytesIO()
    with gzip.open(output_path, "rb") as packed:
        copy_bounded(packed, buf, MAX_BYTES, monotonic() + 30)
    decode(buf.getvalue(), now)

    return {
        "output": str(output_path),
        "compressed_bytes": len(compressed),
        "uncompressed_bytes": len(payload),
        "digest": digest,
        "run_id": state.get("run_id"),
        "feature_session": state.get("feature_session"),
    }


def main():
    parser = argparse.ArgumentParser(description="Build pre-projected workspace-snapshot.json.gz")
    parser.add_argument("--database", default="database/backup.db")
    parser.add_argument("--validation-dir", default="reports")
    parser.add_argument("--output", default="database/workspace-snapshot.json.gz")
    parser.add_argument("--db-archive", default=None)
    parser.add_argument("--models-archive", default=None)
    args = parser.parse_args()
    summary = build_workspace_snapshot(
        args.database,
        args.validation_dir,
        args.output,
        db_archive=args.db_archive,
        models_archive=args.models_archive,
    )
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
