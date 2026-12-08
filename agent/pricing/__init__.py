"""Savings estimates from documented price assumptions. Estimates, never realised savings."""

import json
from decimal import Decimal
from pathlib import Path

from data.analytics.kpis import potential_savings

DEFAULT = Path(__file__).with_name("demo_price_assumptions.json")


def load(path=DEFAULT) -> dict:
    prices = json.loads(Path(path).read_text(encoding="utf-8"))
    if prices.get("currency") != "USD" or not prices.get("label"):
        raise ValueError("price assumptions need a label and USD")
    return prices


def monthly(hourly: str, prices: dict) -> Decimal:
    return Decimal(hourly) * Decimal(prices["hours_per_month"])


def estimate(current: Decimal | None, proposed: Decimal | None) -> dict:
    """current - proposed in one currency/base; None when either side is unknown."""
    return {
        "current_cost_estimate": current,
        "proposed_cost_estimate": proposed,
        "expected_monthly_savings": potential_savings(
            None if current is None else str(current), None if proposed is None else str(proposed)
        ),
    }
