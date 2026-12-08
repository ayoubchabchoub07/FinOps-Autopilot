"""Template and policy checks run before a pull request is opened (cfn-lint, cfn-guard, OPA).

`policy_toolbox()` runs scripts/policy.py, i.e. the same container as CI: no network at
run time, read-only repository, no AWS credentials. It returns the failed checks; an
unavailable toolbox counts as a failure, so the proposal is refused rather than unchecked.
"""

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def policy_toolbox(root: Path = ROOT) -> list[str]:
    done = subprocess.run([sys.executable, str(root / "scripts/policy.py")], cwd=root,
                          capture_output=True, text=True, check=False)  # fmt: skip
    try:
        start = done.stdout.index("{")
        summary = json.loads(done.stdout[start:])["summary"]
    except (ValueError, KeyError):
        return ["policy_toolbox_unavailable"]
    if done.returncode or summary["status"] != "PASS":
        return summary["failures"] or ["policy_toolbox_failed"]
    return []
