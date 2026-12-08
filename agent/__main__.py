"""Dry-run recommendation engine: reads a local inventory file, writes recommendations.

No AWS SDK, credential or write permission is used. Usage:
  python -m agent --inventory agent/fixtures/demo_inventory.json \
      --output .local/agent-output/recommendations.json
"""

import argparse
import hashlib
import json
from pathlib import Path

from agent import AGENT_VERSION, pricing, risk
from agent.detection import detect
from data.contracts import validate_record

STATUSES = {"new", "needs_review", "blocked", "approved", "executed", "verified", "rejected"}


def _text(value):
    return None if value is None else format(value, "f")


def recommend(resources: list[dict], prices: dict) -> list[dict]:
    items = []
    for finding in detect(resources, prices):
        resource, assessment = finding.resource, risk.assess(finding)
        identity = [resource["resource_id"], finding.finding_type, AGENT_VERSION]
        record = {
            "recommendation_id": hashlib.sha256(json.dumps(identity).encode()).hexdigest()[:32],
            "resource_id": resource["resource_id"],
            "resource_type": resource["resource_type"],
            "finding_type": finding.finding_type,
            "evidence": {**finding.evidence, "uncertainties": finding.uncertainties,
                         "price_assumptions": prices["label"], "blocks": assessment["blocks"],
                         "savings_kind": "predicted estimate, not realised"},
            "current_cost_estimate": _text(finding.estimate["current_cost_estimate"]),
            "proposed_cost_estimate": _text(finding.estimate["proposed_cost_estimate"]),
            "expected_monthly_savings": _text(finding.estimate["expected_monthly_savings"]),
            "risk_score": str(assessment["risk_score"]),
            "risk_reasons": assessment["risk_reasons"],
            "policy_result": "not_evaluated",
            "proposal_status": assessment["proposal_status"],
            "stack_id": resource.get("cloudformation_stack_id"),
            "pull_request_url": None,
            "change_set_arn": None,
            "approval_status": "pending",
            "execution_status": "not_executed",
            "currency": prices["currency"],
            "cost_basis": prices["cost_basis"],
        }  # fmt: skip
        validate_record("optimization_recommendations", record)
        if record["proposal_status"] not in STATUSES:
            raise ValueError("unknown proposal status")
        # Extension fields used by the API/UI and by the B15 proposal gate.
        items.append({**record, "account_id": resource.get("account_id"),
                      "environment": resource.get("environment"), "action": finding.action,
                      "proposal_eligible": assessment["proposal_eligible"],
                      "change": finding.change})  # fmt: skip
    return items


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inventory", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--prices", type=Path, default=pricing.DEFAULT)
    args = parser.parse_args()
    try:
        resources = json.loads(args.inventory.read_text(encoding="utf-8"))["resources"]
        items = recommend(resources, pricing.load(args.prices))
    except (OSError, KeyError, ValueError) as exc:
        parser.exit(2, f"Agent dry-run refused: {exc}\n")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    payload = {"mode": "DRY_RUN", "label": "SYNTHETIC/DEMO", "agent_version": AGENT_VERSION,
               "aws_calls": 0, "recommendations": items}  # fmt: skip
    args.output.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
    print(json.dumps({"mode": "DRY_RUN", "recommendations": len(items),
                      "by_status": {s: sum(1 for i in items if i["proposal_status"] == s)
                                    for s in sorted({i["proposal_status"] for i in items})}}))  # fmt: skip


if __name__ == "__main__":
    main()
