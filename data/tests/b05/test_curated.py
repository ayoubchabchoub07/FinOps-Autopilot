"""Hand-calculated synthetic fixtures catch lost nulls and double counting."""

import importlib.util
from decimal import Decimal

import pytest

from data.tests.b04.test_clean import cost, envelope


def modules():
    assert importlib.util.find_spec("data.etl.curated") is not None, "B05 transform missing"
    pytest.importorskip("pyspark")
    from data.etl import curated
    from data.etl.transform import envelope_frame, normalize

    return curated, envelope_frame, normalize


def costs(spark):
    _, frame, normalize = modules()
    changes = [
        dict(source_record_id="a", cost_amount="10", tags={"team": "ops"}),
        dict(source_record_id="b", cost_amount="-2", tags={}),
        dict(source_record_id="c", cost_amount="3", service_name="s3", account_id="other"),
        dict(
            source_record_id="d",
            cost_amount="0",
            observation_status="zero_observed",
            usage_start_time="2025-01-02T00:00:00Z",
            usage_date="2025-01-02",
        ),
        dict(
            source_record_id="e",
            cost_amount="",
            observation_status="missing",
            usage_start_time="2025-01-04T00:00:00Z",
            usage_date="2025-01-04",
        ),
        dict(
            source_record_id="f",
            cost_amount="7",
            usage_start_time="2025-02-01T00:00:00Z",
            usage_date="2025-02-01",
        ),
    ]
    return normalize(
        frame(spark, [envelope(cost(**c), i + 1) for i, c in enumerate(changes)]), "cloud_costs"
    )[0]


def test_all_cost_aggregates_reconcile_credits_nulls_and_absent_days(spark):
    curated, _, _ = modules()
    tables = curated.aggregate_costs(costs(spark))
    for name, df in tables.items():
        rows = df.collect()
        assert sum((r.cost_amount or Decimal(0) for r in rows), Decimal(0)) == Decimal("18")
        assert sum(r.missing_count for r in rows) == 1
        assert sum(r.observed_count for r in rows) == 5
        assert "2025-01-03" not in {str(r.usage_date) for r in rows}
        missing = [r for r in rows if str(r.usage_date) == "2025-01-04"]
        assert len(missing) == 1 and missing[0].cost_amount is None
        assert missing[0].observation_status == "missing"
        zero = [r for r in rows if str(r.usage_date) == "2025-01-02"][0]
        assert zero.cost_amount == 0 and zero.observation_status == "zero_observed"
    team = tables["daily_cost_by_team"].filter("team IS NULL").collect()
    assert len(team) == 1 and team[0].cost_amount == -2
    service = tables["daily_cost_by_service"].filter("usage_date = '2025-01-01'").collect()
    assert {(r.account_id, r.service_name): r.cost_amount for r in service} == {
        ("demo", "AmazonEC2"): Decimal("8"),
        ("other", "AmazonS3"): Decimal("3"),
    }
    accounts = tables["daily_cost_by_account"].filter("usage_date = '2025-01-01'").collect()
    assert {r.account_id: r.cost_amount for r in accounts} == {
        "demo": Decimal("8"),
        "other": Decimal("3"),
    }
    teams = tables["daily_cost_by_team"].filter("usage_date = '2025-01-01'").collect()
    assert {(r.account_id, r.team): r.cost_amount for r in teams} == {
        ("demo", "ops"): Decimal("10"),
        ("demo", None): Decimal("-2"),
        ("other", "ops"): Decimal("3"),
    }


def test_source_role_and_basis_are_never_collapsed(spark):
    curated, _, _ = modules()
    from pyspark.sql import functions as F

    base = costs(spark)
    mixed = base.unionByName(base.withColumn("role", F.lit("holdout"))).unionByName(
        base.withColumn("data_source", F.lit("public")).withColumn("cost_basis", F.lit("billed"))
    )
    rows = (
        curated.aggregate_costs(mixed)["daily_cost_by_account"]
        .groupBy("data_source", "role", "cost_basis")
        .sum("cost_amount")
        .collect()
    )
    assert len(rows) == 3
    assert all(r[3] == Decimal("18") for r in rows)


def test_k8s_missing_metrics_do_not_become_zero_or_billing(spark):
    curated, frame, normalize = modules()
    values = dict(
        observation_time="2025-01-01T00:00:00Z",
        cluster_id="demo",
        namespace="ops",
        workload="app",
        container="main",
        cpu_request_cores="2",
        cpu_usage_cores="1",
        memory_request_bytes="100",
        memory_usage_bytes="50",
        allocated_cost_amount="999",
        currency="USD",
        cost_basis="allocated_estimate",
        quality_flags=[],
    )
    env = envelope(values, dataset="k8s_usage", adapter="opencost")
    env["declared_basis"] = "allocated_estimate"
    clean = normalize(frame(spark, [env]), "k8s_usage")[0]
    row = curated.aggregate_k8s(clean).first()
    assert row.cpu_request_utilization == Decimal("0.5")
    assert row.allocated_cost_amount == 999 and row.sample_count == 1
    from pyspark.sql import functions as F

    assert (
        curated.aggregate_k8s(clean.withColumn("cpu_request_cores", F.lit(0)))
        .first()
        .cpu_request_utilization
        is None
    )
    assert (
        curated.aggregate_k8s(
            clean.withColumn("cpu_usage_cores", F.lit(None).cast("decimal(38,12)"))
        )
        .first()
        .cpu_request_utilization
        is None
    )
    second = (
        clean.withColumn("observation_time", F.to_timestamp(F.lit("2025-01-01T12:00:00Z")))
        .withColumn("cpu_request_cores", F.lit(4).cast("decimal(38,12)"))
        .withColumn("cpu_usage_cores", F.lit(3).cast("decimal(38,12)"))
    )
    multi = curated.aggregate_k8s(clean.unionByName(second)).first()
    assert multi.cpu_request_cores_mean == Decimal("3")
    assert multi.cpu_usage_cores_mean == Decimal("2")
    assert multi.cpu_request_utilization == pytest.approx(2 / 3)
    assert multi.allocated_cost_amount == Decimal("1998")


def test_inventory_keeps_daily_latest_and_history(spark):
    curated, frame, normalize = modules()
    values = dict(
        snapshot_at="2025-01-01T00:00:00Z",
        account_id="demo",
        region="eu-west-1",
        resource_type="ec2",
        resource_id="demo-resource",
        state="running",
        tags={},
        attachment_state=None,
        cloudformation_stack_id=None,
        metrics_coverage={},
    )
    rows = [envelope(values, dataset="resource_inventory", adapter="aws_boto3")]
    rows += [
        envelope(
            dict(values, snapshot_at=t, state="stopped"),
            i + 2,
            dataset="resource_inventory",
            adapter="aws_boto3",
        )
        for i, t in enumerate(["2025-01-01T12:00:00Z", "2025-02-01T00:00:00Z"])
    ]
    result = curated.inventory_snapshots(
        normalize(frame(spark, rows), "resource_inventory")[0]
    ).collect()
    assert len(result) == 2
    assert {str(r.snapshot_date) for r in result} == {"2025-01-01", "2025-02-01"}
    assert all(r.state == "stopped" for r in result)
