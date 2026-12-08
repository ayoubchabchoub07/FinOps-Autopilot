"""Read-only access to one verified CURATED snapshot and one completed ML run."""

import hashlib
import json
import threading
from datetime import date
from pathlib import Path

import duckdb

from backend.app.core.config import Principal, Settings
from data.analytics.kpis import Scope


class DataUnavailable(Exception):
    """The local pipeline has not produced (or no longer provides) the requested data."""


class QueryTimeout(Exception):
    """A statement exceeded its time budget and was interrupted."""


class Store:
    def __init__(self, settings: Settings):
        self.settings = settings
        self._lock = threading.Lock()
        self._conn = None
        self._ml = None

    # -- CURATED ---------------------------------------------------------------
    dialect = "duckdb"
    engine = "duckdb-local"

    def query(self, sql: str, params=(), timeout: float | None = None, dialect=None) -> list[dict]:
        """Run one parametrised statement on the verified snapshot (serialised access).

        With `timeout` (seconds) a statement that runs too long is interrupted and
        QueryTimeout is raised, so one heavy query cannot hold the shared lock for ever.
        """
        with self._lock:
            connection = self._connection()
            timer = threading.Timer(timeout, connection.interrupt) if timeout else None
            if timer:
                timer.start()
            try:
                cursor = connection.execute(sql, list(params))
                names = [column[0] for column in cursor.description]
                return [dict(zip(names, row, strict=True)) for row in cursor.fetchall()]
            except duckdb.InterruptException as exc:
                raise QueryTimeout("query_timeout") from exc
            finally:
                if timer:
                    timer.cancel()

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
            try:
                summary = json.loads(self._ml_text("summary.json"))
                sealed = hashlib.sha256(
                    json.dumps(summary, sort_keys=True, default=str).encode()
                ).hexdigest()
                if self._ml_text("COMPLETED") != sealed:
                    raise ValueError("summary integrity mismatch")
                if summary["identity"]["curated_run_id"] != settings.curated_run_id:
                    raise ValueError("ML run was trained on another CURATED snapshot")
                self._ml = {
                    "summary": summary,
                    "forecast": json.loads(self._ml_text("ml_forecast.json")),
                    "anomalies": json.loads(self._ml_text("ml_anomalies.json")),
                }
            except (OSError, KeyError, ValueError) as exc:
                raise DataUnavailable(f"ml_run_invalid: {exc}") from exc
        return self._ml

    def _ml_text(self, name: str) -> str:
        """One file of the selected ML run (overridden for S3 in the hosted store)."""
        directory = Path(self.settings.ml_root) / "runs" / self.settings.ml_run_id
        return (directory / name).read_text(encoding="utf-8")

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
