"""Runs INSIDE the policy toolbox container (see scripts/policy.py). No AWS access.

1. cfn-lint on every template.
2. cfn-guard: every real template must PASS; every unsafe fixture must FAIL its rule.
3. OPA: the Rego policy must give exactly the hand-written denials of cases.json,
   i.e. the same decisions as the Python gate tested on the host.
"""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

ROOT = Path("/workspace")
TEMPLATES = sorted((ROOT / "infrastructure/cloudformation").glob("*.yaml"))
RULES = ROOT / "infrastructure/guard/security.guard"
REGO = ROOT / "agent/policies/opa/finops.rego"


def run(command, **kwargs):
    return subprocess.run(command, capture_output=True, text=True, check=False, **kwargs)


def versions() -> dict:
    return {
        "cfn-lint": run(["cfn-lint", "--version"]).stdout.strip(),
        "cfn-guard": run(["cfn-guard", "--version"]).stdout.strip(),
        "opa": run(["opa", "version"]).stdout.splitlines()[0],
    }


def guard(path: Path) -> tuple[bool, str]:
    done = run(["cfn-guard", "validate", "--rules", str(RULES), "--data", str(path),
                "--show-summary", "all", "--type", "CFNTemplate"])  # fmt: skip
    return done.returncode == 0, done.stdout + done.stderr


def main() -> int:
    results = {"versions": versions(), "cfn_lint": {}, "guard_templates": {},
               "guard_negative": {}, "opa": {}}  # fmt: skip
    failures = []

    for template in TEMPLATES:
        done = run(["cfn-lint", str(template)])
        results["cfn_lint"][template.name] = "PASS" if done.returncode == 0 else done.stdout
        if done.returncode:
            failures.append(f"cfn-lint {template.name}")
        passed, output = guard(template)
        results["guard_templates"][template.name] = "PASS" if passed else output[-1500:]
        if not passed:
            failures.append(f"cfn-guard {template.name}")

    cases = yaml.safe_load((ROOT / "infrastructure/guard/tests/negative.yaml").read_text())
    with tempfile.TemporaryDirectory() as directory:
        for index, case in enumerate(cases["cases"]):
            path = Path(directory) / f"case-{index}.yaml"
            path.write_text(yaml.safe_dump(case["template"]))
            passed, output = guard(path)
            rule = case["expect_fail"]
            rejected = not passed and any(
                rule in line and "FAIL" in line for line in output.splitlines()
            )
            results["guard_negative"][case["name"]] = (
                f"FAIL as expected ({rule})" if rejected else "NOT REJECTED: " + output[-800:]
            )
            if not rejected:
                failures.append(f"guard negative: {case['name']}")

        shared = json.loads((ROOT / "agent/policies/cases.json").read_text())
        for kind in ("proposal", "execution"):
            for case in shared[kind]:
                path = Path(directory) / "input.json"
                path.write_text(json.dumps(case["input"]))
                done = run(["opa", "eval", "--format", "json", "--data", str(REGO), "--input",
                            str(path), f"data.finops.{kind}"])  # fmt: skip
                try:
                    value = json.loads(done.stdout)["result"][0]["expressions"][0]["value"]
                    denied, allowed = sorted(value["deny"]), value["allow"]
                except (KeyError, IndexError, ValueError):
                    denied, allowed = ["<opa error: " + done.stderr[-300:] + ">"], None
                same = denied == case["expected_deny"] and allowed == (not case["expected_deny"])
                results["opa"][f"{kind}: {case['name']}"] = "PASS" if same else {
                    "expected": case["expected_deny"], "rego": denied, "allow": allowed}  # fmt: skip
                if not same:
                    failures.append(f"opa {kind}: {case['name']}")

    results["summary"] = {
        "templates": len(TEMPLATES),
        "guard_negative_cases": len(results["guard_negative"]),
        "opa_cases": len(results["opa"]),
        "failures": failures,
        "status": "FAIL" if failures else "PASS",
    }
    print(json.dumps(results, indent=2))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
