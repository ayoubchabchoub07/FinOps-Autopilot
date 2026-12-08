"""Deterministic 0-100 risk score with reasons, plus absolute overrides that block proposals."""

from agent.detection import OptimizationFinding

WEIGHTS = {
    "environment_prod": 40,
    "environment_unknown": 30,
    "data_risk": 25,
    "metrics_missing": 20,
    "irreversible": 15,
    "not_managed_by_cloudformation": 10,
    "base_change": 10,
}


def assess(finding: OptimizationFinding) -> dict:
    """Return score, reasons, absolute blocks and whether a proposal may be generated."""
    resource = finding.resource
    environment = resource.get("environment")
    reasons = ["base_change"]
    if environment == "prod":
        reasons.append("environment_prod")
    elif environment not in {"dev", "test"}:
        reasons.append("environment_unknown")
    if finding.data_risk:
        reasons.append("data_risk")
    if finding.metrics_missing:
        reasons.append("metrics_missing")
    if not finding.reversible:
        reasons.append("irreversible")
    if not resource.get("cloudformation_stack_id"):
        reasons.append("not_managed_by_cloudformation")
    score = min(100, sum(WEIGHTS[reason] for reason in reasons))

    blocks = []
    if environment == "prod" and resource.get("critical"):
        blocks.append("prod_critical_resource")
    if environment not in {"dev", "test", "prod"}:
        blocks.append("unknown_environment")
    if finding.finding_type == "ebs_detached":
        blocks.append("ebs_deletion_forbidden_in_v1")
    if finding.action == "review_only":
        blocks.append("review_only_finding")
    # Auto-applicable means "a PR/Change Set may be prepared for human review" - never
    # "may be executed". Production and unknown resources are never eligible.
    eligible = (
        not blocks
        and finding.change is not None
        and environment in {"dev", "test"}
        and not finding.metrics_missing
        and bool(resource.get("cloudformation_stack_id"))
        and score < 50
    )
    if blocks and blocks != ["review_only_finding"]:
        status = "blocked"
    elif eligible:
        status = "new"
    else:
        status = "needs_review"
    return {"risk_score": score, "risk_reasons": reasons, "blocks": blocks,
            "proposal_eligible": eligible, "proposal_status": status}  # fmt: skip
