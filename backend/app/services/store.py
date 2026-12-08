"""Read-only access to one verified CURATED snapshot and one completed ML run."""

import hashlib
import json
import threading
from datetime import date
from pathlib import Path

from backend.app.core.config import Principal, Settings
from data.analytics.kpis import Scope


class DataUnavailable(Exception):
    """The local pipeline has not produced (or no longer provides) the requested data."""


class Store:
    def __init__(self, settings: Settings):
        self.settings = settings
        self._lock = threading.Lock()
        self._conn = None
        self._ml = None

    # -- CURATED ---------------------------------------------------------------
    def query(self, sql: str, params=()) -> list[dict]:
        """Run one parametrised statement on the verified snapshot (serialised access)."""
        with self._lock:
            cursor = self._connection().execute(sql, list(params))
            names = [column[0] for column in cursor.description]
            return [dict(zip(names, row, strict=True)) for row in cursor.fetchall()]

    def with_connection(self, function):
        with self._lock:
            return function(self._connection())

    def _connection(self):
        if self._conn is None:
            settings = self.settings
            if not settings.curated_root or not settings.curated_run_id:
                raise DataUnavailable("curated_snapshot_not_configured")
            try:
                from data.analytics.catalog import connect

                self._conn = connect(settings.curated_root, settings.curated_run_id)
            except (ValueError, OSError) as exc:
                raise DataUnavailable(f"curated_snapshot_invalid: {exc}") from exc
        return self._conn

    def scope(self, who: Principal, scope_type="global", scope_id="*") -> Scope:
        settings = self.settings
        return Scope(
            settings.data_source,
            settings.adapter,
            "timeline",
            settings.currency,
            settings.cost_basis,
            scope_type,
            scope_id,
            roles=settings.roles,
            accounts=who.accounts,
        )

    # -- ML ----------------------------------------------------------------------
    def ml(self) -> dict:
        """Summary, forecast and anomalies of the selected run; integrity checked once."""
        if self._ml is None:
            settings = self.settings
            if not settings.ml_root or not settings.ml_run_id:
                raise DataUnavailable("ml_run_not_configured")
            directory = Path(settings.ml_root) / "runs" / settings.ml_run_id
            try:
                summary = json.loads((directory / "summary.json").read_text(encoding="utf-8"))
                sealed = hashlib.sha256(
                    json.dumps(summary, sort_keys=True, default=str).encode()
                ).hexdigest()
                if (directory / "COMPLETED").read_text() != sealed:
                    raise ValueError("summary integrity mismatch")
                if summary["identity"]["curated_run_id"] != settings.curated_run_id:
                    raise ValueError("ML run was trained on another CURATED snapshot")
                self._ml = {
                    "summary": summary,
                    "forecast": json.loads((directory / "ml_forecast.json").read_text("utf-8")),
                    "anomalies": json.loads((directory / "ml_anomalies.json").read_text("utf-8")),
                }
            except (OSError, KeyError, ValueError) as exc:
                raise DataUnavailable(f"ml_run_invalid: {exc}") from exc
        return self._ml

    def forecast_cutoff(self) -> date:
        return date.fromisoformat(self.ml()["summary"]["identity"]["cutoff"])

    def default_as_of(self) -> date:
        if self.settings.as_of:
            return self.settings.as_of
        try:
            return self.forecast_cutoff()
        except DataUnavailable:
            rows = self.query("SELECT MAX(usage_date) AS d FROM v_daily_billed "
                              "WHERE data_source = ? AND adapter = ? AND observed_count > 0",
                              [self.settings.data_source, self.settings.adapter])  # fmt: skip
            if not rows or rows[0]["d"] is None:
                raise DataUnavailable("no_observed_cost") from None
            return rows[0]["d"]

    def recommendations(self) -> list[dict]:
        path = self.settings.recommendations_path
        if not path or not Path(path).is_file():
            return []
        return json.loads(Path(path).read_text(encoding="utf-8"))["recommendations"]
