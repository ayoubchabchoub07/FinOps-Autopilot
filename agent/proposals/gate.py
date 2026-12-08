"""Fail-closed gates of the semi-automatic workflow (same reason codes as finops.rego).

`proposal_denials` decides whether a pull request may be prepared.
`execution_denials` decides whether one reviewed Change Set may be executed.
Any missing or malformed field counts as a denial: nothing is assumed.
"""

import re

SHA = re.compile(r"^[0-9a-f]{40}$")


def _get(data, *path):
    for key in path:
        if not isinstance(data, dict) or key not in data:
            return None
        data = data[key]
    return data


def proposal_denials(payload: dict) -> set[str]:
    deny = set()
    environment = _get(payload, "resource", "environment")
    policy = _get(payload, "policy") or {}
    if environment == "prod":
        deny.add("prod_environment")
    if environment not in {"dev", "test", "prod"}:
        deny.add("unknown_environment")
    if _get(payload, "finding", "data_risk") is True:
        deny.add("data_risk")
    days = _get(payload, "resource", "observation_days")
    if _get(payload, "finding", "metrics_missing") is True or not (
        isinstance(days, (int, float)) and not isinstance(days, bool) and days >= 14
    ):
        deny.add("metrics_insufficient")
    stack = _get(payload, "resource", "cloudformation_stack_id")
    if stack is None or stack not in (policy.get("approved_stacks") or []):
        deny.add("unmanaged_stack")
    score, limit = _get(payload, "risk", "score"), policy.get("max_risk_score")
    if not (isinstance(score, (int, float)) and isinstance(limit, (int, float)) and score < limit):
        deny.add("risk_too_high")
    if _get(payload, "change", "parameter") not in (policy.get("allowed_parameters") or []):
        deny.add("change_not_allowlisted")
    if _get(payload, "change", "to") not in (policy.get("allowed_instance_types") or []):
        deny.add("below_minimum_size")
    order = policy.get("size_order") or []
    source, target = _get(payload, "change", "from"), _get(payload, "change", "to")
    if source not in order or target not in order or order.index(target) >= order.index(source):
        deny.add("not_a_downsize")
    requester = _get(payload, "authorization", "requested_by")
    if requester is None or requester not in (policy.get("proposers") or []):
        deny.add("unauthorized_requester")
    return deny


def execution_denials(payload: dict) -> set[str]:
    deny = set()
    change_set = _get(payload, "change_set") or {}
    proposal = _get(payload, "proposal") or {}
    pull_request = _get(payload, "pull_request") or {}
    approval = _get(payload, "approval") or {}
    policy = _get(payload, "policy") or {}
    if payload.get("proposal_policy_result") != "allow":
        deny.add("policy_denied")
    if pull_request.get("approved") is not True:
        deny.add("pr_not_approved")
    sha = change_set.get("commit_sha")
    if (
        not isinstance(sha, str)
        or not SHA.fullmatch(sha)
        or sha != pull_request.get("merge_commit_sha")
    ):
        deny.add("commit_mismatch")
    if change_set.get("stack_id") is None or change_set.get("stack_id") != proposal.get("stack_id"):
        deny.add("stack_mismatch")
    digest = change_set.get("parameters_digest")
    if digest is None or digest != proposal.get("parameters_digest"):
        deny.add("parameters_changed")
    changes = change_set.get("changes")
    expected = proposal.get("expected_logical_ids") or []
    if (
        not isinstance(changes, list)
        or not changes
        or any(
            not isinstance(change, dict)
            or change.get("action") != "Modify"
            or change.get("replacement") != "False"
            or change.get("logical_id") not in expected
            for change in changes
        )
    ):
        deny.add("unexpected_remove_or_replace")
    if (
        approval.get("approved") is not True
        or approval.get("change_set_arn") is None
        or (approval.get("change_set_arn") != change_set.get("arn"))
    ):
        deny.add("changeset_not_approved")
    approver = approval.get("approver")
    if approver is None or approver not in (policy.get("approvers") or []):
        deny.add("approver_not_authorized")
    if approver is not None and approver == pull_request.get("author"):
        deny.add("approver_is_author")
    return deny
