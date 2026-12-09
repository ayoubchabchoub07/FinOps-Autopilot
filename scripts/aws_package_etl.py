"""Package the ETL code for AWS Glue and upload it to s3://<lake>/scripts/.

Sends three objects: the two Glue entry scripts and finops_etl.zip, which holds the
`data` package (adapters, analytics, contracts, etl, generators) without tests, caches or datasets. The zip is
built with fixed timestamps and sorted names, so identical sources give identical bytes.

  python scripts/aws_package_etl.py --bucket <lake>          # build and upload
  python scripts/aws_package_etl.py --output build/etl.zip   # build only
"""

import argparse
import hashlib
import io
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGES = ("adapters", "analytics", "contracts", "etl", "generators")
SUFFIXES = {".py", ".sql", ".json"}
ENTRY_SCRIPTS = ("glue_raw_to_clean.py", "glue_clean_to_curated.py")


def build() -> bytes:
    files = sorted(
        path
        for package in PACKAGES
        for path in (ROOT / "data" / package).rglob("*")
        if path.is_file() and path.suffix in SUFFIXES and "__pycache__" not in path.parts
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as bundle:
        for path in files:
            info = zipfile.ZipInfo(path.relative_to(ROOT).as_posix(), date_time=(1980, 1, 1, 0, 0, 0))  # fmt: skip
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            # Normalise line endings: a Windows checkout must hash like a Linux one.
            bundle.writestr(info, path.read_bytes().replace(b"\r\n", b"\n"))
    return buffer.getvalue()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)  # fmt: skip
    parser.add_argument("--bucket")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if not args.bucket and not args.output:
        parser.error("give --bucket, --output or both")
    body = build()
    print(f"finops_etl.zip: {len(body)} bytes, sha256 {hashlib.sha256(body).hexdigest()}")
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_bytes(body)
    if args.bucket:
        import boto3

        client = boto3.client("s3")
        client.put_object(Bucket=args.bucket, Key="scripts/finops_etl.zip", Body=body)
        for name in ENTRY_SCRIPTS:
            source = (ROOT / "data" / "etl" / name).read_bytes().replace(b"\r\n", b"\n")
            client.put_object(Bucket=args.bucket, Key=f"scripts/{name}", Body=source)
        print(f"uploaded 3 objects to s3://{args.bucket}/scripts/")


if __name__ == "__main__":
    main()
