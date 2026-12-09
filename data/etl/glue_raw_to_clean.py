"""AWS Glue entry point: RAW -> CLEAN. Thin caller of data.etl.glue_jobs.raw_to_clean.

Uploaded to s3://<lake>/scripts/ by scripts/aws_package_etl.py. The code package is
extracted to a real folder (not imported from the zip) because the publishers hash their
own source files to build the run identity.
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
    parser.add_argument("--plan", required=True, help="key of the selection plan in the lake")
    parser.add_argument("--execution", required=True, help="name shared by both jobs of a run")
    parser.add_argument("--max-invalid-ratio", default=0.0, type=float)
    args, _ = parser.parse_known_args()  # Glue adds its own arguments (--JOB_NAME, ...)
    client = boto3.client("s3")
    load_package(client, args.lake_bucket, args.package)
    from data.etl.glue_jobs import raw_to_clean

    raw_to_clean(client, args.lake_bucket, args.plan, args.execution, args.max_invalid_ratio)


if __name__ == "__main__":
    main()
