"""B14: four waste types, false positives, prod-critical, missing metrics and dry-run."""

import json
import subprocess
import sys
from decimal import Decimal
from pathlib import Path

import pytest

from agent import pricing, risk
from agent.__main__ import recommend
from agent.detection import detect

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "agent/fixtures/demo_inventory.json"


@pytest.fixture(scope="module")
def items():
    resources = json.loads(FIXTURE.read_text(encoding="utf-8"))["resources"]
    return {item["resource_id"]: item for item in recommend(resources, pricing.load())}


def test_four_waste_types_are_detected(items):
    assert {item["finding_type"] for item in items.values()} >= {
        "ec2_underutilized", "ebs_detached", "nat_gateway_low_traffic", "k8s_cpu_overrequested"}  # fmt: skip


def test_busy_instance_and_attached_volume_are_not_flagged(items):
    assert "i-demo-busy" not in items and "vol-demo-attached" not in items


def test_savings_follow_current_minus_proposed_in_one_currency(items):
    item = items["i-demo-dev-idle"]
    current, proposed = Decimal("0.1000") * 730, Decimal("0.0500") * 730
    assert Decimal(item["current_cost_estimate"]) == current
    assert Decimal(item["proposed_cost_estimate"]) == proposed
    assert Decimal(item["expected_monthly_savings"]) == current - proposed == Decimal("36.5")
    assert item["currency"] == "USD" and item["cost_basis"] == "unblended"
    assert "not realised" in item["evidence"]["savings_kind"]


def test_only_a_measured_dev_cloudformation_resource_is_proposal_eligible(items):
    eligible = [rid for rid, item in items.items() if item["proposal_eligible"]]
    assert eligible == ["i-demo-dev-idle"]
    assert items["i-demo-dev-idle"]["change"] == {"parameter": "InstanceSize", "from": "large",
                                                   "to": "medium"}  # fmt: skip


def test_prod_critical_resource_is_blocked_even_when_idle(items):
    item = items["i-demo-prod-critical"]
    assert item["proposal_status"] == "blocked" and not item["proposal_eligible"]
    assert "prod_critical_resource" in item["evidence"]["blocks"]
    assert "environment_prod" in item["risk_reasons"]


def test_unknown_environment_gets_no_auto_applicable_proposal(items):
    item = items["i-demo-unknown-env"]
    assert item["proposal_status"] == "blocked" and not item["proposal_eligible"]
    assert "unknown_environment" in item["evidence"]["blocks"]


def test_missing_metrics_raise_risk_and_cancel_the_action(items):
    item = items["i-demo-no-metrics"]
    assert item["finding_type"] == "ec2_utilization_unknown" and item["action"] == "review_only"
    assert "metrics_missing" in item["risk_reasons"] and item["change"] is None
    assert item["expected_monthly_savings"] is None


def test_detached_volume_is_never_a_deletion_proposal(items):
    item = items["vol-demo-detached"]
    assert item["action"] == "review_only" and item["proposal_status"] == "blocked"
    assert "ebs_deletion_forbidden_in_v1" in item["evidence"]["blocks"]
    assert item["proposed_cost_estimate"] is None and item["expected_monthly_savings"] is None
    assert Decimal(item["current_cost_estimate"]) == Decimal("20")


def test_kubernetes_estimate_is_labelled_as_allocation(items):
    item = items["demo-cluster/demo/api"]
    assert item["evidence"]["proposed_cpu_request_cores"] == "0.78"
    assert "not a billed AWS cost" in item["evidence"]["cost_kind"]
    assert Decimal(item["expected_monthly_savings"]) == (Decimal("4") - Decimal("0.78")) * 25


def test_risk_score_is_deterministic_bounded_and_explained():
    resources = json.loads(FIXTURE.read_text(encoding="utf-8"))["resources"]
    findings = detect(resources, pricing.load())
    first = [risk.assess(finding) for finding in findings]
    assert first == [risk.assess(finding) for finding in findings]
    assert all(0 <= a["risk_score"] <= 100 and a["risk_reasons"] for a in first)


def test_new_records_start_unapproved_and_unexecuted(items):
    for item in items.values():
        assert item["approval_status"] == "pending" and item["execution_status"] == "not_executed"
        assert item["pull_request_url"] is None and item["change_set_arn"] is None


def test_dry_run_cli_needs_no_aws_credentials(tmp_path):
    output = tmp_path / "out" / "recommendations.json"
    environment = {"PATH": "", "SYSTEMROOT": "C:\\Windows", "AWS_ACCESS_KEY_ID": "",
                   "AWS_SECRET_ACCESS_KEY": ""}  # fmt: skip
    result = subprocess.run([sys.executable, "-m", "agent", "--inventory", str(FIXTURE),
                             "--output", str(output)], cwd=ROOT, env=environment,
                            capture_output=True, text=True, check=False)  # fmt: skip
    assert result.returncode == 0, result.stderr
    payload = json.loads(output.read_text(encoding="utf-8"))
    assert payload["mode"] == "DRY_RUN" and payload["aws_calls"] == 0
    assert "boto3" not in sys.modules
