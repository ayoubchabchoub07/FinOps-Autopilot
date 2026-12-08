"""Write agent/policies/cases.json: shared policy cases with HAND-WRITTEN expected denials.

The Python gate and the Rego policy are both checked against this one file.
Run: python -m agent.policies.build_cases
"""

import copy
import json
from pathlib import Path

HERE = Path(__file__).parent
POLICY = json.loads((HERE / "policy.json").read_text(encoding="utf-8"))
SHA = "0123456789abcdef0123456789abcdef01234567"
ARN = "arn:aws:cloudformation:demo:000000000000:changeSet/demo/1"

PROPOSAL = {
    "resource": {"environment": "dev", "observation_days": 30,
                 "cloudformation_stack_id": "demo-stack-optimizable"},
    "finding": {"data_risk": False, "metrics_missing": False},
    "risk": {"score": 10},
    "change": {"parameter": "InstanceSize", "from": "large", "to": "medium"},
    "authorization": {"requested_by": "finops-agent"},
    "policy": POLICY,
}  # fmt: skip
EXECUTION = {
    "proposal_policy_result": "allow",
    "proposal": {"stack_id": "demo-stack-optimizable", "parameters_digest": "d" * 64,
                 "expected_logical_ids": ["DemoInstance"]},
    "pull_request": {"approved": True, "merge_commit_sha": SHA, "author": "finops-agent"},
    "change_set": {"arn": ARN, "stack_id": "demo-stack-optimizable", "commit_sha": SHA,
                   "parameters_digest": "d" * 64,
                   "changes": [{"logical_id": "DemoInstance", "action": "Modify",
                                "replacement": "False"}]},
    "approval": {"approved": True, "approver": "approver-demo", "change_set_arn": ARN},
    "policy": POLICY,
}  # fmt: skip

# (name, path to set, value or DELETE, expected denial codes)
DELETE = object()
PROPOSAL_CASES = [
    ("allowed dev downsize", None, None, []),
    ("production is never modified", ("resource", "environment"), "prod", ["prod_environment"]),
    ("unknown environment", ("resource", "environment"), None, ["unknown_environment"]),
    ("environment missing", ("resource", "environment"), DELETE, ["unknown_environment"]),
    ("data-bearing resource", ("finding", "data_risk"), True, ["data_risk"]),
    ("metrics missing", ("finding", "metrics_missing"), True, ["metrics_insufficient"]),
    ("window too short", ("resource", "observation_days"), 5, ["metrics_insufficient"]),
    ("window missing", ("resource", "observation_days"), DELETE, ["metrics_insufficient"]),
    ("stack not approved", ("resource", "cloudformation_stack_id"), "someone-elses-stack",
     ["unmanaged_stack"]),
    ("resource not in any stack", ("resource", "cloudformation_stack_id"), None,
     ["unmanaged_stack"]),
    ("risk score at limit", ("risk", "score"), 50, ["risk_too_high"]),
    ("risk score missing", ("risk", "score"), DELETE, ["risk_too_high"]),
    ("parameter outside allowlist", ("change", "parameter"), "ImageId",
     ["change_not_allowlisted"]),
    ("target size not allowed", ("change", "to"), "nano",
     ["below_minimum_size", "not_a_downsize"]),
    ("same size is not a downsize", ("change", "to"), "large", ["not_a_downsize"]),
    ("upsize is refused", ("change", "from"), "small", ["not_a_downsize"]),
    ("source size missing", ("change", "from"), DELETE, ["not_a_downsize"]),
    ("requester not authorised", ("authorization", "requested_by"), "intruder",
     ["unauthorized_requester"]),
    ("no change at all", ("change",), DELETE,
     ["change_not_allowlisted", "below_minimum_size", "not_a_downsize"]),
]  # fmt: skip
EXECUTION_CASES = [
    ("fully approved change set", None, None, []),
    ("proposal policy denied", ("proposal_policy_result",), "deny", ["policy_denied"]),
    ("pull request not approved", ("pull_request", "approved"), False, ["pr_not_approved"]),
    ("commit changed after review", ("change_set", "commit_sha"), "f" * 40, ["commit_mismatch"]),
    ("commit is a branch name", ("change_set", "commit_sha"), "main", ["commit_mismatch"]),
    ("parameters changed after review", ("change_set", "parameters_digest"), "e" * 64,
     ["parameters_changed"]),
    ("another stack", ("change_set", "stack_id"), "prod-stack", ["stack_mismatch"]),
    ("unexpected removal", ("change_set", "changes"),
     [{"logical_id": "DemoInstance", "action": "Remove", "replacement": "False"}],
     ["unexpected_remove_or_replace"]),
    ("unexpected replacement", ("change_set", "changes"),
     [{"logical_id": "DemoInstance", "action": "Modify", "replacement": "True"}],
     ["unexpected_remove_or_replace"]),
    ("conditional replacement", ("change_set", "changes"),
     [{"logical_id": "DemoInstance", "action": "Modify", "replacement": "Conditional"}],
     ["unexpected_remove_or_replace"]),
    ("extra resource touched", ("change_set", "changes"),
     [{"logical_id": "DemoInstance", "action": "Modify", "replacement": "False"},
      {"logical_id": "DataVolume", "action": "Modify", "replacement": "False"}],
     ["unexpected_remove_or_replace"]),
    ("empty change set", ("change_set", "changes"), [], ["unexpected_remove_or_replace"]),
    ("change list missing", ("change_set", "changes"), DELETE, ["unexpected_remove_or_replace"]),
    ("approval missing", ("approval",), {},
     ["changeset_not_approved", "approver_not_authorized"]),
    ("approval for another change set", ("approval", "change_set_arn"), ARN + "9",
     ["changeset_not_approved"]),
    ("approver not authorised", ("approval", "approver"), "random-user",
     ["approver_not_authorized"]),
    ("author approves own change", ("pull_request", "author"), "approver-demo",
     ["approver_is_author"]),
]  # fmt: skip


def mutate(base, path, value):
    case = copy.deepcopy(base)
    if path is None:
        return case
    node = case
    for key in path[:-1]:
        node = node[key]
    if value is DELETE:
        del node[path[-1]]
    else:
        node[path[-1]] = value
    return case


def build() -> dict:
    return {
        "proposal": [{"name": n, "input": mutate(PROPOSAL, p, v), "expected_deny": sorted(e)}
                     for n, p, v, e in PROPOSAL_CASES],
        "execution": [{"name": n, "input": mutate(EXECUTION, p, v), "expected_deny": sorted(e)}
                      for n, p, v, e in EXECUTION_CASES],
    }  # fmt: skip


if __name__ == "__main__":
    (HERE / "cases.json").write_text(json.dumps(build(), indent=1) + "\n", encoding="utf-8",
                                     newline="\n")  # fmt: skip
    print("wrote agent/policies/cases.json")
