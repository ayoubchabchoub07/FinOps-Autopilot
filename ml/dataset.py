"""Daily cost series from one verified CURATED snapshot; missing never becomes zero."""

import csv
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from data.analytics.catalog import connect

ROLES = ("train", "validation", "test")
SERIES_SQL = """
SELECT usage_date, role, account_id, service_name,
       SUM(cost_amount) AS cost, SUM(observed_count) AS observed, SUM(missing_count) AS missing
FROM daily_cost_by_service
WHERE data_source = ? AND adapter = ? AND currency = ? AND cost_basis = ?
GROUP BY usage_date, role, account_id, service_name
ORDER BY usage_date, account_id, service_name
"""


@dataclass(frozen=True)
class Source:
    data_source: str = "synthetic"
    adapter: str = "synthetic"
    currency: str = "USD"
    cost_basis: str = "unblended"


def series_id(account_id: str, service_name: str) -> str:
    return f"{account_id}|{service_name}"


def load_series(root, run_id: str, source: Source = Source()) -> pd.DataFrame:
    """One row per series and calendar day between first and last date of the series.

    status: observed | zero_observed | partial | missing (row with null cost) |
    absent (no row at all). cost is NaN unless every contributing row was observed.
    Roles are the chronological B02 splits; a date belongs to exactly one role.
    """
    with connect(root, run_id) as conn:
        rows = conn.execute(
            SERIES_SQL, [source.data_source, source.adapter, source.currency, source.cost_basis]
        ).fetchall()
    if not rows:
        raise ValueError("no cost rows for the requested source")
    frame = pd.DataFrame(
        rows, columns=["usage_date", "role", "account_id", "service_name", "cost", "obs", "miss"]
    )
    unknown = set(frame["role"]) - set(ROLES)
    if unknown:
        raise ValueError(f"unexpected roles: {sorted(unknown)}")
    span = frame.groupby("role")["usage_date"].agg(["min", "max"])
    ordered = [role for role in ROLES if role in span.index]
    for earlier, later in zip(ordered, ordered[1:], strict=False):
        if span.loc[earlier, "max"] >= span.loc[later, "min"]:
            raise ValueError("roles are not disjoint chronological splits")
    frame["series_id"] = [
        series_id(a, s) for a, s in zip(frame["account_id"], frame["service_name"], strict=True)
    ]
    if frame.duplicated(["series_id", "usage_date"]).any():
        raise ValueError("a date carries several roles for one series")
    role_of = {}
    for role in ordered:
        current = span.loc[role, "min"]
        while current <= span.loc[role, "max"]:
            role_of[current] = role
            current += timedelta(days=1)
    out = []
    for sid, group in frame.groupby("series_id"):
        indexed = group.set_index("usage_date")
        current, last = min(role_of), max(role_of)
        while current <= last:
            if current in indexed.index:
                row = indexed.loc[current]
                complete = row["obs"] > 0 and row["miss"] == 0
                cost = float(row["cost"]) if complete else np.nan
                if row["obs"] == 0:
                    status = "missing"
                elif row["miss"] > 0:
                    status = "partial"
                else:
                    status = "zero_observed" if cost == 0 else "observed"
            else:
                cost, status = np.nan, "absent"
            out.append(
                (sid, group["account_id"].iloc[0], group["service_name"].iloc[0], current,
                 role_of.get(current), cost, status)
            )  # fmt: skip
            current += timedelta(days=1)
    result = pd.DataFrame(
        out,
        columns=["series_id", "account_id", "service_name", "usage_date", "role", "cost", "status"],
    )
    return result.sort_values(["series_id", "usage_date"]).reset_index(drop=True)


def role_bounds(frame: pd.DataFrame) -> dict[str, tuple[date, date]]:
    grouped = frame.dropna(subset=["role"]).groupby("role")["usage_date"].agg(["min", "max"])
    return {role: (grouped.loc[role, "min"], grouped.loc[role, "max"]) for role in grouped.index}


def load_labels(raw_synthetic_root) -> pd.DataFrame:
    """Synthetic anomaly labels: evaluation only, never a model input.

    Reads each B03 RAW object (payload + companion labels.csv) and joins on the record id.
    """
    rows = []
    for labels_path in sorted(Path(raw_synthetic_root).glob("*/labels.csv")):
        with (labels_path.parent / "payload").open(encoding="utf-8", newline="") as stream:
            payload = {row["source_record_id"]: row for row in csv.DictReader(stream)}
        with labels_path.open(encoding="utf-8", newline="") as stream:
            for label in csv.DictReader(stream):
                record = payload[label["source_record_id"]]
                rows.append(
                    (
                        series_id(record["account_id"], record["service_name"]),
                        date.fromisoformat(label["usage_date"]),
                        label["event_type"],
                        label["is_anomaly"] == "true",
                    )
                )
    if not rows:
        raise ValueError("no synthetic labels found")
    labels = pd.DataFrame(rows, columns=["series_id", "usage_date", "event_type", "is_anomaly"])
    if labels.duplicated(["series_id", "usage_date"]).any():
        raise ValueError("ambiguous labels")
    return labels
