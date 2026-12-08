"""Run the whole local DEMO pipeline and record which snapshots the application serves.

generate -> RAW -> CLEAN (Spark) -> CURATED (Spark) -> ML -> agent dry-run -> .env

Every step reuses an identical previous result instead of rewriting it, so running this
twice yields the same run identifiers and the same totals. No AWS call is made.

  python scripts/pipeline.py            # full run (Docker Desktop must be started)
  python scripts/pipeline.py --skip-spark   # reuse existing CLEAN/CURATED snapshots
"""

import argparse
import json
import subprocess
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PYTHON = ROOT / ".venv" / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
FIXTURES = ("public", "aws_cur", "opencost", "aws_boto3")
ENV_KEYS = ("FINOPS_CURATED_RUN_ID", "FINOPS_ML_RUN_ID", "FINOPS_AS_OF")


def run(command: list[str]) -> str:
    print("Running: " + " ".join(str(part) for part in command), flush=True)
    done = subprocess.run([str(part) for part in command], cwd=ROOT, check=True, text=True,
                          stdout=subprocess.PIPE)  # fmt: skip
    print(done.stdout, end="", flush=True)
    return done.stdout


def single_pass_run(root: Path, kind: str) -> str:
    """The one PASS snapshot of an output root; several candidates need a human choice."""
    found = []
    for report in sorted((root / "runs").glob("*/quality_report.json")):
        body = json.loads(report.read_text(encoding="utf-8"))
        if body.get("status") == "PASS" and (report.parent / "COMPLETED").exists():
            found.append(body["run_id"])
    if len(found) != 1:
        raise ValueError(f"expected exactly one PASS {kind} snapshot in {root}, found {len(found)}; "
                         "use a fresh output root or pass the run id explicitly")  # fmt: skip
    return found[0]


def write_plan(raw: Path, plan: Path) -> int:
    objects = []
    for manifest in sorted(raw.rglob("ingestion_manifest.json")):
        relative = manifest.relative_to(raw).as_posix()
        parts = relative.split("/")
        objects.append({"path": relative, "scope": f"{parts[2]}-{parts[3][:12]}", "revision": 1})
    if not objects:
        raise ValueError("no RAW object to select")
    plan.parent.mkdir(parents=True, exist_ok=True)
    plan.write_text(json.dumps({"version": "1.0", "objects": objects}, indent=2), encoding="utf-8")
    return len(objects)


def update_env(values: dict[str, str]) -> None:
    """Rewrite only the pipeline-owned keys of .env; everything else is preserved."""
    path = ROOT / ".env"
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    kept = [line for line in lines if line.split("=", 1)[0] not in ENV_KEYS]
    kept += [f"{key}={value}" for key, value in values.items()]
    path.write_text("\n".join(kept) + "\n", encoding="utf-8", newline="\n")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)  # fmt: skip
    parser.add_argument("--generated", type=Path, default=Path("data/generated/b03-demo"))
    parser.add_argument("--raw", type=Path, default=Path("data/raw"))
    parser.add_argument("--clean", type=Path, default=Path(".local/B04-output"))
    parser.add_argument("--curated", type=Path, default=Path(".local/B05-output"))
    parser.add_argument("--ml", type=Path, default=Path(".local/ml-output"))
    parser.add_argument("--agent", type=Path, default=Path(".local/agent-output"))
    parser.add_argument("--budgets", type=Path, default=Path("data/analytics/budgets.demo.json"))
    parser.add_argument("--cutoff", type=date.fromisoformat, default=date(2025, 12, 10),
                        help="demo 'today': the forecast only sees costs up to this date")  # fmt: skip
    parser.add_argument("--skip-spark", action="store_true")
    args = parser.parse_args()
    try:
        if not (ROOT / args.generated / "dataset_manifest.json").exists():
            run([PYTHON, "-m", "data.generators.synthetic", "--config",
                 "data/generators/demo_config.json", "--output", args.generated])  # fmt: skip
        run([PYTHON, "-m", "data.adapters", "--adapter", "synthetic", "--manifest",
             args.generated / "dataset_manifest.json", "--raw-root", args.raw])  # fmt: skip
        for name in FIXTURES:
            run([PYTHON, "-m", "data.adapters", "--adapter", name, "--manifest",
                 f"data/tests/fixtures/b03/{name}/manifest.json", "--raw-root", args.raw])  # fmt: skip
        plan = ROOT / ".local/b04-plan.json"
        selected = write_plan(ROOT / args.raw, plan)
        if not args.skip_spark:
            run([PYTHON, "scripts/etl.py", "run", "--raw-root", args.raw, "--plan", plan,
                 "--output", args.clean])  # fmt: skip
        clean_run = single_pass_run(ROOT / args.clean, "CLEAN")
        if not args.skip_spark:
            run([PYTHON, "scripts/etl.py", "curate", "--clean-root", args.clean, "--clean-run-id",
                 clean_run, "--output", args.curated, "--budgets", args.budgets])  # fmt: skip
        curated_run = single_pass_run(ROOT / args.curated, "CURATED")
        summary = json.loads(run([
            PYTHON, "-m", "ml.run", "--curated-root", args.curated, "--curated-run-id",
            curated_run, "--labels-root", args.raw / "cloud_costs/synthetic/synthetic",
            "--output", args.ml, "--cutoff", args.cutoff.isoformat()]))  # fmt: skip
        run([PYTHON, "-m", "ml.verify_metrics", args.ml / "runs" / summary["run_id"]])
        (ROOT / args.agent).mkdir(parents=True, exist_ok=True)
        run([PYTHON, "-m", "agent", "--inventory", "agent/fixtures/demo_inventory.json",
             "--output", args.agent / "recommendations.json"])  # fmt: skip
        update_env({"FINOPS_CURATED_RUN_ID": curated_run, "FINOPS_ML_RUN_ID": summary["run_id"],
                    "FINOPS_AS_OF": args.cutoff.isoformat()})  # fmt: skip
    except subprocess.CalledProcessError as exc:
        parser.exit(exc.returncode or 1, "Pipeline step failed; see the output above.\n")
    except (OSError, ValueError) as exc:
        parser.exit(2, f"Pipeline refused: {exc}\n")
    print(json.dumps({"status": "PIPELINE_COMPLETED", "label": "SYNTHETIC/DEMO",
                      "raw_objects_selected": selected, "clean_run_id": clean_run,
                      "curated_run_id": curated_run, "ml_run_id": summary["run_id"],
                      "ml_replay": summary["replay"], "as_of": args.cutoff.isoformat(),
                      "selected_model": summary["selection"]["selected_model"]}, indent=2))  # fmt: skip


if __name__ == "__main__":
    main()
