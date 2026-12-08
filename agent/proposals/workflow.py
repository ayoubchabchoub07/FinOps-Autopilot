"""Recommendation -> policies -> pull request -> Change Set preview -> human approvals.

Nothing here can change AWS on its own:
  * the only change it can write is ONE allowlisted parameter value in a parameter file;
  * three separate clients stand for three separate roles (PR, preview, execute);
  * `execute` refuses unless every fail-closed condition of the gate holds. It trusts
    nothing it remembers: the proposal gate is evaluated again with the current policy,
    the Change Set is read again, and the approval comes from a separate trusted record,
    never from the caller.
The clients are interfaces. The repository ships test doubles only (agent/proposals/fakes.py);
real GitHub/CloudFormation clients require gate G08 and are not implemented.
"""

import difflib
import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from agent.proposals.gate import execution_denials, proposal_denials


class PullRequestClient(Protocol):
    def open_pull_request(
        self, branch: str, files: dict[str, str], title: str, body: str
    ) -> str: ...
    def get_pull_request(self, url: str) -> dict: ...


class PreviewClient(Protocol):
    def create_change_set(self, stack_id: str, template_path: str, parameters: dict,
                          commit_sha: str) -> dict: ...  # fmt: skip


class ExecuteClient(Protocol):
    def describe_change_set(self, change_set_arn: str) -> dict: ...
    def execute_change_set(self, change_set_arn: str) -> dict: ...


class ApprovalClient(Protocol):
    """Who approved which Change Set, as recorded by a system the agent cannot write to
    (for example the reviewers of a protected GitHub environment)."""

    def get_approval(self, change_set_arn: str) -> dict: ...


class Blocked(Exception):
    def __init__(self, reasons):
        super().__init__(", ".join(sorted(reasons)))
        self.reasons = sorted(reasons)


@dataclass
class Proposal:
    recommendation_id: str
    resource_id: str
    stack_id: str
    change: dict
    parameters: dict
    parameters_digest: str
    expected_logical_ids: list[str]
    policy_result: str = "not_evaluated"
    denials: list[str] = field(default_factory=list)
    proposal_status: str = "new"
    pull_request_url: str | None = None
    change_set: dict | None = None
    approval_status: str = "pending"
    execution_status: str = "not_executed"
    history: list[str] = field(default_factory=list)
    gate_input: dict | None = None


def digest(parameters: dict) -> str:
    return hashlib.sha256(json.dumps(parameters, sort_keys=True).encode()).hexdigest()


def build_change(recommendation: dict, policy: dict, root: Path) -> tuple[str, str, str, dict]:
    """Return (path, new file text, unified diff, new parameters) for one allowlisted change.

    The file is produced from the current parameter file by replacing a single value; the
    function never emits template YAML and never takes text from a language model.
    """
    change, stack = recommendation.get("change") or {}, recommendation.get("stack_id")
    relative = (policy.get("parameter_files") or {}).get(stack)
    if not relative:
        raise Blocked({"unmanaged_stack"})
    if change.get("parameter") not in policy["allowed_parameters"]:
        raise Blocked({"change_not_allowlisted"})
    if change.get("to") not in policy["allowed_instance_types"]:
        raise Blocked({"below_minimum_size"})
    current_text = (root / relative).read_text(encoding="utf-8")
    document = json.loads(current_text)
    if document["StackName"] != stack:
        raise Blocked({"unmanaged_stack"})
    if document["Parameters"].get(change["parameter"]) != change.get("from"):
        # The file no longer matches what the finding was computed on.
        raise Blocked({"parameters_changed"})
    document["Parameters"][change["parameter"]] = change["to"]
    new_text = json.dumps(document, indent=2) + "\n"
    diff = "".join(difflib.unified_diff(current_text.splitlines(True), new_text.splitlines(True),
                                        f"a/{relative}", f"b/{relative}"))  # fmt: skip
    return relative, new_text, diff, document["Parameters"]


class Workflow:
    def __init__(self, policy: dict, root: Path, pull_requests: PullRequestClient,
                 preview: PreviewClient, executor: ExecuteClient, approvals: ApprovalClient,
                 template_checks):  # fmt: skip
        """`template_checks()` returns the list of failed template/policy checks (cfn-lint,
        cfn-guard, OPA); see agent.proposals.checks. No pull request is opened if any fails."""
        self.policy, self.root = policy, root
        self.pull_requests, self.preview_client, self.executor = pull_requests, preview, executor
        self.approvals, self.template_checks = approvals, template_checks

    def propose(self, recommendation: dict, resource: dict, requested_by: str) -> Proposal:
        """Evaluate policies; open a PR only when nothing denies. Never touches AWS."""
        change = recommendation.get("change") or {}
        payload = {
            "resource": resource,
            "finding": {"data_risk": "data_risk" in recommendation["risk_reasons"],
                        "metrics_missing": "metrics_missing" in recommendation["risk_reasons"]},
            "risk": {"score": float(recommendation["risk_score"])},
            "change": change,
            "authorization": {"requested_by": requested_by},
            "policy": self.policy,
        }  # fmt: skip
        denials = proposal_denials(payload)
        # The finding and the inventory entry must describe the same resource and stack,
        # and the policy must name the one logical resource this change may touch.
        stack, resource_id = recommendation.get("stack_id"), recommendation.get("resource_id")
        if resource_id != resource.get("resource_id") or stack != resource.get(
            "cloudformation_stack_id"
        ):
            denials.add("resource_mismatch")
        logical_id = ((self.policy.get("stack_resources") or {}).get(stack) or {}).get(resource_id)
        if not logical_id:
            denials.add("unmanaged_stack")
        proposal = Proposal(recommendation["recommendation_id"], recommendation["resource_id"],
                            stack or "", change, {}, "",
                            [logical_id] if logical_id else [])  # fmt: skip
        proposal.gate_input = {key: value for key, value in payload.items() if key != "policy"}
        if not denials:
            failed = self.template_checks()
            if failed:
                denials.add("template_checks_failed")
                proposal.history.append("template checks failed: " + ", ".join(failed))
        if not denials:
            try:
                path, text, diff, parameters = build_change(recommendation, self.policy, self.root)
            except Blocked as exc:
                denials = set(exc.reasons)
        if denials:
            proposal.policy_result, proposal.proposal_status = "deny", "blocked"
            proposal.denials = sorted(denials)
            proposal.history.append("blocked: " + ", ".join(proposal.denials))
            return proposal
        proposal.policy_result = "allow"
        proposal.parameters, proposal.parameters_digest = parameters, digest(parameters)
        body = "\n".join([
            f"Recommendation `{proposal.recommendation_id}` on `{proposal.resource_id}` "
            f"({recommendation['finding_type']}).",
            f"Change: `{change['parameter']}` {change['from']} -> {change['to']} "
            f"(stack `{proposal.stack_id}`).",
            f"Estimated monthly saving: {recommendation['expected_monthly_savings']} "
            f"{recommendation['currency']} (estimate, not realised).",
            f"Risk score: {recommendation['risk_score']}/100 - "
            f"{', '.join(recommendation['risk_reasons'])}.",
            "Policies: proposal gate ALLOW. Merging this PR does NOT deploy anything: a "
            "Change Set must then be created, reviewed and approved by a different person.",
            "Evidence:", "```json", json.dumps(recommendation["evidence"], indent=2), "```",
            "Diff:", "```diff", diff, "```",
        ])  # fmt: skip
        proposal.pull_request_url = self.pull_requests.open_pull_request(
            f"finops-agent/{proposal.recommendation_id[:12]}", {path: text},
            f"finops-agent: {change['parameter']} {change['from']} -> {change['to']} on "
            f"{proposal.stack_id}", body)  # fmt: skip
        proposal.proposal_status = "needs_review"
        proposal.history.append("pull request opened")
        return proposal

    def preview(self, proposal: Proposal) -> dict:
        """After the PR is approved and merged: create a Change Set bound to that commit."""
        if proposal.policy_result != "allow" or not proposal.pull_request_url:
            raise Blocked({"policy_denied"})
        pull_request = self.pull_requests.get_pull_request(proposal.pull_request_url)
        if pull_request.get("approved") is not True or not pull_request.get("merge_commit_sha"):
            raise Blocked({"pr_not_approved"})
        proposal.change_set = self.preview_client.create_change_set(
            proposal.stack_id, "infrastructure/cloudformation/demo-optimizable.yaml",
            proposal.parameters, pull_request["merge_commit_sha"])  # fmt: skip
        actions = [change["action"] for change in proposal.change_set["changes"]]
        summary = {"change_set_arn": proposal.change_set["arn"],
                   "commit_sha": proposal.change_set["commit_sha"],
                   "create": actions.count("Add"), "update": actions.count("Modify"),
                   "delete": actions.count("Remove"),
                   "replace": sum(1 for c in proposal.change_set["changes"]
                                  if c["replacement"] != "False")}  # fmt: skip
        proposal.history.append("change set created: " + json.dumps(summary, sort_keys=True))
        return summary

    def execute(self, proposal: Proposal) -> dict:
        """Run the Change Set only if every gate condition holds now; otherwise raise Blocked.

        Re-evaluated at this moment: the proposal gate (current policy), the pull request,
        the Change Set as CloudFormation reports it, and the approval record.
        """
        arn = (proposal.change_set or {}).get("arn")
        current = self.executor.describe_change_set(arn) if arn else {}
        approval = self.approvals.get_approval(arn) if arn else {}
        still_allowed = (
            proposal.policy_result == "allow"
            and proposal.gate_input is not None
            and not proposal_denials({**proposal.gate_input, "policy": self.policy})
        )
        payload = {
            "proposal_policy_result": "allow" if still_allowed else "deny",
            "proposal": {"stack_id": proposal.stack_id,
                         "parameters_digest": proposal.parameters_digest,
                         "expected_logical_ids": proposal.expected_logical_ids},
            "pull_request": self.pull_requests.get_pull_request(proposal.pull_request_url)
            if proposal.pull_request_url else {},
            "change_set": current,
            "approval": approval,
            "policy": self.policy,
        }  # fmt: skip
        denials = execution_denials(payload)
        if denials:
            proposal.proposal_status = "blocked"
            proposal.history.append("execution blocked: " + ", ".join(sorted(denials)))
            raise Blocked(denials)
        proposal.approval_status, proposal.proposal_status = "approved", "approved"
        proposal.execution_status = "running"
        result = self.executor.execute_change_set(arn)
        succeeded = result.get("status") == "UPDATE_COMPLETE"
        proposal.execution_status = "succeeded" if succeeded else "failed"
        proposal.proposal_status = "executed" if succeeded else "blocked"
        proposal.history.append(f"execution {proposal.execution_status}")
        return result

    def verify(self, proposal: Proposal, observed_parameters: dict) -> bool:
        """Post-change check: the stack must report exactly the reviewed parameters."""
        matches = (proposal.execution_status == "succeeded"
                   and digest(observed_parameters) == proposal.parameters_digest)  # fmt: skip
        proposal.proposal_status = "verified" if matches else proposal.proposal_status
        proposal.history.append("verified" if matches else "verification failed: roll back")
        return matches
