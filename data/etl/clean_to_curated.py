"""Publish complete local CURATED snapshots with reconciliation and catalogue."""

import argparse
import json
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from pyspark.sql import SparkSession
from pyspark.sql import functions as F
from pyspark.sql import types as T

from data.adapters.base import digest, json_bytes, load_object
from data.analytics.catalog import VIEWS
from data.analytics.kpis import validate_budgets
from data.analytics.snapshots import inventory, local_path, verify
from data.etl.curated import aggregate_costs, aggregate_k8s, inventory_snapshots, reconcile
from data.etl.transform import envelope_frame, normalize

VERSION = "curated/1.0"


def budget_frame(spark, rows):
    validate_budgets(rows)
    columns = [
        "period_month",
        "scope_type",
        "scope_id",
        "budget_amount",
        "currency",
        "owner",
        "source",
        "effective_at",
        "data_source",
        "adapter",
        "role",
        "cost_basis",
    ]
    schema = T.StructType(
        [
            T.StructField(
                name,
                T.DecimalType(38, 12)
                if name == "budget_amount"
                else T.TimestampType()
                if name == "effective_at"
                else T.StringType(),
            )
            for name in columns
        ]
    )
    values = [
        dict(
            row,
            budget_amount=Decimal(row["budget_amount"]),
            effective_at=datetime.fromisoformat(row["effective_at"]),
        )
        for row in rows
    ]
    return spark.createDataFrame(values, schema)


def run(spark, clean_root, clean_run_id: str, output, budgets=None) -> dict:
    clean_root, output = Path(clean_root).resolve(), Path(output).resolve()
    if (
        clean_root == output
        or clean_root.is_relative_to(output)
        or output.is_relative_to(clean_root)
    ):
        raise ValueError("CLEAN and CURATED output directories must be disjoint")
    source = verify(clean_root, clean_run_id, "clean_paths")
    budgets = validate_budgets([] if budgets is None else budgets)
    spark.conf.set("spark.sql.session.timeZone", "UTC")
    spark.conf.set("spark.sql.timestampType", "TIMESTAMP_LTZ")
    spark.conf.set("spark.sql.parquet.outputTimestampType", "TIMESTAMP_MICROS")
    spark.conf.set(
        "spark.sql.ansi.enabled", "true"
    )  # Decimal overflow must fail, never become null.
    package = Path(__file__).parents[1]
    code = sorted(
        [
            Path(__file__),
            Path(__file__).with_name("curated.py"),
            *package.joinpath("analytics").glob("*.py"),
            *package.joinpath("analytics/sql").glob("*.sql"),
        ]
    )
    identity = dict(
        version=VERSION,
        spark=spark.version,
        clean_run_id=clean_run_id,
        source_report_sha256=digest(json_bytes(source)),
        budgets=budgets,
        code_sha256=digest(b"".join(p.read_bytes() for p in code)),
    )
    run_id = digest(json_bytes(identity))
    directory = local_path(output, f"runs/{run_id}")
    if directory.exists():
        return verify(output, run_id, "curated_paths")
    directory.mkdir(parents=True)

    frames = {}
    for dataset in ("cloud_costs", "k8s_usage", "resource_inventory"):
        if dataset in source["clean_paths"]:
            frames[dataset] = spark.read.parquet(
                str(local_path(clean_root, source["clean_paths"][dataset]))
            )
        else:
            # Obtain the B04 schema without pretending that an absent dataset was observed.
            schema = normalize(envelope_frame(spark, []), dataset)[0].schema
            frames[dataset] = spark.createDataFrame([], schema)
    tables = aggregate_costs(frames["cloud_costs"])
    tables["daily_k8s_usage"] = aggregate_k8s(frames["k8s_usage"])
    tables["resource_inventory_snapshot"] = inventory_snapshots(frames["resource_inventory"])
    tables["finops_budgets"] = budget_frame(spark, budgets)
    report = dict(
        status="PENDING",
        run_id=run_id,
        identity=identity,
        generated_at=datetime.now(UTC).isoformat(),
        curated_paths={},
        datasets={},
        input_datasets=sorted(source["clean_paths"]),
        reconciliation={},
    )
    catalogue = dict(version="1.0", snapshot=run_id, clean_snapshot=clean_run_id, tables={})
    written = {}
    for name, frame in tables.items():
        temporal = "snapshot_date" if name == "resource_inventory_snapshot" else "usage_date"
        if name == "finops_budgets":
            frame = frame.withColumn(
                "_partition_date", F.to_date(F.concat("period_month", F.lit("-01")))
            )
            temporal = "_partition_date"
        partitioned = frame.withColumn("year", F.year(temporal)).withColumn(
            "month", F.month(temporal)
        )
        if name == "finops_budgets":
            partitioned = partitioned.drop("_partition_date")
        relative = f"curated/{run_id}/{name}"
        target = local_path(output, relative)
        count = partitioned.count()
        if count:
            partitioned.write.mode("errorifexists").partitionBy("year", "month").parquet(
                str(target)
            )
        else:
            partitioned.coalesce(1).write.mode("errorifexists").parquet(str(target))
        written[name] = spark.read.parquet(str(target))
        report["curated_paths"][name] = relative
        report["datasets"][name] = dict(rows=count)
        catalogue["tables"][name] = dict(
            path=relative,
            format="parquet",
            partition_keys=["year", "month"],
            columns={
                field.name: {
                    "spark": field.dataType.simpleString(),
                    "athena": field.dataType.simpleString(),
                    "nullable": field.nullable,
                }
                for field in partitioned.schema
            },
        )
    report["reconciliation"] = reconcile(frames["cloud_costs"], written)
    # Capture actual DuckDB types, without requiring cloud access or changing a catalogue.
    import duckdb

    with duckdb.connect() as conn:
        for name, table in catalogue["tables"].items():
            files = [str(p) for p in local_path(output, table["path"]).rglob("*.parquet")]
            rows = conn.execute(
                "DESCRIBE SELECT * FROM read_parquet(?, hive_partitioning=true)", [files]
            ).fetchall()
            for column, kind, *_ in rows:
                table["columns"][column]["duckdb"] = kind
    (directory / "catalog.json").write_bytes(json_bytes(catalogue))
    (directory / "views.sql").write_bytes(VIEWS.read_bytes())
    report["artifacts"] = inventory(
        output,
        [
            *report["curated_paths"].values(),
            f"runs/{run_id}/catalog.json",
            f"runs/{run_id}/views.sql",
        ],
    )
    report["status"] = "PASS"
    body = json_bytes(report)
    (directory / "quality_report.json").write_bytes(body)
    (directory / "COMPLETED").write_text(digest(body), encoding="ascii")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--clean-root", required=True, type=Path)
    parser.add_argument("--clean-run-id", required=True)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--budgets", type=Path)
    args = parser.parse_args()
    spark = None
    try:
        budgets = []
        if args.budgets:
            config = load_object(args.budgets.read_bytes())
            if config.get("version") != "1.0" or set(config) != {"version", "budgets"}:
                raise ValueError("expected budget config version 1.0")
            budgets = config["budgets"]
        spark = (
            SparkSession.builder.master("local[2]")
            .appName("FinOps B05 local")
            .config("spark.ui.enabled", "false")
            .config("spark.sql.shuffle.partitions", "2")
            .config("spark.driver.host", "127.0.0.1")
            .config("spark.driver.bindAddress", "127.0.0.1")
            .getOrCreate()
        )
        spark.sparkContext.setLogLevel("ERROR")
        report = run(spark, args.clean_root, args.clean_run_id, args.output, budgets)
        print(
            json.dumps(
                {key: report[key] for key in ("status", "run_id", "datasets", "reconciliation")}
            )
        )
    except (OSError, ValueError) as exc:
        parser.exit(2, f"CURATED refused: {exc}\n")
    finally:
        if spark is not None:
            spark.stop()


if __name__ == "__main__":
    main()
