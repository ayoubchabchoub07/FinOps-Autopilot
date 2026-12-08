"""Business expectations are hand calculated; no forecasting model is implemented."""

from datetime import date
from decimal import Decimal

import duckdb
import pytest


def api():
    from data.analytics import kpis

    return kpis


@pytest.fixture
def conn():
    with duckdb.connect() as connection:
        connection.execute("""
            CREATE TABLE daily_cost_by_service (
              usage_date DATE, data_source VARCHAR, adapter VARCHAR, role VARCHAR,
              currency VARCHAR, cost_basis VARCHAR, account_id VARCHAR, region VARCHAR,
              service_name VARCHAR, cost_amount DECIMAL(38,12), observed_count BIGINT,
              missing_count BIGINT, last_ingested_at TIMESTAMP);
            INSERT INTO daily_cost_by_service VALUES
              ('2025-01-01','synthetic','synthetic','fixture','USD','unblended','a',NULL,'EC2',10,1,0,'2025-02-01'),
              ('2025-01-01','synthetic','synthetic','fixture','USD','unblended','b',NULL,'S3',-2,1,0,'2025-02-01'),
              ('2025-01-02','synthetic','synthetic','fixture','USD','unblended','a',NULL,'EC2',0,1,0,'2025-02-01'),
              ('2025-01-04','synthetic','synthetic','fixture','USD','unblended','a',NULL,'EC2',NULL,0,1,'2025-02-01'),
              ('2025-01-01','synthetic','synthetic','holdout','USD','unblended','a',NULL,'EC2',500,1,0,'2025-02-01'),
              ('2025-01-01','public','public','fixture','USD','billed','a',NULL,'EC2',900,1,0,'2025-02-01');
            CREATE TABLE daily_k8s_usage AS SELECT 999::DECIMAL(38,12) AS allocated_cost_amount;
        """)
        yield connection


def scope(**changes):
    values = dict(
        data_source="synthetic",
        adapter="synthetic",
        role="fixture",
        currency="USD",
        cost_basis="unblended",
    )
    return api().Scope(**(values | changes))


def test_spend_excludes_k8s_other_sources_and_holdout(conn):
    result = api().spend(conn, scope(), "2025-01-01", "2025-01-31")
    assert result["cost_amount"] == Decimal("8")
    assert result["last_observed_date"] == date(2025, 1, 2)
    assert result["missing_count"] == 1
    assert api().spend(conn, scope(), "2025-03-01", "2025-03-31")["cost_amount"] is None
    top = api().top_services(conn, scope(), "2025-01-01", "2025-01-31")
    assert [(r["service_name"], r["cost_amount"]) for r in top] == [
        ("EC2", Decimal("10")),
        ("S3", Decimal("-2")),
    ]


def test_scope_and_dates_are_validated_and_values_parameterized(conn):
    with pytest.raises(ValueError):
        scope(cost_basis="allocated_estimate")
    with pytest.raises(ValueError):
        scope(data_source="*")
    with pytest.raises(ValueError):
        api().spend(conn, scope(), "2025-02-01", "2025-01-01")
    assert (
        api().spend(
            conn, scope(scope_type="service", scope_id="EC2' OR 1=1 --"), "2025-01-01", "2025-01-31"
        )["cost_amount"]
        is None
    )


def budget(**changes):
    return (
        dict(
            period_month="2025-01",
            scope_type="global",
            scope_id="*",
            budget_amount="50",
            currency="USD",
            owner="demo",
            source="synthetic fixture",
            effective_at="2025-01-01T00:00:00Z",
            data_source="synthetic",
            adapter="synthetic",
            role="fixture",
            cost_basis="unblended",
        )
        | changes
    )


def test_budget_latest_effective_exact_scope_and_no_default():
    api_ = api()
    rows = [
        budget(),
        budget(budget_amount="60", effective_at="2025-01-02T00:00:00Z"),
        budget(budget_amount="700", effective_at="2025-02-01T00:00:00Z"),
        budget(budget_amount="999", cost_basis="billed"),
    ]
    validated = api_.validate_budgets(rows)
    assert api_.budget_amount(validated, scope(), "2025-01-03") == Decimal("60")
    assert (
        api_.budget_amount(validated, scope(scope_type="account", scope_id="a"), "2025-01-03")
        is None
    )
    assert api_.budget_amount([], scope(), "2025-01-03") is None
    for bad in (
        [budget(), budget()],
        [budget(budget_amount="-1")],
        [budget(cost_basis="allocated_estimate")],
    ):
        with pytest.raises(ValueError):
            api_.validate_budgets(bad)


@pytest.mark.parametrize("bad", [{}, "", [None], ["invalid"]])
def test_malformed_budget_configuration_is_rejected(bad):
    with pytest.raises(ValueError):
        api().validate_budgets(bad)


def test_eom_uses_remaining_month_and_refuses_incomplete_forecast():
    # A scoped daily forecast series at this layer, explicitly supplied by caller.
    predicted = [
        {"target_date": "2025-01-31", "predicted_cost": "3"},
        {"target_date": "2025-02-01", "predicted_cost": "1000"},
    ]
    result = api().forecast_eom(Decimal("10"), "2025-01-30", predicted, budget=Decimal("12"))
    assert result == {"forecast_eom": Decimal("13"), "budget_variance": Decimal("1")}
    assert api().forecast_eom(Decimal("10"), "2025-01-29", predicted)["forecast_eom"] is None
    assert (
        api().forecast_eom(Decimal("10"), "2025-01-30", predicted, actuals_complete=False)[
            "forecast_eom"
        ]
        is None
    )
    assert api().forecast_eom(Decimal("10"), "2025-01-31", [])["forecast_eom"] == 10
    assert api().forecast_eom(None, "2025-01-30", predicted)["forecast_eom"] is None
    with pytest.raises(ValueError):
        api().forecast_eom(Decimal("10"), "2025-01-30", predicted + predicted)


def test_eom_empty_month_returns_na_instead_of_raising():
    assert api().forecast_eom(None, None, []) == {"forecast_eom": None, "budget_variance": None}


def test_remaining_kpis_distinct_open_events_na_and_estimated_savings():
    assert (
        api().anomaly_count(
            [
                {"event_id": "a", "status": "open"},
                {"event_id": "a", "status": "open"},
                {"event_id": "b", "status": "resolved"},
            ]
        )
        == 1
    )
    assert api().cpu_request_utilization("1", "2") == Decimal("0.5")
    assert api().cpu_request_utilization("1", "0") is None
    assert api().cpu_request_utilization(None, "2") is None
    assert api().potential_savings("100", "80") == Decimal("20")
    assert api().potential_savings("100", "120") == Decimal("-20")
    assert api().potential_savings(None, "80") is None


def test_mtd_reports_missing_days_without_imputation(conn):
    result = api().mtd(conn, scope(), "2025-01-04")
    assert result["cost_amount"] == 8
    assert result["last_observed_date"] == date(2025, 1, 2)
    assert result["absent_dates"] == [date(2025, 1, 3)]
    assert result["coverage_complete_through_as_of"] is False
    assert result["actuals_complete"] is True
    assert api().mtd(conn, scope(), "2025-01-02")["actuals_complete"] is True


def test_trailing_unbilled_dates_do_not_block_eom_but_internal_gaps_do(conn):
    result = api().mtd(conn, scope(), "2025-01-03")
    assert result["actuals_complete"] is True
    assert result["coverage_complete_through_as_of"] is False
    conn.execute(
        "INSERT INTO daily_cost_by_service VALUES ('2025-01-05','synthetic','synthetic',"
        "'fixture','USD','unblended','a',NULL,'EC2',4,1,0,'2025-02-01')"
    )
    result = api().mtd(conn, scope(), "2025-01-05")
    assert result["actuals_complete"] is False


def test_budget_kpi_reads_typed_catalogue_rows(conn):
    conn.execute("""CREATE TABLE finops_budgets (
        period_month VARCHAR, scope_type VARCHAR, scope_id VARCHAR, budget_amount DECIMAL(38,12),
        currency VARCHAR, data_source VARCHAR, adapter VARCHAR, role VARCHAR, cost_basis VARCHAR,
        effective_at TIMESTAMP, year INTEGER, month INTEGER);
        INSERT INTO finops_budgets VALUES
        ('2025-01','global','*',50,'USD','synthetic','synthetic','fixture','unblended','2025-01-01',2025,1),
        ('2025-01','global','*',60,'USD','synthetic','synthetic','fixture','unblended','2025-01-02',2025,1),
        ('2025-01','global','*',700,'USD','synthetic','synthetic','fixture','unblended','2025-02-01',2025,1),
        ('2025-01','global','*',999,'USD','synthetic','synthetic','fixture','billed','2025-01-02',2025,1);
        """)
    assert api().budget_for(conn, scope(), "2025-01-03") == Decimal("60")
    assert api().budget_for(conn, scope(scope_type="account", scope_id="a"), "2025-01-03") is None
