"""AWS Glue side of the ETL: copy lake prefixes to local folders, run the local job, copy back.

The publishers in raw_to_clean.py and clean_to_curated.py are file-based on purpose
(hashes, exclusive creation, replay checks). The demo volumes are a few megabytes, so a
Glue job downloads its inputs, runs the unchanged publisher with Spark in local mode on
the driver, then uploads the snapshot. Nothing in data.etl.transform or data.etl.curated
knows about S3.

A snapshot is immutable: if `runs/<run id>/COMPLETED` is already in the lake, the job
uploads nothing and reuses it, so a retry or a re-run never rewrites published data.
"""

import json
import re
import tempfile
from pathlib import Path, PurePosixPath

from data.adapters.base import load_object

RUN_ID = re.compile(r"[0-9a-f]{64}")
EXECUTION = re.compile(r"[A-Za-z0-9_-]{1,80}")
PACKAGE_ROOT = Path(__file__).resolve().parents[2]


def exists(client, bucket: str, key: str) -> bool:
    found = client.list_objects_v2(Bucket=bucket, Prefix=key, MaxKeys=1).get("Contents", [])
    return any(item["Key"] == key for item in found)


def download(client, bucket: str, prefix: str, root: Path) -> int:
    """Copy every object under `prefix` to the same relative path under `root`."""
    count = 0
    for page in client.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
        for item in page.get("Contents", []):
            key = item["Key"]
            parts = PurePosixPath(key).parts
            if key.endswith("/") or ".." in parts or "\\" in key or ":" in key:
                raise ValueError(f"unexpected lake key: {key}")
            target = root.joinpath(*parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            client.download_file(bucket, key, str(target))
            count += 1
    return count


def publish(client, bucket: str, root: Path, run_id: str, zones: list[str]) -> int:
    """Upload one snapshot; the COMPLETED marker goes last, so a partial upload is never valid."""
    marker = f"runs/{run_id}/COMPLETED"
    if exists(client, bucket, marker):
        return 0
    files = sorted(
        path
        for zone in zones
        for path in (root / zone / run_id).rglob("*")
        if path.is_file() and path.relative_to(root).as_posix() != marker
    )
    for path in files:
        client.upload_file(str(path), bucket, path.relative_to(root).as_posix())
    client.upload_file(str(root / marker), bucket, marker)
    return len(files) + 1


def pointer_key(execution: str, stage: str) -> str:
    if not EXECUTION.fullmatch(execution):
        raise ValueError("execution name must be 1-80 letters, digits, '-' or '_'")
    return f"runs/executions/{execution}/{stage}.json"


def put_json(client, bucket: str, key: str, value: dict) -> None:
    client.put_object(
        Bucket=bucket, Key=key, Body=json.dumps(value, sort_keys=True).encode("utf-8")
    )


def get_json(client, bucket: str, key: str) -> dict:
    return load_object(client.get_object(Bucket=bucket, Key=key)["Body"].read())


def session(name: str):
    """Spark in local mode on the Glue driver: the publishers read and write local files."""
    from pyspark.sql import SparkSession

    spark = (
        SparkSession.builder.master("local[2]")
        .appName(name)
        .config("spark.ui.enabled", "false")
        .config("spark.sql.shuffle.partitions", "2")
        .config("spark.sql.session.timeZone", "UTC")
        .config("spark.hadoop.fs.defaultFS", "file:///")
        # The Python workers that run the UDFs are separate processes: they need the
        # extracted code package on their path too, not only the driver.
        .config("spark.executorEnv.PYTHONPATH", str(PACKAGE_ROOT))
        .getOrCreate()
    )
    spark.sparkContext.setLogLevel("ERROR")
    return spark


def single_run(root: Path) -> str:
    runs = [path.name for path in (root / "runs").iterdir() if path.is_dir()]
    if len(runs) != 1 or not RUN_ID.fullmatch(runs[0]):
        raise ValueError(f"expected exactly one run in {root / 'runs'}, found {len(runs)}")
    return runs[0]


def raw_to_clean(client, bucket: str, plan_key: str, execution: str, max_invalid_ratio=0.0,
                 spark=None, work: Path | None = None) -> dict:  # fmt: skip
    from data.etl.raw_to_clean import QualityGateError, run

    work = Path(work or tempfile.mkdtemp(prefix="finops-clean-"))
    output = work / "output"
    plan = get_json(client, bucket, plan_key)
    if not download(client, bucket, "raw/", work):
        raise ValueError("no RAW object in the lake")
    owned = spark is None
    spark = spark or session("FinOps RAW to CLEAN")
    failure = None
    try:
        try:
            run(spark, work / "raw", plan, output, max_invalid_ratio)
        except QualityGateError as exc:  # the report and the quarantine are still published
            failure = exc
        run_id = single_run(output)
        sent = publish(client, bucket, output, run_id, ["clean", "quarantine", "runs"])
        report = load_object((output / "runs" / run_id / "quality_report.json").read_bytes())
        summary = {
            key: report[key]
            for key in (
                "run_id",
                "status",
                "raw_rows",
                "accepted_rows",
                "rejected_rows",
                "superseded_rows",
            )  # fmt: skip
        }
        put_json(client, bucket, pointer_key(execution, "clean"), summary)
        print(json.dumps({**summary, "uploaded_files": sent}))
        if failure is not None:
            raise failure
        return report
    finally:
        if owned:
            spark.stop()


def load_budgets(relative: str | None) -> list:
    if not relative:
        return []
    path = (PACKAGE_ROOT / relative).resolve()
    if not path.is_relative_to(PACKAGE_ROOT):
        raise ValueError("budget file must be inside the code package")
    config = load_object(path.read_bytes())
    if config.get("version") != "1.0" or set(config) != {"version", "budgets"}:
        raise ValueError("expected budget config version 1.0")
    return config["budgets"]


def clean_to_curated(client, bucket: str, execution: str, clean_run_id: str | None = None,
                     budgets: str | None = None, spark=None, work: Path | None = None) -> dict:  # fmt: skip
    from data.etl.clean_to_curated import run

    if not clean_run_id:
        clean_run_id = get_json(client, bucket, pointer_key(execution, "clean"))["run_id"]
    if not RUN_ID.fullmatch(clean_run_id):
        raise ValueError("invalid CLEAN run id")
    work = Path(work or tempfile.mkdtemp(prefix="finops-curated-"))
    clean_root, output = work / "clean-snapshot", work / "output"
    for zone in ("runs", "clean", "quarantine"):
        download(client, bucket, f"{zone}/{clean_run_id}/", clean_root)
    owned = spark is None
    spark = spark or session("FinOps CLEAN to CURATED")
    try:
        report = run(spark, clean_root, clean_run_id, output, load_budgets(budgets))
        run_id = report["run_id"]
        sent = publish(client, bucket, output, run_id, ["curated", "runs"])
        summary = {
            "run_id": run_id,
            "status": report["status"],
            "clean_run_id": clean_run_id,
            "datasets": report["datasets"],
            "reconciliation": report["reconciliation"],
        }
        put_json(client, bucket, pointer_key(execution, "curated"), summary)
        print(json.dumps({**summary, "uploaded_files": sent}))
        return report
    finally:
        if owned:
            spark.stop()
