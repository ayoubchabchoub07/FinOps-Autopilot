"""The Glue wrappers end to end, on real Spark, against an S3 stand-in backed by a folder."""

import io
import json
from decimal import Decimal

import pytest

from data.tests.b04.test_clean import CUR_HEADER, seal


class FolderS3:
    """The few S3 calls the jobs make, served from a local folder (one bucket)."""

    def __init__(self, root):
        self.root = root
        self.uploads = []

    def _keys(self, prefix):
        return sorted(
            key
            for key in (p.relative_to(self.root).as_posix() for p in self.root.rglob("*") if p.is_file())
            if key.startswith(prefix)
        )  # fmt: skip

    def list_objects_v2(self, Bucket, Prefix, MaxKeys=1000):  # noqa: N803
        return {"Contents": [{"Key": key} for key in self._keys(Prefix)[:MaxKeys]]}

    def get_paginator(self, name):
        assert name == "list_objects_v2"
        client = self

        class Paginator:
            def paginate(self, Bucket, Prefix):  # noqa: N803
                return [client.list_objects_v2(Bucket, Prefix, 10**9)]

        return Paginator()

    def download_file(self, bucket, key, filename):
        with open(filename, "wb") as stream:
            stream.write((self.root / key).read_bytes())

    def upload_file(self, filename, bucket, key):
        self.put_object(Bucket=bucket, Key=key, Body=open(filename, "rb").read())

    def put_object(self, Bucket, Key, Body):  # noqa: N803
        target = self.root / Key
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(Body)
        self.uploads.append(Key)

    def get_object(self, Bucket, Key):  # noqa: N803
        return {"Body": io.BytesIO((self.root / Key).read_bytes())}


def lake(tmp_path, rows):
    bucket = tmp_path / "lake"
    entry = seal(bucket / "raw", CUR_HEADER + rows, 1, "aws_cur")
    client = FolderS3(bucket)
    client.put_object(Bucket="lake", Key="runs/plans/latest.json",
                      Body=json.dumps({"version": "1.0", "objects": [entry]}).encode())  # fmt: skip
    client.uploads.clear()
    return client, bucket


def test_both_jobs_publish_immutable_snapshots_and_a_rerun_uploads_nothing(spark, tmp_path):
    pytest.importorskip("pyspark", reason="Use the dedicated Spark runner")
    from data.analytics.snapshots import verify
    from data.etl import glue_jobs

    client, bucket = lake(
        tmp_path,
        "a,2025-01-01T00:00:00Z,demo,AmazonEC2,10,USD\nb,2025-01-02T00:00:00Z,demo,AmazonS3,2.5,USD\n",
    )
    clean = glue_jobs.raw_to_clean(client, "lake", "runs/plans/latest.json", "exec-1",
                                   spark=spark, work=tmp_path / "w1")  # fmt: skip
    assert clean["status"] == "PASS" and clean["accepted_rows"] == 2
    assert client.uploads[-2] == f"runs/{clean['run_id']}/COMPLETED"  # marker last, then pointer
    assert json.loads((bucket / "runs/executions/exec-1/clean.json").read_text())["run_id"] == clean["run_id"]  # fmt: skip
    verify(bucket, clean["run_id"], "clean_paths")  # the uploaded snapshot is complete and intact

    curated = glue_jobs.clean_to_curated(client, "lake", "exec-1", spark=spark,
                                         work=tmp_path / "w2")  # fmt: skip
    assert curated["status"] == "PASS"
    verify(bucket, curated["run_id"], "curated_paths")
    table = spark.read.parquet(str(bucket / curated["curated_paths"]["daily_cost_by_service"]))
    assert sum(row.cost_amount for row in table.collect()) == Decimal("12.5")

    before = {p: p.read_bytes() for p in bucket.rglob("*") if p.is_file()}
    client.uploads.clear()
    again = glue_jobs.raw_to_clean(client, "lake", "runs/plans/latest.json", "exec-2",
                                   spark=spark, work=tmp_path / "w3")  # fmt: skip
    assert again["run_id"] == clean["run_id"]
    assert client.uploads == ["runs/executions/exec-2/clean.json"]  # only the new pointer
    assert {p: p.read_bytes() for p in before} == before


def test_rejected_run_publishes_report_and_quarantine_then_fails(spark, tmp_path):
    pytest.importorskip("pyspark", reason="Use the dedicated Spark runner")
    from data.etl import glue_jobs
    from data.etl.raw_to_clean import QualityGateError

    client, bucket = lake(tmp_path, "a,not-a-date,demo,AmazonEC2,10,USD\n")
    with pytest.raises(QualityGateError):
        glue_jobs.raw_to_clean(client, "lake", "runs/plans/latest.json", "exec-1",
                               spark=spark, work=tmp_path / "w1")  # fmt: skip
    pointer = json.loads((bucket / "runs/executions/exec-1/clean.json").read_text())
    assert pointer["status"] == "REJECTED" and pointer["rejected_rows"] == 1
    assert any(key.startswith(f"quarantine/{pointer['run_id']}/") for key in client.uploads)
    assert not any(key.startswith("clean/") for key in client.uploads)
    with pytest.raises(ValueError, match="corrupt snapshot"):  # CURATED refuses a non-PASS input
        glue_jobs.clean_to_curated(client, "lake", "exec-1", spark=spark, work=tmp_path / "w2")


def test_keys_and_names_are_validated():
    from data.etl import glue_jobs

    with pytest.raises(ValueError):
        glue_jobs.pointer_key("../other", "clean")
    with pytest.raises(ValueError):
        glue_jobs.load_budgets("../../etc/passwd")
