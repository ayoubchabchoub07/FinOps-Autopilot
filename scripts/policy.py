"""Build the policy toolbox image and run cfn-lint, cfn-guard and OPA checks in it.

The container has no network at run time, a read-only view of the repository and no AWS
credentials. Usage: python scripts/policy.py [--output docs/evidence/B10-policy-checks.json]
"""

import argparse
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
IMAGE = "finops-policy-tools:local"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    try:
        subprocess.run(["docker", "build", "-f", "infrastructure/tools.Dockerfile", "-t", IMAGE,
                        "infrastructure"], cwd=ROOT, check=True)  # fmt: skip
        done = subprocess.run(
            ["docker", "run", "--rm", "--pull", "never", "--network", "none", "--cap-drop", "ALL",
             "--security-opt", "no-new-privileges", "--mount",
             f"type=bind,source={ROOT},target=/workspace,readonly", IMAGE,
             "python", "/workspace/scripts/policy_checks.py"],
            cwd=ROOT, check=False, text=True, stdout=subprocess.PIPE)  # fmt: skip
    except (OSError, subprocess.CalledProcessError) as exc:
        parser.exit(2, f"Policy toolbox unavailable: {exc}\n")
    print(done.stdout)
    if args.output:
        args.output.write_text(done.stdout, encoding="utf-8", newline="\n")
    parser.exit(done.returncode)


if __name__ == "__main__":
    main()
