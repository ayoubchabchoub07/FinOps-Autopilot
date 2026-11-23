import importlib.util
import json
import shutil
from pathlib import Path

import pytest

from data.adapters import PublicDatasetAdapter
from data.adapters.base import digest
from data.tests.b04.test_clean import CUR_HEADER, PUBLIC_HEADER, seal


def reader():
    assert importlib.util.find_spec("data.etl.inputs") is not None, "B04 RAW reader missing"
    from data.etl.inputs import read_plan

    return read_plan


def test_latest_partition_revision_selected_before_row_validation(tmp_path):
    read = reader()
    first = seal(
        tmp_path, CUR_HEADER + "a,2025-01-01T00:00:00Z,demo,AmazonEC2,1,USD\n", 1, "aws_cur"
    )
    last = seal(
        tmp_path, CUR_HEADER + "b,2025-01-01T00:00:00Z,demo,AmazonEC2,NaN,USD\n", 2, "aws_cur"
    )
    rows, audit = read(tmp_path, dict(version="1.0", objects=[last, first]))
    assert len(rows) == 1 and rows[0]["values"]["line_item_unblended_cost"] == "NaN"
    assert audit["raw_rows"] == 2 and audit["superseded_rows"] == 1


def test_wrong_row_width_is_retained_as_rejection_candidate(tmp_path):
    read = reader()
    entry = seal(
        tmp_path, PUBLIC_HEADER + "a,2025-01-01T00:00:00Z,demo,Compute,1,USD,unexpected\n", 1
    )
    rows, _ = read(tmp_path, dict(version="1.0", objects=[entry]))
    assert len(rows) == 1 and rows[0]["parse_error"] == "ROW_WIDTH"


def test_paths_outside_raw_and_duplicate_selection_are_rejected(tmp_path):
    read = reader()
    with pytest.raises(ValueError, match="path"):
        read(tmp_path, dict(version="1.0", objects=[dict(path="../secret", scope="s", revision=1)]))
    obj = seal(tmp_path, PUBLIC_HEADER + "a,2025-01-01T00:00:00Z,demo,Compute,1,USD\n", 1)
    with pytest.raises(ValueError, match="duplicate"):
        read(tmp_path, dict(version="1.0", objects=[obj, obj]))


def test_b03_csv_blank_lines_are_not_counted_as_records(tmp_path):
    source = tmp_path / "source"
    shutil.copytree(Path(__file__).parents[1] / "fixtures/b03/public", source)
    payload = source / "costs.csv"
    payload.write_bytes(payload.read_bytes().replace(b"\nfixture-2", b"\n\nfixture-2"))
    manifest = source / "manifest.json"
    metadata = json.loads(manifest.read_text())
    metadata["files"]["costs.csv"].update(
        sha256=digest(payload.read_bytes()), bytes=payload.stat().st_size
    )
    manifest.write_text(json.dumps(metadata))
    raw = tmp_path / "raw"
    receipt = PublicDatasetAdapter(manifest).write_raw(raw)[0]
    entry = dict(
        path=Path(receipt["raw_path"])
        .with_name("ingestion_manifest.json")
        .relative_to(raw)
        .as_posix(),
        scope="public-partition",
        revision=1,
    )
    rows, audit = reader()(raw, dict(version="1.0", objects=[entry]))
    assert len(rows) == 2 and audit["raw_rows"] == 2
    assert all(row["parse_error"] is None for row in rows)
    empty_fields = seal(tmp_path / "other", PUBLIC_HEADER + ",,,,,\n", 1)
    rows, audit = reader()(tmp_path / "other", dict(version="1.0", objects=[empty_fields]))
    assert len(rows) == 1 and audit["raw_rows"] == 1
