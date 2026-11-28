"""Real Spark/Parquet/DuckDB publication and fail-closed integrity checks."""

import importlib.util
import json
from decimal import Decimal

import pytest

from data.adapters.base import digest, json_bytes
from data.tests.b05.test_curated import costs, modules


def clean_snapshot(spark, root, amount=None):
    frame = costs(spark)
    if amount is not None:
        from pyspark.sql import functions as F

        frame = frame.withColumn(
            "cost_amount",
            F.when(
                F.col("source_record_id") == "a", F.lit(amount).cast("decimal(38,12)")
            ).otherwise(F.col("cost_amount")),
        )
    identity = {"test_fixture": "synthetic", "amount": amount}
    run_id = digest(json_bytes(identity))
    relative = f"clean/{run_id}/cloud_costs"
    frame.write.parquet(str(root / relative))
    artifacts = {
        p.relative_to(root).as_posix(): digest(p.read_bytes())
        for p in (root / relative).rglob("*")
        if p.is_file()
    }
    report = dict(
        status="PASS",
        run_id=run_id,
        identity=identity,
        clean_paths={"cloud_costs": relative},
        quarantine_paths={},
        artifacts=artifacts,
    )
    directory = root / "runs" / run_id
    directory.mkdir(parents=True)
    body = json_bytes(report)
    (directory / "quality_report.json").write_bytes(body)
    (directory / "COMPLETED").write_text(digest(body))
    return run_id


def test_publication_replay_revision_duckdb_and_corruption(spark, tmp_path):
    assert importlib.util.find_spec("data.etl.clean_to_curated") is not None, (
        "B05 publisher missing"
    )
    modules()
    from data.analytics.catalog import connect
    from data.analytics.kpis import Scope, budget_for, spend
    from data.etl.clean_to_curated import run
    from data.tests.b05.test_kpis import budget

    source, output = tmp_path / "clean", tmp_path / "curated"
    clean_id = clean_snapshot(spark, source)
    report = run(spark, source, clean_id, output)
    assert report["status"] == "PASS"
    assert set(report["reconciliation"].values()) == {"PASS"}
    assert run(spark, source, clean_id, output) == report
    scope = Scope("synthetic", "synthetic", "fixture", "USD", "unblended")
    with connect(output, report["run_id"]) as conn:
        assert spend(conn, scope, "2025-01-01", "2025-02-28")["cost_amount"] == Decimal("18")
        assert conn.execute("SELECT count(*) FROM finops_budgets").fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM daily_k8s_usage").fetchone()[0] == 0
    catalogue = json.loads((output / "runs" / report["run_id"] / "catalog.json").read_text())
    assert (
        catalogue["tables"]["daily_cost_by_service"]["columns"]["cost_amount"]["athena"]
        == "decimal(38,12)"
    )
    revised = clean_snapshot(spark, source, "7")
    replacement = run(spark, source, revised, output, budgets=[budget()])
    with connect(output, replacement["run_id"]) as conn:
        assert budget_for(conn, scope, "2025-01-15") == Decimal("50")
        assert spend(conn, scope, "2025-01-01", "2025-02-28")["cost_amount"] == Decimal("15")
        assert spend(conn, scope, "2025-02-01", "2025-02-28")["cost_amount"] == Decimal("7")
    # Previous historical snapshot still queries independently, never unioned.
    with connect(output, report["run_id"]) as conn:
        assert spend(conn, scope, "2025-01-01", "2025-02-28")["cost_amount"] == Decimal("18")
    parquet = next((output / report["curated_paths"]["daily_cost_by_service"]).rglob("*.parquet"))
    parquet.write_bytes(b"corrupt")
    with pytest.raises(ValueError, match="integrity|corrupt"):
        connect(output, report["run_id"])
    with pytest.raises(ValueError, match="integrity|corrupt"):
        run(spark, source, clean_id, output)


def test_unsealed_or_escaping_input_refused_before_publication(tmp_path):
    assert importlib.util.find_spec("data.analytics.snapshots") is not None, (
        "B05 snapshot verifier missing"
    )
    from data.analytics.snapshots import verify

    with pytest.raises(ValueError):
        verify(tmp_path, "../escape", "clean_paths")
    directory = tmp_path / "runs" / ("a" * 64)
    directory.mkdir(parents=True)
    (directory / "quality_report.json").write_text('{"status":"PASS"}')
    with pytest.raises(ValueError):
        verify(tmp_path, "a" * 64, "clean_paths")
