"""B07: API contract against a hand-computed fixture (see backend/tests/support.py)."""

from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app.main import create_app
from backend.tests.support import ADMIN, ANALYST_A, environment


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    with TestClient(create_app(environment(tmp_path_factory.mktemp("api")))) as test_client:
        yield test_client


def data(response):
    assert response.status_code == 200, response.text
    return response.json()["data"]


def amount(value):
    return Decimal(value)


def test_overview_matches_reference_values_and_never_fills_missing(client):
    body = data(client.get("/kpis/overview"))
    assert body["as_of"] == "2025-12-10"
    assert amount(body["mtd"]["cost_amount"]) == 168
    assert body["mtd"]["missing_count"] == 1 and body["mtd"]["actuals_complete"] is False
    assert body["open_anomalies"] == 2  # the event dated after as_of is not counted
    assert amount(body["next_30_days_forecast"]["total"]) == 30 * 17
    assert [row["service_name"] for row in body["top_services"]] == ["EC2", "S3"]
    assert amount(body["top_services"][0]["cost_amount"]) == 150


def test_end_of_month_is_mtd_plus_remaining_days_not_the_30_day_sum(client):
    body = data(client.get("/kpis/overview"))
    # A missing observation blocks the strict KPI; the estimate is exposed and labelled.
    assert body["forecast_eom"] is None
    assert body["forecast_reason"] == "actuals_incomplete_missing_observations"
    estimate = body["forecast_eom_incomplete_actuals"]
    assert amount(estimate["forecast_eom"]) == 168 + 21 * 17 == 525
    assert amount(estimate["forecast_eom"]) != amount(body["next_30_days_forecast"]["total"])
    assert amount(body["budget"]) == 500 and amount(estimate["budget_variance"]) == 25


def test_strict_end_of_month_when_actuals_are_complete(client):
    forecast = data(client.get("/forecast", params={"account": "acct-b"}))
    eom = forecast["end_of_month"]
    assert amount(eom["forecast_eom"]) == 10 * 5 + 21 * 5 == 155
    assert eom["budget"] is None, "a global budget is not comparable to one account"
    assert len(forecast["forecast"]) == 30 and forecast["cutoff"] == "2025-12-10"
    assert forecast["forecast"][0]["target_date"] == "2025-12-11"


def test_period_and_service_filters_change_total_and_details(client):
    november = {"start": "2025-11-01", "end": "2025-11-30"}
    total = data(client.get("/costs", params=november))
    assert amount(total["total"]["cost_amount"]) == 510 and total["row_count"] == 30
    ec2 = data(client.get("/costs", params={**november, "service": "EC2"}))
    assert amount(ec2["total"]["cost_amount"]) == 450
    assert all(amount(row["cost_amount"]) == 15 for row in ec2["rows"])
    one = data(client.get("/costs", params={**november, "service": "S3", "account": "acct-a",
                                            "group_by": "service"}))  # fmt: skip
    assert amount(one["total"]["cost_amount"]) == 60 and len(one["rows"]) == 1
    week = data(client.get("/costs", params={"start": "2025-11-01", "end": "2025-11-07"}))
    assert amount(week["total"]["cost_amount"]) == 7 * 17


def test_missing_day_is_reported_not_zeroed(client):
    body = data(client.get("/costs", params={"start": "2025-12-05", "end": "2025-12-05",
                                             "service": "S3"}))  # fmt: skip
    assert body["total"]["cost_amount"] is None and body["total"]["missing_count"] == 1


def test_pagination_is_stable(client):
    params = {"start": "2025-11-01", "end": "2025-11-30", "page_size": 10}
    pages = [data(client.get("/costs", params={**params, "page": n}))["rows"] for n in (1, 2, 3)]
    dates = [row["usage_date"] for page in pages for row in page]
    assert len(dates) == 30 == len(set(dates)) and dates == sorted(dates)


def test_empty_period_returns_no_invented_figure(client):
    body = data(client.get("/costs", params={"start": "2024-01-01", "end": "2024-01-31"}))
    assert body["rows"] == [] and body["total"]["cost_amount"] is None


def test_every_response_states_provenance(client):
    for path in ("/kpis/overview", "/forecast", "/anomalies", "/budgets", "/resources", "/meta"):
        provenance = client.get(path).json()["meta"]["provenance"]
        assert provenance["label"] == "SYNTHETIC/DEMO" and provenance["currency"] == "USD"
        assert provenance["cost_basis"] == "unblended" and provenance["curated_run_id"]


def test_anomalies_filters_and_dedup_count(client):
    body = data(client.get("/anomalies"))
    assert body["open_count"] == 2 and body["through"] == "2025-12-10"
    only = data(client.get("/anomalies", params={"service": "EC2", "account": "acct-b"}))
    assert [row["usage_date"] for row in only["rows"]] == ["2025-12-03"]
    later = data(client.get("/anomalies", params={"end": "2025-12-31"}))
    assert later["open_count"] == 3


def test_budgets_distinguish_realised_and_forecast_variance(client):
    rows = {row["period_month"]: row for row in data(client.get("/budgets"))["rows"]}
    assert rows["2025-11"]["budget_amount"] is None and rows["2025-11"]["month_complete"]
    december = rows["2025-12"]
    assert not december["month_complete"] and amount(december["budget_amount"]) == 500
    assert amount(december["forecast_eom"]) == 525
    assert amount(december["forecast_budget_variance"]) == 25
    assert december["actual_minus_budget"] is None


def test_resources_keep_k8s_allocation_separate(client):
    body = data(client.get("/resources"))
    assert (
        len(body["inventory"]) == 2 and body["k8s_usage"][0]["cost_basis"] == "allocated_estimate"
    )
    overview = data(client.get("/kpis/overview"))
    assert amount(overview["mtd"]["cost_amount"]) == 168, "k8s 3.125 must not be added"


def test_restricted_user_only_sees_granted_account(client):
    body = data(client.get("/kpis/overview", headers=ANALYST_A))
    assert amount(body["mtd"]["cost_amount"]) == 118 and body["budget"] is None
    assert data(client.get("/meta", headers=ANALYST_A))["accounts"] == ["acct-a"]
    denied = client.get("/costs", headers=ANALYST_A, params={
        "start": "2025-11-01", "end": "2025-11-30", "account": "acct-b"})  # fmt: skip
    assert denied.status_code == 403 and denied.json()["error"] == "unauthorized"
    events = data(client.get("/anomalies", headers=ANALYST_A))["rows"]
    assert {row["account_id"] for row in events} == {"acct-a"}
    inventory = data(client.get("/resources", headers=ANALYST_A))
    assert [row["account_id"] for row in inventory["inventory"]] == ["acct-a"]
    assert data(client.get("/kpis/overview", headers=ADMIN))["mtd"]["cost_amount"] is not None


def test_unknown_token_and_required_mode_are_refused(client, tmp_path):
    assert client.get("/meta", headers={"Authorization": "Bearer nope"}).status_code == 401
    strict = create_app(environment(tmp_path, FINOPS_AUTH_MODE="required"))
    with TestClient(strict) as strict_client:
        assert strict_client.get("/kpis/overview").status_code == 401
        assert strict_client.get("/kpis/overview", headers=ADMIN).status_code == 200
        assert strict_client.get("/health/live").status_code == 200


def test_authentication_is_required_unless_local_demo_is_chosen(tmp_path):
    env = environment(tmp_path)
    del env["FINOPS_AUTH_MODE"]
    with TestClient(create_app(env)) as default:
        assert default.get("/meta").status_code == 401
        assert default.get("/meta", headers=ADMIN).status_code == 200
        assert default.get("/docs").status_code == 404
        assert default.get("/openapi.json").status_code == 404
    with TestClient(create_app({})) as bare:
        assert bare.get("/kpis/overview").status_code == 401


@pytest.mark.parametrize("cloud", [{"FINOPS_MODE": "aws-demo"}, {"FINOPS_AWS_ENABLED": "true"}])
def test_local_demo_is_refused_outside_local_mode(tmp_path, cloud):
    with pytest.raises(ValueError, match="local-demo is only allowed"):
        create_app({**environment(tmp_path), **cloud})


def test_tokens_can_come_from_an_injected_secret(tmp_path):
    env = environment(tmp_path, FINOPS_AUTH_MODE="required", FINOPS_MODE="aws-demo")
    document = Path(env.pop("FINOPS_API_TOKENS_FILE")).read_text()
    with TestClient(create_app({**env, "FINOPS_API_TOKENS_JSON": document})) as hosted:
        assert hosted.get("/meta").status_code == 401
        assert hosted.get("/meta", headers=ADMIN).status_code == 200
        assert hosted.get("/meta", headers=ANALYST_A).json()["data"]["accounts"] == ["acct-a"]
    with pytest.raises(ValueError, match="not both"):
        create_app({**env, "FINOPS_API_TOKENS_FILE": "x", "FINOPS_API_TOKENS_JSON": document})


def test_invalid_input_is_rejected(client):
    assert client.get("/costs", params={"start": "x", "end": "2025-11-30"}).status_code == 422
    assert (
        client.get("/costs", params={"start": "2025-11-30", "end": "2025-11-01"}).status_code == 422
    )
    params = {"start": "2025-11-01", "end": "2025-11-30", "group_by": "resource_id; DROP"}
    assert client.get("/costs", params=params).status_code == 422


def test_pipeline_error_gives_503_and_no_figures():
    with TestClient(create_app({"FINOPS_AUTH_MODE": "local-demo"})) as bare:
        response = bare.get("/kpis/overview")
        assert response.status_code == 503
        assert response.json() == {"error": "data_unavailable",
                                   "reason": "curated_snapshot_not_configured"}  # fmt: skip
        assert bare.get("/health/data").status_code == 503
        assert bare.get("/health/ready").status_code == 200


def test_corrupt_snapshot_is_refused(tmp_path):
    env = environment(tmp_path)
    report = next((tmp_path / "curated-root" / "runs").glob("*/quality_report.json"))
    report.write_bytes(report.read_bytes() + b" ")
    with TestClient(create_app(env)) as broken:
        response = broken.get("/kpis/overview")
        assert (
            response.status_code == 503 and "curated_snapshot_invalid" in response.json()["reason"]
        )


def test_empty_dataset_and_no_anomalies(tmp_path):
    env = environment(tmp_path, with_costs=False, events=False, budget=None)
    with TestClient(create_app(env)) as empty:
        body = data(empty.get("/kpis/overview"))
        assert body["mtd"]["cost_amount"] is None and body["top_services"] == []
        assert body["forecast_eom"] is None and body["budget"] is None
        listing = data(empty.get("/anomalies"))
        assert listing["rows"] == [] and listing["open_count"] == 0


def test_savings_total_excludes_blocked_and_kubernetes_estimates(tmp_path):
    from pathlib import Path

    fixture = Path(__file__).resolve().parents[2] / "docs/evidence/B14-recommendations.json"
    env = environment(tmp_path, FINOPS_RECOMMENDATIONS_PATH=str(fixture))
    with TestClient(create_app(env)) as with_agent:
        body = data(with_agent.get("/resources"))
    assert len(body["recommendations"]) == 7
    # Only the dev instance counts: prod/unknown are blocked, Kubernetes is another cost basis.
    assert amount(body["potential_monthly_savings_estimate"]) == Decimal("36.5")
