"""Local orchestrator around shared PySpark transforms; immutable output snapshots."""

import argparse
import json
import math
from datetime import UTC, datetime
from pathlib import Path

from pyspark.sql import SparkSession
from pyspark.sql import functions as F

from data.adapters.base import digest, json_bytes, load_object
from data.etl.inputs import read_plan
from data.etl.transform import envelope_frame, normalize

VERSION = "clean/1.0"


class QualityGateError(ValueError):
    """Rows are accounted for, but the configured quality gate refused publication."""


def _files(root, paths):
    return {
        p.relative_to(root).as_posix(): digest(p.read_bytes())
        for relative in paths
        for p in (root / relative).rglob("*")
        if p.is_file()
    }


def run(spark, raw_root, plan, output, max_invalid_ratio=0.0):
    if (
        isinstance(max_invalid_ratio, bool)
        or not isinstance(max_invalid_ratio, (int, float))
        or not math.isfinite(max_invalid_ratio)
        or not 0 <= max_invalid_ratio <= 1
    ):
        raise ValueError("max_invalid_ratio must be between 0 and 1")
    raw_root, output = Path(raw_root).resolve(), Path(output).resolve()
    if raw_root == output or output.is_relative_to(raw_root) or raw_root.is_relative_to(output):
        raise ValueError("RAW and output directories must be disjoint")
    rows, audit = read_plan(raw_root, plan)  # Validate source integrity even on replay.
    spark.conf.set("spark.sql.session.timeZone", "UTC")
    spark.conf.set("spark.sql.timestampType", "TIMESTAMP_LTZ")
    spark.conf.set("spark.sql.parquet.outputTimestampType", "TIMESTAMP_MICROS")
    code_hash = digest(
        b"".join(
            Path(__file__).with_name(name).read_bytes()
            for name in ("inputs.py", "transform.py", "raw_to_clean.py")
        )
    )
    identity = dict(
        version=VERSION,
        code_sha256=code_hash,
        spark=spark.version,
        max_invalid_ratio=max_invalid_ratio,
        inputs=audit["inputs"],
    )
    run_id = digest(json_bytes(identity))
    run_dir = output / "runs" / run_id
    if not run_dir.resolve().is_relative_to(output):
        raise ValueError("output path escapes root")
    run_dir.parent.mkdir(parents=True, exist_ok=True)
    try:
        run_dir.mkdir()
    except FileExistsError:
        try:
            body = (run_dir / "quality_report.json").read_bytes()
            report = load_object(body)
            if (run_dir / "COMPLETED").read_text() != digest(body) or report[
                "identity"
            ] != identity:
                raise ValueError("report hash mismatch")
            paths = list(report["clean_paths"].values()) + list(report["quarantine_paths"].values())
            if any(not (output / p).resolve().is_relative_to(output) for p in paths):
                raise ValueError("artifact path escapes root")
            if _files(output, paths) != report["artifacts"]:
                raise ValueError("output artifact hash mismatch")
        except (OSError, KeyError, ValueError, TypeError) as exc:
            raise ValueError("incomplete or corrupt CLEAN run; existing files preserved") from exc
        if report["status"] == "REJECTED":
            raise QualityGateError(
                f"quality threshold exceeded; see {run_dir / 'quality_report.json'}"
            )
        return report

    report = dict(
        identity=identity,
        run_id=run_id,
        generated_at=datetime.now(UTC).isoformat(),
        status="PENDING",
        **audit,
        accepted_rows=0,
        rejected_rows=0,
        invalid_rows=0,
        duplicate_rows=0,
        datasets={},
        clean_paths={},
        quarantine_paths={},
    )
    frames = []
    try:
        frame = envelope_frame(spark, rows)
        for dataset in sorted({row["dataset"] for row in rows}):
            clean, quarantine = normalize(frame, dataset)
            clean, quarantine = clean.cache(), quarantine.cache()
            frames.append((dataset, clean, quarantine))
            accepted, rejected = clean.count(), quarantine.count()
            duplicates = quarantine.filter(
                F.array_contains("reasons", "DUPLICATE_IDENTICAL")
            ).count()
            reasons = {
                r.reason: r["count"]
                for r in quarantine.select(F.explode("reasons").alias("reason"))
                .groupBy("reason")
                .count()
                .collect()
            }
            report["accepted_rows"] += accepted
            report["rejected_rows"] += rejected
            report["duplicate_rows"] += duplicates
            report["invalid_rows"] += rejected - duplicates
            report["datasets"][dataset] = dict(
                accepted_rows=accepted,
                rejected_rows=rejected,
                duplicate_rows=duplicates,
                reasons=reasons,
                schema=clean.schema.jsonValue(),
            )
            if rejected:
                relative = f"quarantine/{run_id}/{dataset}"
                if not (output / relative).resolve().is_relative_to(output):
                    raise ValueError("quarantine path escapes output")
                quarantine.write.mode("errorifexists").json(str(output / relative))
                report["quarantine_paths"][dataset] = relative
        assert (
            report["raw_rows"]
            == report["accepted_rows"] + report["rejected_rows"] + report["superseded_rows"]
        )
        denominator = report["raw_rows"] - report["superseded_rows"]
        report["invalid_ratio"] = report["invalid_rows"] / denominator if denominator else 0.0
        passed = report["invalid_ratio"] <= max_invalid_ratio
        if passed:
            for dataset, clean, _ in frames:
                time_column = {
                    "cloud_costs": "usage_date",
                    "k8s_usage": "observation_time",
                    "resource_inventory": "snapshot_at",
                }[dataset]
                relative = f"clean/{run_id}/{dataset}"
                if not (output / relative).resolve().is_relative_to(output):
                    raise ValueError("CLEAN path escapes output")
                partitioned = clean.withColumn("year", F.year(time_column)).withColumn(
                    "month", F.month(time_column)
                )
                if report["datasets"][dataset]["accepted_rows"]:
                    partitioned.write.mode("errorifexists").partitionBy("year", "month").parquet(
                        str(output / relative)
                    )
                else:
                    # Empty partitioned writes have no data file/schema to read back.
                    # Preserve a typed empty Parquet file including year/month columns.
                    partitioned.coalesce(1).write.mode("errorifexists").parquet(
                        str(output / relative)
                    )
                report["clean_paths"][dataset] = relative
        report["status"] = "PASS" if passed else "REJECTED"
        report["artifacts"] = _files(
            output, list(report["clean_paths"].values()) + list(report["quarantine_paths"].values())
        )
        with (run_dir / "quality_report.json").open("xb") as stream:
            stream.write(json_bytes(report))
        with (run_dir / "COMPLETED").open("x", encoding="ascii") as stream:
            stream.write(digest(json_bytes(report)))
        if not passed:
            raise QualityGateError(
                f"quality threshold exceeded; see {run_dir / 'quality_report.json'}"
            )
        return report
    finally:
        for _, clean, quarantine in frames:
            clean.unpersist()
            quarantine.unpersist()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw-root", required=True, type=Path)
    parser.add_argument("--plan", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--max-invalid-ratio", default=0.0, type=float)
    args = parser.parse_args()
    spark = None
    try:
        plan = load_object(args.plan.read_bytes())
        spark = (
            SparkSession.builder.master("local[2]")
            .appName("FinOps B04 local")
            .config("spark.ui.enabled", "false")
            .config("spark.sql.shuffle.partitions", "2")
            .config("spark.driver.host", "127.0.0.1")
            .config("spark.driver.bindAddress", "127.0.0.1")
            .config("spark.sql.session.timeZone", "UTC")
            .getOrCreate()
        )
        spark.sparkContext.setLogLevel("ERROR")
        report = run(spark, args.raw_root, plan, args.output, args.max_invalid_ratio)
        print(
            json.dumps(
                {
                    k: report[k]
                    for k in (
                        "run_id",
                        "status",
                        "raw_rows",
                        "accepted_rows",
                        "rejected_rows",
                        "superseded_rows",
                    )
                }
            )
        )
    except QualityGateError as exc:
        parser.exit(3, f"{exc}\n")
    except (OSError, ValueError) as exc:
        parser.exit(2, f"CLEAN refused: {exc}\n")
    finally:
        if spark is not None:
            spark.stop()


if __name__ == "__main__":
    main()
