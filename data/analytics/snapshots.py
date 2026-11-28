"""Fail-closed local snapshot verification shared by publisher and catalogue."""

import os
import re
from pathlib import Path, PurePosixPath

from data.adapters.base import digest, load_object


def filesystem_root(root) -> Path:
    """Use extended Windows paths without changing global OS settings."""
    root = Path(root).resolve()
    if os.name == "nt" and not str(root).startswith("\\\\?\\"):
        value = str(root)
        root = Path("\\\\?\\UNC\\" + value[2:] if value.startswith("\\\\") else "\\\\?\\" + value)
    return root


def local_path(root: Path, relative: str) -> Path:
    root = filesystem_root(root)
    path = PurePosixPath(relative)
    if (
        not relative
        or path.is_absolute()
        or ".." in path.parts
        or "\\" in relative
        or ":" in relative
    ):
        raise ValueError("invalid snapshot artifact path")
    target = root.joinpath(*path.parts)
    if not target.resolve().is_relative_to(root.resolve()):
        raise ValueError("snapshot artifact escapes root")
    if target.is_symlink() or any(p.is_symlink() for p in target.parents if p != root.parent):
        raise ValueError("snapshot symlinks are not supported")
    return target


def inventory(root: Path, paths: list[str]) -> dict[str, str]:
    root = filesystem_root(root)
    files = {}
    for relative in paths:
        path = local_path(root, relative)
        candidates = [path] if path.is_file() else path.rglob("*")
        for candidate in candidates:
            if candidate.is_file():
                key = candidate.relative_to(root).as_posix()
                files[key] = digest(local_path(root, key).read_bytes())
    return files


def verify(root, run_id: str, path_key: str) -> dict:
    root = filesystem_root(root)
    if not re.fullmatch(r"[0-9a-f]{64}", run_id):
        raise ValueError("invalid snapshot run_id")
    if path_key not in {"clean_paths", "curated_paths"}:
        raise ValueError("unknown snapshot kind")
    try:
        directory = local_path(root, f"runs/{run_id}")
        body = (directory / "quality_report.json").read_bytes()
        report = load_object(body)
        if (directory / "COMPLETED").read_text() != digest(body):
            raise ValueError("report integrity mismatch")
        if report["status"] != "PASS" or report["run_id"] != run_id:
            raise ValueError("snapshot is not PASS")
        from data.adapters.base import json_bytes

        if digest(json_bytes(report["identity"])) != run_id:
            raise ValueError("snapshot identity mismatch")
        paths = list(report[path_key].values())
        zone = "clean" if path_key == "clean_paths" else "curated"
        if any(not p.startswith(f"{zone}/{run_id}/") for p in paths):
            raise ValueError("snapshot references another run")
        if path_key == "clean_paths":
            quarantine = list(report.get("quarantine_paths", {}).values())
            if any(not p.startswith(f"quarantine/{run_id}/") for p in quarantine):
                raise ValueError("quarantine references another run")
            paths += quarantine
        else:
            paths += [f"runs/{run_id}/catalog.json", f"runs/{run_id}/views.sql"]
        if not all(local_path(root, p).exists() for p in paths):
            raise ValueError("missing snapshot artifact")
        if inventory(root, paths) != report["artifacts"]:
            raise ValueError("artifact integrity mismatch")
        return report
    except (OSError, KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"incomplete or corrupt snapshot: {exc}") from exc
