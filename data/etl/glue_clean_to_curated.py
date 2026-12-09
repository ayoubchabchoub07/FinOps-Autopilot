"""AWS Glue entry point: CLEAN -> CURATED. Thin caller of data.etl.glue_jobs.clean_to_curated.

Uploaded to s3://<lake>/scripts/ by scripts/aws_package_etl.py. The CLEAN snapshot is the
one the first job recorded for the same execution, unless --clean-run-id names another.
"""

import argparse
import sys
import tempfile
import zipfile
from pathlib import Path

import boto3


def load_package(client, bucket: str, key: str) -> None:
    folder = Path(tempfile.mkdtemp(prefix="finops-code-"))
    archive = folder / "package.zip"
    client.download_file(bucket, key, str(archive))
    with zipfile.ZipFile(archive) as bundle:
        bundle.extractall(folder / "src")
    sys.path.insert(0, str(folder / "src"))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lake-bucket", required=True)
    parser.add_argument("--package", default="scripts/finops_etl.zip")
    parser.add_argument("--execution", required=True, help="name shared by both jobs of a run")
    parser.add_argument("--clean-run-id", default="")
    parser.add_argument("--budgets", default="", help="budget file inside the code package")
    args, _ = parser.parse_known_args()  # Glue adds its own arguments (--JOB_NAME, ...)
    client = boto3.client("s3")
    load_package(client, args.lake_bucket, args.package)
    from data.etl.glue_jobs import clean_to_curated

    clean_to_curated(client, args.lake_bucket, args.execution, args.clean_run_id or None,
                     args.budgets or None)  # fmt: skip


if __name__ == "__main__":
    main()
