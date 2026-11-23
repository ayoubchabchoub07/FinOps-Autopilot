"""Verify B03 RAW snapshots and select explicitly ordered file revisions locally."""

import csv
import io
import json
from pathlib import Path, PurePosixPath

from data.adapters.base import digest, json_bytes, load_object
from data.adapters.profiles import PROFILES

IDENTITY_FIELDS = (
    "adapter",
    "schema_version",
    "role",
    "source_sha256",
    "cost_basis",
    "currency",
    "labels_sha256",
)


def _records(payload: bytes, adapter: str) -> list[tuple[dict, str, str | None]]:
    try:
        if adapter in {"opencost", "aws_boto3"}:
            values = json.loads(payload)
            if not isinstance(values, list):
                raise ValueError("RAW JSON must be an array")
            return [
                (
                    row if isinstance(row, dict) else {},
                    json.dumps(row),
                    None if isinstance(row, dict) else "ROW_TYPE",
                )
                for row in values
            ]
        reader = csv.reader(io.StringIO(payload.decode("utf-8-sig"), newline=""), strict=True)
        fields = next(reader, [])
        if not fields or len(fields) != len(set(fields)):
            raise ValueError("RAW schema: empty or duplicate headers")
        return [
            (
                dict(zip(fields, row)),
                json.dumps(row),
                None if len(row) == len(fields) else "ROW_WIDTH",
            )
            for row in reader
            if row != []  # Match B03 DictReader: blank lines are not observations.
        ]
    except (UnicodeError, csv.Error, json.JSONDecodeError) as exc:
        raise ValueError("unreadable RAW structure; cannot account for rows") from exc


def read_plan(raw_root: Path, plan: dict) -> tuple[list[dict], dict]:
    if not isinstance(plan, dict) or plan.get("version") != "1.0":
        raise ValueError("selection plan version must be 1.0")
    if not isinstance(plan.get("objects"), list) or not plan["objects"]:
        raise ValueError("selection plan requires objects")
    raw_root = Path(raw_root).resolve(strict=True)
    captured, seen, groups = [], set(), {}
    for entry in plan["objects"]:
        if not isinstance(entry, dict):
            raise ValueError("invalid plan entry")
        name = entry.get("path")
        if (
            not isinstance(name, str)
            or not name
            or "\\" in name
            or ":" in name
            or PurePosixPath(name).is_absolute()
            or ".." in name.split("/")
        ):
            raise ValueError("RAW path must be relative and contained")
        receipt_path = (raw_root / name).resolve(strict=True)
        if (
            not receipt_path.is_relative_to(raw_root)
            or receipt_path.name != "ingestion_manifest.json"
        ):
            raise ValueError("RAW path escapes root or is not an ingestion manifest")
        if receipt_path in seen:
            raise ValueError("duplicate RAW selection")
        seen.add(receipt_path)
        scope, revision = entry.get("scope"), entry.get("revision")
        if (
            not isinstance(scope, str)
            or not scope.strip()
            or type(revision) is not int
            or revision < 0
        ):
            raise ValueError("scope and nonnegative integer revision required")
        folder = receipt_path.parent

        def read(name):
            target = (folder / name).resolve(strict=True)
            if not target.is_relative_to(folder):
                raise ValueError("RAW artifact path escapes object")
            return target.read_bytes()

        body = read("ingestion_manifest.json")
        receipt = load_object(body)
        if read("COMPLETED").decode() != digest(body):
            raise ValueError("RAW integrity: manifest hash mismatch")
        try:
            profile = PROFILES[receipt["adapter"]]
            identity = {key: receipt[key] for key in IDENTITY_FIELDS}
            if (
                receipt["object_id"] != digest(json_bytes(identity))
                or receipt["contract_version"] != "1.0"
                or receipt["dataset"] != profile[0]
                or receipt["schema_version"] != profile[1]
                or receipt["data_source"] != profile[2]
                or receipt["cost_basis"] != profile[3]
                or receipt["dataset_label"] != "DEMO"
                or receipt["currency"] != ("USD" if profile[3] else None)
            ):
                raise ValueError("RAW integrity: profile or object identity mismatch")
            payload = read("payload")
            if digest(payload) != receipt["source_sha256"]:
                raise ValueError("RAW payload hash mismatch")
            if digest(read("source_manifest.json")) != receipt["source_manifest_sha256"]:
                raise ValueError("RAW source manifest hash mismatch")
            if receipt["labels_sha256"] and digest(read("labels.csv")) != receipt["labels_sha256"]:
                raise ValueError("RAW labels hash mismatch")
            for field in ("source_file", "ingestion_run_id", "ingested_at"):
                if not isinstance(receipt[field], str) or not receipt[field].strip():
                    raise ValueError(f"RAW missing lineage: {field}")
            records = _records(payload, receipt["adapter"])
            if type(receipt["rows"]) is not int or receipt["rows"] != len(records):
                raise ValueError("RAW integrity: row count mismatch")
        except KeyError as exc:
            raise ValueError(f"RAW integrity: missing/unknown field {exc}") from exc
        key = (
            receipt["dataset"],
            receipt["data_source"],
            receipt["adapter"],
            scope,
            receipt["role"],
        )
        if revision in groups.setdefault(key, {}):
            raise ValueError("ambiguous revision: multiple objects for one scope/version")
        groups[key][revision] = receipt["object_id"]
        captured.append((entry, receipt, records, key, digest(body)))
    rows, audit = [], dict(raw_rows=0, superseded_rows=0, inputs=[])
    for entry, receipt, records, key, receipt_hash in captured:
        superseded = entry["revision"] != max(groups[key])
        audit["raw_rows"] += len(records)
        audit["superseded_rows"] += len(records) if superseded else 0
        audit["inputs"].append(
            dict(
                object_id=receipt["object_id"],
                manifest_sha256=receipt_hash,
                scope=entry["scope"],
                revision=entry["revision"],
                rows=len(records),
                disposition="superseded" if superseded else "selected",
            )
        )
        if superseded:
            continue
        for line, (values, raw_record, error) in enumerate(records, 1):
            rows.append(
                dict(
                    values={
                        k: (json.dumps(v) if not isinstance(v, str) and v is not None else v)
                        for k, v in values.items()
                    },
                    raw_record=raw_record,
                    raw_line=line,
                    parse_error=error,
                    adapter=receipt["adapter"],
                    dataset=receipt["dataset"],
                    data_source=receipt["data_source"],
                    source_file=receipt["source_file"],
                    ingestion_run_id=receipt["ingestion_run_id"],
                    ingested_at=receipt["ingested_at"],
                    raw_object_id=receipt["object_id"],
                    source_scope=entry["scope"],
                    revision=entry["revision"],
                    role=receipt["role"],
                    declared_basis=receipt["cost_basis"],
                    declared_currency=receipt["currency"],
                )
            )
    audit["inputs"].sort(key=lambda item: (item["scope"], item["revision"], item["object_id"]))
    if audit["raw_rows"] == 0:
        raise ValueError("empty RAW selection")
    return rows, audit
