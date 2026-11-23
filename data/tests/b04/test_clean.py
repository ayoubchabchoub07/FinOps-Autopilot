"""B04 tests run on real Spark; root environment explicitly skips without Spark."""

import importlib.util
import json
from decimal import Decimal
from pathlib import Path

import pytest

from data.adapters import PublicDatasetAdapter
from data.adapters.base import digest, json_bytes


@pytest.fixture(scope="session")
def spark():
    # Start the expensive JVM only when a test actually uses it. Missing project
    # entrypoints still fail clearly before checking optional local dependencies.
    sessions = []

    class LazySpark:
        def __getattr__(self, name):
            if not sessions:
                pytest.importorskip("pyspark", reason="Use the dedicated B04 Spark runner")
                from pyspark.sql import SparkSession

                session = (
                    SparkSession.builder.master("local[2]")
                    .appName("finops-b04-tests")
                    .config("spark.ui.enabled", "false")
                    .config("spark.sql.shuffle.partitions", "2")
                    .config("spark.sql.session.timeZone", "UTC")
                    .config("spark.driver.bindAddress", "127.0.0.1")
                    .config("spark.driver.host", "127.0.0.1")
                    .getOrCreate()
                )
                session.sparkContext.setLogLevel("ERROR")
                sessions.append(session)
            return getattr(sessions[0], name)

    yield LazySpark()
    if sessions:
        sessions[0].stop()


def module():
    assert importlib.util.find_spec("data.etl.raw_to_clean") is not None, "B04 ETL missing"
    pytest.importorskip("pyspark", reason="Use the dedicated B04 Spark runner")
    from data.etl import raw_to_clean

    return raw_to_clean


def envelope(values, line=1, adapter="synthetic", dataset="cloud_costs"):
    return dict(
        values={k: json.dumps(v) if isinstance(v, (dict, list)) else v for k, v in values.items()},
        raw_record=json.dumps(values),
        raw_line=line,
        parse_error=None,
        adapter=adapter,
        dataset=dataset,
        data_source="public" if adapter == "public" else "synthetic",
        source_file="fixture.csv",
        ingestion_run_id="raw-run",
        ingested_at="2026-11-20T10:00:00Z",
        raw_object_id="fixture-object",
        source_scope="fixture-scope",
        revision=1,
        role="fixture",
        declared_basis="billed" if adapter == "public" else "unblended",
        declared_currency="USD",
    )


def cost(**changes):
    values = dict(
        source_record_id="row-1",
        usage_start_time="2025-01-01T01:00:00+01:00",
        usage_date="2025-01-01",
        account_id="demo",
        service_name=" AmazonEC2 ",
        region="",
        resource_id="",
        cost_amount="-1.234567890123",
        currency="USD",
        cost_basis="unblended",
        charge_type="credit",
        observation_status="observed",
        data_source="synthetic",
        dataset_label="DEMO",
        tags={"team": "ops"},
    )
    values.update(changes)
    return values


def test_normalization_credit_missing_zero_and_tags(spark):
    etl = module()
    rows = [
        envelope(cost()),
        envelope(
            cost(source_record_id="missing", cost_amount="", observation_status="missing", tags={}),
            2,
        ),
        envelope(
            cost(source_record_id="zero", cost_amount="0", observation_status="zero_observed"), 3
        ),
    ]
    accepted, rejected = etl.normalize(etl.envelope_frame(spark, rows), "cloud_costs")
    actual = {r.source_record_id: r for r in accepted.collect()}
    assert rejected.count() == 0
    assert actual["row-1"].cost_amount == Decimal("-1.234567890123")
    assert actual["row-1"].service_name == "AmazonEC2"
    assert str(actual["row-1"].usage_start_time) == "2025-01-01 00:00:00"
    assert actual["row-1"].team == "ops" and actual["row-1"].region is None
    assert actual["missing"].cost_amount is None and actual["missing"].team is None
    assert actual["zero"].cost_amount == 0


def test_invalid_rows_are_all_quarantined_with_reasons(spark):
    etl = module()
    cases = [
        ({"currency": "EUR"}, "CURRENCY"),
        ({"cost_basis": "amortized"}, "COST_BASIS"),
        ({"account_id": ""}, "ACCOUNT"),
        ({"usage_start_time": "2025-01-01"}, "TIMESTAMP"),
        ({"usage_date": "2025-02-01"}, "USAGE_DATE"),
        ({"cost_amount": "NaN"}, "AMOUNT"),
        ({"cost_amount": "1.0000000000001"}, "AMOUNT_PRECISION"),
        ({"cost_amount": "", "observation_status": "observed"}, "AMOUNT"),
        ({"service_name": ""}, "SERVICE"),
        ({"tags": "not json"}, "TAGS"),
        ({"cost_amount": "1", "observation_status": "zero_observed"}, "ZERO_STATUS"),
    ]
    rows = [
        envelope(cost(source_record_id=str(i), **changes), i + 1)
        for i, (changes, _) in enumerate(cases)
    ]
    accepted, rejected = etl.normalize(etl.envelope_frame(spark, rows), "cloud_costs")
    assert accepted.count() == 0
    results = {r.raw_line: r for r in rejected.collect()}
    assert len(results) == len(cases)
    for i, (_, reason) in enumerate(cases):
        assert reason in results[i + 1].reasons
        assert results[i + 1].raw_record and results[i + 1].ingestion_run_id == "raw-run"


def test_identical_duplicates_and_conflicts_are_accounted(spark):
    etl = module()
    rows = [
        envelope(cost(), 1),
        envelope(cost(), 2),
        envelope(cost(source_record_id="conflict", cost_amount="1"), 3),
        envelope(cost(source_record_id="conflict", cost_amount="2"), 4),
    ]
    clean, rejected = etl.normalize(etl.envelope_frame(spark, rows), "cloud_costs")
    assert clean.count() == 1
    reasons = [r.reasons for r in rejected.collect()]
    assert reasons.count(["DUPLICATE_IDENTICAL"]) == 1
    assert reasons.count(["DUPLICATE_CONFLICT"]) == 2


def test_projected_k8s_and_inventory_remain_separate_and_typed(spark):
    etl = module()
    fixtures = Path(__file__).parents[1] / "fixtures/b03"
    for adapter, dataset, name in [
        ("opencost", "k8s_usage", "allocation.json"),
        ("aws_boto3", "resource_inventory", "inventory.json"),
    ]:
        values = json.loads((fixtures / adapter / name).read_text())[0]
        env = envelope(values, adapter=adapter, dataset=dataset)
        env["values"] = {
            k: json.dumps(v) if not isinstance(v, str) and v is not None else v
            for k, v in values.items()
        }
        env["declared_basis"] = "allocated_estimate" if adapter == "opencost" else None
        env["declared_currency"] = "USD" if adapter == "opencost" else None
        clean, rejected = etl.normalize(etl.envelope_frame(spark, [env]), dataset)
        assert rejected.count() == 0
        row = clean.first()
        if adapter == "opencost":
            assert row.allocated_cost_amount == Decimal("3.125")
            assert row.memory_request_bytes == 1073741824 and row.cpu_usage_cores is None
            assert "cost_amount" not in clean.columns
        else:
            assert row.tags == {"team": "demo"} and row.metrics_coverage == {}


def seal(raw, text, revision, adapter="public"):
    """Artificial envelope for ETL rejection tests, not a claim B03 accepted bad rows."""
    from data.adapters.profiles import PROFILES

    dataset, schema, source, basis, _ = PROFILES[adapter]
    body = text.encode()
    identity = dict(
        adapter=adapter,
        schema_version=schema,
        role="fixture",
        source_sha256=digest(body),
        cost_basis=basis,
        currency="USD",
        labels_sha256=None,
    )
    object_id = digest(json_bytes(identity))
    folder = raw / dataset / source / adapter / object_id
    folder.mkdir(parents=True)
    manifest = b'{"fixture":true,"provenance":"B04 artificial ETL test"}'
    receipt = dict(
        identity,
        object_id=object_id,
        contract_version="1.0",
        dataset=dataset,
        data_source=source,
        dataset_label="DEMO",
        fixture=True,
        source_file="fixture.csv",
        ingestion_run_id=f"raw-{revision}",
        ingested_at="2026-11-20T00:00:00Z",
        rows=len(text.splitlines()) - 1,
        source_manifest_sha256=digest(manifest),
    )
    (folder / "payload").write_bytes(body)
    (folder / "source_manifest.json").write_bytes(manifest)
    (folder / "ingestion_manifest.json").write_bytes(json_bytes(receipt))
    (folder / "COMPLETED").write_text(digest(json_bytes(receipt)))
    return dict(
        path=(folder / "ingestion_manifest.json").relative_to(raw).as_posix(),
        scope="billing-partition",
        revision=revision,
    )


PUBLIC_HEADER = (
    "x_SourceRecordId,ChargePeriodStart,BillingAccountId,ServiceName,BilledCost,BillingCurrency\n"
)
CUR_HEADER = (
    "identity_line_item_id,line_item_usage_start_date,line_item_usage_account_id,"
    "line_item_product_code,line_item_unblended_cost,line_item_currency_code\n"
)


def test_cur_revision_replaces_whole_partition_and_is_idempotent(spark, tmp_path):
    etl = module()
    raw = tmp_path / "raw"
    old = seal(
        raw, CUR_HEADER + "old-id,2025-01-01T00:00:00Z,demo,AmazonEC2,10,USD\n", 1, "aws_cur"
    )
    new = seal(raw, CUR_HEADER + "new-id,2025-01-01T00:00:00Z,demo,AmazonEC2,7,USD\n", 2, "aws_cur")
    plan = dict(version="1.0", objects=[old, new])
    result = etl.run(spark, raw, plan, tmp_path / "output")
    assert result["raw_rows"] == 2 and result["superseded_rows"] == 1
    assert result["accepted_rows"] == 1 and result["rejected_rows"] == 0
    clean = spark.read.parquet(str(tmp_path / "output" / result["clean_paths"]["cloud_costs"]))
    assert clean.first().cost_amount == Decimal("7")
    assert clean.first().source_record_id == "new-id"
    assert {"year", "month"} <= set(clean.columns)
    before = {str(p): p.read_bytes() for p in (tmp_path / "output").rglob("*") if p.is_file()}
    assert etl.run(spark, raw, plan, tmp_path / "output") == result
    assert {
        str(p): p.read_bytes() for p in (tmp_path / "output").rglob("*") if p.is_file()
    } == before


def test_threshold_preserves_quarantine_and_never_publishes_clean(spark, tmp_path):
    etl = module()
    raw = tmp_path / "raw"
    obj = seal(raw, PUBLIC_HEADER + "row,2025-01-01T00:00:00Z,demo,Compute,2,EUR\n", 1)
    with pytest.raises(etl.QualityGateError):
        etl.run(spark, raw, dict(version="1.0", objects=[obj]), tmp_path / "output")
    report = json.loads(next((tmp_path / "output").rglob("quality_report.json")).read_text())
    assert report["status"] == "REJECTED" and report["rejected_rows"] == 1
    assert (
        report["raw_rows"]
        == report["accepted_rows"] + report["rejected_rows"] + report["superseded_rows"]
    )
    assert not list((tmp_path / "output").rglob("*.parquet"))
    assert list((tmp_path / "output").glob("quarantine/*/cloud_costs/*.json"))


def test_tolerated_rejections_write_only_valid_rows(spark, tmp_path):
    etl = module()
    raw = tmp_path / "raw"
    obj = seal(
        raw,
        PUBLIC_HEADER
        + "ok,2025-01-01T00:00:00Z,demo,Compute,-2.125,USD\n"
        + "bad,2025-01-01T00:00:00Z,demo,Compute,NaN,USD\n",
        1,
    )
    result = etl.run(
        spark, raw, dict(version="1.0", objects=[obj]), tmp_path / "out", max_invalid_ratio=0.5
    )
    assert (result["raw_rows"], result["accepted_rows"], result["rejected_rows"]) == (2, 1, 1)
    assert result["invalid_ratio"] == 0.5


def test_real_b03_object_is_read_without_changing_any_bytes(spark, tmp_path):
    etl = module()
    fixture = Path(__file__).parents[1] / "fixtures/b03/public/manifest.json"
    raw = tmp_path / "raw"
    receipt = PublicDatasetAdapter(fixture).write_raw(raw)[0]
    entry = dict(
        path=Path(receipt["raw_path"])
        .with_name("ingestion_manifest.json")
        .relative_to(raw)
        .as_posix(),
        scope="public-demo",
        revision=1,
    )
    before = {str(p): p.read_bytes() for p in raw.rglob("*") if p.is_file()}
    report = etl.run(spark, raw, dict(version="1.0", objects=[entry]), tmp_path / "out")
    assert report["accepted_rows"] == 2
    assert {str(p): p.read_bytes() for p in raw.rglob("*") if p.is_file()} == before
    payload = Path(receipt["raw_path"])
    payload.write_bytes(b"corrupted test-owned fixture")
    with pytest.raises(ValueError, match="hash|integrity"):
        etl.run(spark, raw, dict(version="1.0", objects=[entry]), tmp_path / "other")


def test_ambiguous_revision_is_refused(spark, tmp_path):
    etl = module()
    raw = tmp_path / "raw"
    one = seal(raw, PUBLIC_HEADER + "a,2025-01-01T00:00:00Z,demo,Compute,1,USD\n", 1)
    two = seal(raw, PUBLIC_HEADER + "b,2025-01-01T00:00:00Z,demo,Compute,2,USD\n", 1)
    with pytest.raises(ValueError, match="ambiguous"):
        etl.run(spark, raw, dict(version="1.0", objects=[one, two]), tmp_path / "out")


def test_nested_or_numeric_team_tags_are_not_inferred_as_teams(spark):
    etl = module()
    rows = [
        envelope(cost(tags={"team": {"name": "ops"}}), 1),
        envelope(cost(source_record_id="second", tags={"team": 123}), 2),
    ]
    clean, quarantine = etl.normalize(etl.envelope_frame(spark, rows), "cloud_costs")
    assert clean.count() == 0
    assert all("TAGS" in r.reasons for r in quarantine.collect())


def test_empty_clean_snapshot_is_readable_and_corruption_is_refused(spark, tmp_path):
    etl = module()
    raw = tmp_path / "raw"
    entry = seal(raw, PUBLIC_HEADER + "row,2025-01-01T00:00:00Z,demo,Compute,1,EUR\n", 1)
    plan = dict(version="1.0", objects=[entry])
    output = tmp_path / "out"
    report = etl.run(spark, raw, plan, output, max_invalid_ratio=1.0)
    target = output / report["clean_paths"]["cloud_costs"]
    assert spark.read.parquet(str(target)).count() == 0
    parquet = next(target.rglob("*.parquet"))
    parquet.write_bytes(b"corrupted test output")
    with pytest.raises(ValueError, match="corrupt"):
        etl.run(spark, raw, plan, output, max_invalid_ratio=1.0)


def test_shared_transform_refuses_timestamp_without_timezone_mode(spark):
    etl = module()
    old = spark.conf.get("spark.sql.timestampType")
    try:
        spark.conf.set("spark.sql.timestampType", "TIMESTAMP_NTZ")
        with pytest.raises(ValueError, match="TIMESTAMP_LTZ"):
            etl.normalize(etl.envelope_frame(spark, [envelope(cost())]), "cloud_costs")
    finally:
        spark.conf.set("spark.sql.timestampType", old)
