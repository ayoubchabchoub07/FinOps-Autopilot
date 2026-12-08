"""B15: fail-closed gates and the mocked PR / Change Set / approval workflow."""

import json
from pathlib import Path

import pytest

from agent import pricing
from agent.__main__ import recommend
from agent.proposals.fakes import SHA, FakeExecutor, FakeGitHub, FakePreview
from agent.proposals.gate import execution_denials, proposal_denials
from agent.proposals.workflow import Blocked, Workflow, build_change

ROOT = Path(__file__).resolve().parents[2]
CASES = json.loads((ROOT / "agent/policies/cases.json").read_text(encoding="utf-8"))
POLICY = json.loads((ROOT / "agent/policies/policy.json").read_text(encoding="utf-8"))
RESOURCES = {r["resource_id"]: r for r in json.loads(
    (ROOT / "agent/fixtures/demo_inventory.json").read_text(encoding="utf-8"))["resources"]}  # fmt: skip
ITEMS = {i["resource_id"]: i for i in recommend(list(RESOURCES.values()), pricing.load())}
APPROVER = "approver-demo"


@pytest.mark.parametrize("case", CASES["proposal"], ids=[c["name"] for c in CASES["proposal"]])
def test_proposal_gate_matches_shared_cases(case):
    assert sorted(proposal_denials(case["input"])) == case["expected_deny"]


@pytest.mark.parametrize("case", CASES["execution"], ids=[c["name"] for c in CASES["execution"]])
def test_execution_gate_matches_shared_cases(case):
    assert sorted(execution_denials(case["input"])) == case["expected_deny"]


def test_gates_fail_closed_on_empty_or_malformed_input():
    assert len(proposal_denials({})) >= 6
    assert len(execution_denials({})) >= 7
    assert execution_denials({"change_set": {"changes": "DROP"}})


def flow(preview=None, executor=None):
    github, preview, executor = FakeGitHub(), preview or FakePreview(), executor or FakeExecutor()
    return Workflow(POLICY, ROOT, github, preview, executor), github, preview, executor


def propose(workflow, resource_id="i-demo-dev-idle", requester="finops-agent"):
    return workflow.propose(ITEMS[resource_id], RESOURCES[resource_id], requester)


def approval(proposal, approver=APPROVER):
    return {"approved": True, "approver": approver, "change_set_arn": proposal.change_set["arn"]}


def test_full_cycle_on_the_authorised_demo_stack():
    workflow, github, preview, executor = flow()
    proposal = propose(workflow)
    assert proposal.policy_result == "allow" and proposal.proposal_status == "needs_review"
    pull_request = github.pull_requests[proposal.pull_request_url]
    assert list(pull_request["files"]) == ["infrastructure/parameters/demo-optimizable.dev.json"]
    changed = json.loads(next(iter(pull_request["files"].values())))
    assert changed["Parameters"] == {"Environment": "dev", "InstanceSize": "medium",
                                     "SubnetId": "REPLACE_WITH_APPROVED_SUBNET_ID"}  # fmt: skip
    assert "estimate, not realised" in pull_request["body"] and "Risk score" in pull_request["body"]
    assert not preview.created and not executor.executed, "opening a PR must not touch AWS"

    github.approve_and_merge(proposal.pull_request_url)
    summary = workflow.preview(proposal)
    assert summary == {"change_set_arn": proposal.change_set["arn"], "commit_sha": SHA,
                       "create": 0, "update": 1, "delete": 0, "replace": 0}  # fmt: skip
    assert not executor.executed, "a preview must not execute"

    assert workflow.execute(proposal, approval(proposal)) == {"status": "UPDATE_COMPLETE"}
    assert executor.executed == [proposal.change_set["arn"]]
    assert proposal.execution_status == "succeeded" and proposal.proposal_status == "executed"
    assert (
        workflow.verify(proposal, changed["Parameters"]) and proposal.proposal_status == "verified"
    )
    assert not workflow.verify(proposal, {**changed["Parameters"], "InstanceSize": "large"})


@pytest.mark.parametrize("resource_id", ["i-demo-prod-critical", "i-demo-unknown-env",
                                         "i-demo-no-metrics", "vol-demo-detached",
                                         "nat-demo-quiet", "demo-cluster/demo/api"])  # fmt: skip
def test_no_pull_request_for_anything_but_the_allowlisted_case(resource_id):
    workflow, github, preview, executor = flow()
    proposal = propose(workflow, resource_id)
    assert proposal.policy_result == "deny" and proposal.proposal_status == "blocked"
    assert proposal.denials and proposal.pull_request_url is None
    assert not github.pull_requests and not preview.created and not executor.executed
    with pytest.raises(Blocked):
        workflow.preview(proposal)
    with pytest.raises(Blocked):
        workflow.execute(proposal, {"approved": True, "approver": APPROVER, "change_set_arn": "x"})
    assert not executor.executed


def test_unauthorised_requester_cannot_open_a_pull_request():
    workflow, github, _, _ = flow()
    proposal = propose(workflow, requester="intruder")
    assert proposal.denials == ["unauthorized_requester"] and not github.pull_requests


def test_preview_requires_an_approved_merged_pull_request():
    workflow, _, preview, _ = flow()
    proposal = propose(workflow)
    with pytest.raises(Blocked) as error:
        workflow.preview(proposal)
    assert error.value.reasons == ["pr_not_approved"] and not preview.created


@pytest.mark.parametrize(("changes", "label"), [
    ([{"logical_id": "DemoInstance", "action": "Remove", "replacement": "False"}], "remove"),
    ([{"logical_id": "DemoInstance", "action": "Modify", "replacement": "True"}], "replace"),
    ([{"logical_id": "DemoInstance", "action": "Modify", "replacement": "False"},
      {"logical_id": "DataVolume", "action": "Remove", "replacement": "False"}], "extra"),
])  # fmt: skip
def test_unexpected_remove_or_replace_blocks_execution(changes, label):
    workflow, github, _, executor = flow(preview=FakePreview(changes))
    proposal = propose(workflow)
    github.approve_and_merge(proposal.pull_request_url)
    workflow.preview(proposal)
    with pytest.raises(Blocked) as error:
        workflow.execute(proposal, approval(proposal))
    assert "unexpected_remove_or_replace" in error.value.reasons, label
    assert not executor.executed and proposal.proposal_status == "blocked"


def prepared():
    workflow, github, _, executor = flow()
    proposal = propose(workflow)
    github.approve_and_merge(proposal.pull_request_url)
    workflow.preview(proposal)
    return workflow, github, executor, proposal


def test_only_the_authorised_approver_can_execute():
    workflow, _, executor, proposal = prepared()
    for approver, reason in (("random-user", "approver_not_authorized"),
                             ("finops-agent", "approver_is_author")):  # fmt: skip
        with pytest.raises(Blocked) as error:
            workflow.execute(proposal, approval(proposal, approver))
        assert reason in error.value.reasons
    with pytest.raises(Blocked):
        workflow.execute(proposal, {"approved": False, "approver": APPROVER,
                                    "change_set_arn": proposal.change_set["arn"]})  # fmt: skip
    with pytest.raises(Blocked):
        workflow.execute(proposal, {})
    assert not executor.executed


def test_change_of_commit_or_parameters_after_review_blocks():
    workflow, github, executor, proposal = prepared()
    github.pull_requests[proposal.pull_request_url]["merge_commit_sha"] = "a" * 40
    with pytest.raises(Blocked) as error:
        workflow.execute(proposal, approval(proposal))
    assert error.value.reasons == ["commit_mismatch"]
    workflow, github, executor, proposal = prepared()
    proposal.parameters_digest = "0" * 64
    with pytest.raises(Blocked) as error:
        workflow.execute(proposal, approval(proposal))
    assert error.value.reasons == ["parameters_changed"] and not executor.executed


def test_approval_of_one_change_set_does_not_cover_another():
    workflow, _, executor, proposal = prepared()
    stale = approval(proposal)
    proposal.change_set = {**proposal.change_set, "arn": proposal.change_set["arn"] + "-new"}
    with pytest.raises(Blocked) as error:
        workflow.execute(proposal, stale)
    assert error.value.reasons == ["changeset_not_approved"] and not executor.executed


def test_failed_execution_is_reported_not_marked_executed():
    workflow, github, _, executor = flow(executor=FakeExecutor("UPDATE_ROLLBACK_COMPLETE"))
    proposal = propose(workflow)
    github.approve_and_merge(proposal.pull_request_url)
    workflow.preview(proposal)
    workflow.execute(proposal, approval(proposal))
    assert proposal.execution_status == "failed" and proposal.proposal_status == "blocked"
    assert not workflow.verify(proposal, proposal.parameters)


def test_change_generator_only_edits_one_allowlisted_value(tmp_path):
    item = ITEMS["i-demo-dev-idle"]
    path, text, diff, parameters = build_change(item, POLICY, ROOT)
    added = [
        line for line in diff.splitlines() if line.startswith("+") and not line.startswith("+++")
    ]
    assert added == ['+    "InstanceSize": "medium",'] and parameters["InstanceSize"] == "medium"
    for change, reason in (({"parameter": "ImageId", "from": "x", "to": "medium"},
                            "change_not_allowlisted"),
                           ({"parameter": "InstanceSize", "from": "large", "to": "nano"},
                            "below_minimum_size"),
                           ({"parameter": "InstanceSize", "from": "xlarge", "to": "medium"},
                            "parameters_changed")):  # fmt: skip
        with pytest.raises(Blocked) as error:
            build_change({**item, "change": change}, POLICY, ROOT)
        assert error.value.reasons == [reason]
    with pytest.raises(Blocked):
        build_change({**item, "stack_id": "unknown-stack"}, POLICY, ROOT)


def test_preview_double_has_no_execute_capability():
    assert not hasattr(FakePreview(), "execute_change_set")
    assert not hasattr(FakeGitHub(), "execute_change_set")
