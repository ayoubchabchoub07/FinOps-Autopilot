"""Build and run the isolated local Spark environment, without AWS or host Java."""

import argparse
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
IMAGE = "finops-b04-spark:local"


def execute(command):
    print("Running: " + subprocess.list2cmdline(command), flush=True)
    subprocess.run(command, cwd=ROOT, check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("build", "test", "run"))
    parser.add_argument("--raw-root", type=Path)
    parser.add_argument("--plan", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--max-invalid-ratio", type=float, default=0.0)
    args = parser.parse_args()
    try:
        execute(["docker", "build", "-f", "data/etl/Dockerfile", "-t", IMAGE, "."])
        if args.action == "build":
            return
        command = [
            "docker",
            "run",
            "--rm",
            "--pull",
            "never",
            "--network",
            "none",
            "--cpus",
            "2",
            "--memory",
            "4g",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
        ]
        if args.action == "test":
            execute(
                command
                + [IMAGE, "python", "-m", "pytest", "data/tests", "-q", "-p", "no:cacheprovider"]
            )
            return
        if not all((args.raw_root, args.plan, args.output)):
            parser.error("run requires --raw-root, --plan and --output")
        raw, plan, output = (
            args.raw_root.resolve(strict=True),
            args.plan.resolve(strict=True),
            args.output.resolve(),
        )
        if not raw.is_dir() or not plan.is_file():
            raise ValueError("RAW directory and selection plan file required")
        if raw == output or raw.is_relative_to(output) or output.is_relative_to(raw):
            raise ValueError("RAW and output directories must be disjoint")
        if plan.is_relative_to(output):
            raise ValueError("selection plan must be outside output")
        output.mkdir(parents=True, exist_ok=True)
        for source, target, readonly in (
            (raw, "/input/raw", True),
            (plan, "/input/plan.json", True),
            (output, "/output", False),
        ):
            if "," in str(source):
                raise ValueError("Docker mount paths must not contain commas")
            command += [
                "--mount",
                f"type=bind,source={source},target={target}" + (",readonly" if readonly else ""),
            ]
        execute(
            command
            + [
                IMAGE,
                "python",
                "-m",
                "data.etl.raw_to_clean",
                "--raw-root",
                "/input/raw",
                "--plan",
                "/input/plan.json",
                "--output",
                "/output",
                "--max-invalid-ratio",
                str(args.max_invalid_ratio),
            ]
        )
    except subprocess.CalledProcessError as exc:
        parser.exit(exc.returncode, "Local Spark command failed; inspect the command output.\n")
    except (OSError, ValueError) as exc:
        parser.exit(2, f"Local Spark refused: {exc}\n")


if __name__ == "__main__":
    main()
