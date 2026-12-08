"""A historical catalogue must execute its own verified view definitions."""

import os
from pathlib import Path

import duckdb
import pytest

from data.adapters.base import digest, json_bytes
from data.analytics.catalog import TABLES, connect
from data.analytics.snapshots import filesystem_root, inventory


@pytest.mark.skipif(os.name != "nt", reason="Windows MAX_PATH regression")
def test_windows_long_artifact_paths_are_verified(tmp_path):
    # The real checkout + run hash + Spark filename exceeds Windows MAX_PATH.
    relative = "a" * 80 + "/" + "b" * 80 + "/" + "c" * 80 + ".parquet"
    extended = Path("\\\\?\\" + str(tmp_path.resolve()))
    target = extended / relative
    target.parent.mkdir(parents=True)
    target.write_bytes(b"synthetic long path fixture")
    assert inventory(tmp_path, [relative.split("/")[0]]) == {
        relative: digest(b"synthetic long path fixture")
    }


@pytest.mark.parametrize("long_paths", [False, True])
def test_catalog_uses_archived_views_for_historical_snapshot(tmp_path, long_paths):
    if long_paths:
        tmp_path = filesystem_root(tmp_path / ("a" * 80) / ("b" * 80))
    identity = {"fixture": "B05 historical views, synthetic"}
    run_id = digest(json_bytes(identity))
    directory = tmp_path / "runs" / run_id
    directory.mkdir(parents=True)
    paths = {}
    with duckdb.connect() as conn:
        for name in TABLES:
            relative = f"curated/{run_id}/{name}"
            target = tmp_path / relative
            target.mkdir(parents=True)
            conn.execute(
                "COPY (SELECT 1 AS value) TO ? (FORMAT PARQUET)", [str(target / "part.parquet")]
            )
            paths[name] = relative
    (directory / "views.sql").write_text("CREATE VIEW historical_metric AS SELECT 17 AS value;")
    (directory / "catalog.json").write_bytes(json_bytes({"fixture": True}))
    report = dict(
        status="PASS",
        run_id=run_id,
        identity=identity,
        curated_paths=paths,
        artifacts=inventory(
            tmp_path, [*paths.values(), f"runs/{run_id}/views.sql", f"runs/{run_id}/catalog.json"]
        ),
    )
    body = json_bytes(report)
    (directory / "quality_report.json").write_bytes(body)
    (directory / "COMPLETED").write_text(digest(body))
    with connect(tmp_path, run_id) as conn:
        assert conn.execute("SELECT value FROM historical_metric").fetchone() == (17,)
