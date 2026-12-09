"""Publish one local CURATED snapshot to the AWS data lake and register it in Athena.

  1. upload  <curated-root>/curated/<run id>/ and runs/<run id>/ to the same keys in S3
  2. create one external table per catalogue entry, pointing at that snapshot
  3. create the views of data/analytics/sql/views.sql
  4. print the billed totals so they can be compared with the local reference values

The snapshot is verified locally before anything is sent. Tables are dropped and
re-created (they are external: dropping never deletes data), so a re-run with another
run id re-points the database. Credentials and region come from the environment.

  python scripts/aws_publish_curated.py --run-id <id> --bucket <lake> \
      --results s3://<query results bucket>/admin/ --database finops_dev
"""

import argparse
import json
import re
import sys
import time
from pathlib import Path

import boto3

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from data.analytics.catalog import VIEWS  # noqa: E402
from data.analytics.snapshots import verify  # noqa: E402

NAME = re.compile(r"[a-z_][a-z0-9_]*")


class Athena:
    def __init__(self, client, database: str, results: str, workgroup: str):
        self.client, self.database, self.results, self.workgroup = client, database, results, workgroup  # fmt: skip

    def run(self, sql: str) -> list[list[str | None]]:
        started = self.client.start_query_execution(
            QueryString=sql,
            QueryExecutionContext={"Database": self.database},
            ResultConfiguration={"OutputLocation": self.results},
            WorkGroup=self.workgroup,
        )["QueryExecutionId"]
        while True:
            status = self.client.get_query_execution(QueryExecutionId=started)["QueryExecution"]["Status"]  # fmt: skip
            if status["State"] in {"SUCCEEDED", "FAILED", "CANCELLED"}:
                break
            time.sleep(1)
        if status["State"] != "SUCCEEDED":
            raise RuntimeError(f"{status['State']}: {status.get('StateChangeReason')}\n{sql}")
        rows = []
        for page in self.client.get_paginator("get_query_results").paginate(QueryExecutionId=started):  # fmt: skip
            rows += [[cell.get("VarCharValue") for cell in row["Data"]] for row in page["ResultSet"]["Rows"]]  # fmt: skip
        return rows


def upload(s3, root: Path, bucket: str, prefixes: list[str]) -> int:
    count = 0
    for prefix in prefixes:
        for path in sorted((root / prefix).rglob("*")):
            if path.is_file():
                s3.upload_file(str(path), bucket, path.relative_to(root).as_posix())
                count += 1
    return count


def table_ddl(name: str, table: dict, root: Path, bucket: str) -> list[str]:
    if not NAME.fullmatch(name) or not all(NAME.fullmatch(column) for column in table["columns"]):
        raise ValueError(f"unexpected identifier in catalogue table {name}")
    # A snapshot table with no row is one plain Parquet file: year/month are ordinary columns.
    partitioned = any((root / table["path"]).glob("year=*"))
    keys = table["partition_keys"] if partitioned else []
    columns = ", ".join(f"`{column}` {spec['athena']}" for column, spec in table["columns"].items()
                        if column not in keys)  # fmt: skip
    partition = ("PARTITIONED BY (" + ", ".join(f"`{key}` {table['columns'][key]['athena']}" for key in keys) + ") "
                 if keys else "")  # fmt: skip
    statements = [
        f"DROP TABLE IF EXISTS `{name}`",
        f"CREATE EXTERNAL TABLE `{name}` ({columns}) {partition}"
        f"STORED AS PARQUET LOCATION 's3://{bucket}/{table['path']}/'",
    ]
    return statements + ([f"MSCK REPAIR TABLE `{name}`"] if keys else [])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)  # fmt: skip
    parser.add_argument("--curated-root", type=Path, default=ROOT / ".local" / "B05-output")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--bucket", required=True)
    parser.add_argument("--database", required=True)
    parser.add_argument("--results", required=True, help="s3://bucket/prefix/ for DDL results")
    parser.add_argument("--workgroup", default="primary")
    parser.add_argument("--skip-upload", action="store_true")
    args = parser.parse_args()

    root = args.curated_root.resolve()
    verify(root, args.run_id, "curated_paths")  # refuse to publish a corrupt snapshot
    catalogue = json.loads((root / "runs" / args.run_id / "catalog.json").read_text(encoding="utf-8"))  # fmt: skip
    if not args.skip_upload:
        sent = upload(boto3.client("s3"), root, args.bucket,
                      [f"curated/{args.run_id}", f"runs/{args.run_id}"])  # fmt: skip
        print(f"uploaded {sent} files to s3://{args.bucket}")

    athena = Athena(boto3.client("athena"), args.database, args.results, args.workgroup)
    for name, table in sorted(catalogue["tables"].items()):
        for statement in table_ddl(name, table, root, args.bucket):
            athena.run(statement)
        print(f"table {name}: {athena.run(f'SELECT COUNT(*) FROM "{name}"')[1][0]} rows")
    for statement in VIEWS.read_text(encoding="utf-8").split(";"):
        if statement.strip():
            athena.run(statement.strip().replace("CREATE VIEW", "CREATE OR REPLACE VIEW", 1))
    print("views created")

    totals = athena.run(
        "SELECT data_source, role, cost_basis, currency, "
        "CAST(SUM(cost_amount) AS DECIMAL(38,2)) AS year_total, "
        "CAST(SUM(CASE WHEN month(usage_date) = 11 THEN cost_amount END) AS DECIMAL(38,2)) AS november "
        "FROM v_daily_billed GROUP BY 1, 2, 3, 4 ORDER BY 1, 2, 3, 4"
    )
    for row in totals:
        print(" | ".join("" if cell is None else cell for cell in row))


if __name__ == "__main__":
    main()
