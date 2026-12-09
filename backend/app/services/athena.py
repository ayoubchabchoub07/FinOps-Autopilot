"""Athena and S3 access for the hosted API (FINOPS_STORE=athena). Never used in local mode.

The KPI layer talks to a DuckDB-style connection: `execute(sql, params)` then
`description`, `fetchall()`, `fetchone()`. AthenaConnection offers the same surface, so
the formulas in data.analytics are shared, not re-written. The SQL is transpiled from
DuckDB to the Athena dialect; values travel as execution parameters, never inlined.

NOT VERIFIED ON AWS: exercised only against a fake client (backend/tests/test_athena.py).
The CURATED tables and the three views of data/analytics/sql/views.sql must exist in
the Glue database; the workgroup enforces the result location and the scan limit.
"""

import json
import time
from datetime import date, datetime
from decimal import Decimal

import sqlglot

from backend.app.services.store import DataUnavailable, QueryTimeout, Store

INTEGERS = {"tinyint", "smallint", "integer", "int", "bigint"}
FLOATS = {"double", "float", "real"}


def literal(value) -> str:
    """One execution parameter as SQL literal text (strings quoted and escaped)."""
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, Decimal)):
        return str(value)
    if isinstance(value, datetime):
        return f"TIMESTAMP '{value:%Y-%m-%d %H:%M:%S}'"
    if isinstance(value, date):
        return f"DATE '{value.isoformat()}'"
    if isinstance(value, str):
        return "'" + value.replace("'", "''") + "'"
    raise ValueError("unsupported query parameter type")


def convert(text: str | None, kind: str):
    if text is None:
        return None
    kind = kind.lower()
    if kind in INTEGERS:
        return int(text)
    if kind.startswith("decimal"):  # money stays exact: the KPI layer refuses floats
        return Decimal(text)
    if kind in FLOATS:  # usage ratios, as in the local store
        return float(text)
    if kind == "date":
        return date.fromisoformat(text)
    if kind.startswith("timestamp"):
        return datetime.fromisoformat(text.replace(" UTC", "+00:00").replace(" ", "T", 1))
    if kind == "boolean":
        return text == "true"
    return text


class AthenaConnection:
    # One Athena query costs about a second whatever its size, and a page chains dozens.
    # The served snapshot is immutable until the task is redeployed, so an identical query
    # (same Athena SQL, same parameter literals) is answered from memory. Account filters
    # are part of the SQL and of the parameters, so they are part of the key.
    cache_seconds = 24 * 3600.0
    cache_entries = 2048

    def __init__(self, client, workgroup: str, database: str, timeout: float = 60.0,
                 poll: float = 0.25):  # fmt: skip
        if not workgroup or not database:
            raise DataUnavailable("athena_workgroup_or_database_not_configured")
        self.client, self.workgroup, self.database = client, workgroup, database
        self.timeout, self.poll = timeout, poll
        self.description, self._rows = [], []
        self._cache: dict = {}

    def execute(self, sql: str, params=(), dialect: str = "duckdb", timeout: float | None = None):
        text = (
            sql if dialect == "athena" else sqlglot.transpile(sql, read=dialect, write="athena")[0]
        )
        request = {"QueryString": text, "WorkGroup": self.workgroup,
                   "QueryExecutionContext": {"Database": self.database}}  # fmt: skip
        if params:
            request["ExecutionParameters"] = [literal(value) for value in params]
        key = (text, tuple(request.get("ExecutionParameters", ())))
        cached = self._cache.get(key)
        if cached and cached[0] > time.monotonic():
            self.description, self._rows = list(cached[1]), list(cached[2])
            return self
        query_id = self.client.start_query_execution(**request)["QueryExecutionId"]
        deadline = time.monotonic() + (timeout or self.timeout)
        while True:
            status = self.client.get_query_execution(QueryExecutionId=query_id)["QueryExecution"][
                "Status"
            ]
            if status["State"] == "SUCCEEDED":
                break
            if status["State"] in {"FAILED", "CANCELLED"}:
                # The reason may quote SQL or data: keep the state only.
                raise DataUnavailable(f"athena_query_{status['State'].lower()}")
            if time.monotonic() > deadline:
                self.client.stop_query_execution(QueryExecutionId=query_id)
                raise QueryTimeout("query_timeout")
            time.sleep(self.poll)
        self.description, self._rows, token, first = [], [], None, True
        while True:
            extra = {"NextToken": token} if token else {}
            page = self.client.get_query_results(QueryExecutionId=query_id, **extra)
            columns = page["ResultSet"]["ResultSetMetadata"]["ColumnInfo"]
            self.description = [(column["Name"], column["Type"]) for column in columns]
            rows = page["ResultSet"]["Rows"][1:] if first else page["ResultSet"]["Rows"]
            first = False
            for row in rows:  # the first row of the first page is the header
                self._rows.append(tuple(
                    convert(cell.get("VarCharValue"), column["Type"])
                    for cell, column in zip(row["Data"], columns, strict=True)))  # fmt: skip
            token = page.get("NextToken")
            if not token:
                if len(self._cache) >= self.cache_entries:
                    self._cache.clear()
                self._cache[key] = (time.monotonic() + self.cache_seconds,
                                    tuple(self.description), tuple(self._rows))  # fmt: skip
                return self

    def fetchall(self):
        return list(self._rows)

    def fetchone(self):
        return self._rows[0] if self._rows else None


class AthenaStore(Store):
    """Same interface as the local Store; CURATED through Athena, ML results from S3."""

    dialect = "athena"
    engine = "athena"

    def __init__(self, settings, athena_client, s3_client):
        super().__init__(settings)
        self.athena_client, self.s3_client = athena_client, s3_client

    def _connection(self):
        if self._conn is None:
            settings = self.settings
            self._conn = AthenaConnection(self.athena_client, settings.athena_workgroup,
                                          settings.athena_database)  # fmt: skip
        return self._conn

    def query(self, sql: str, params=(), timeout: float | None = None, dialect="duckdb"):
        with self._lock:
            cursor = self._connection().execute(sql, params, dialect, timeout)
            names = [column[0] for column in cursor.description]
            return [dict(zip(names, row, strict=True)) for row in cursor.fetchall()]

    def recommendations(self) -> list[dict]:
        """The agent's dry-run output, published as one S3 object. None published: no list."""
        path = self.settings.recommendations_path or ""
        if not path.startswith("s3://"):
            return super().recommendations()
        bucket, _, key = path[5:].partition("/")
        try:
            body = self.s3_client.get_object(Bucket=bucket, Key=key)["Body"].read()
        except Exception as exc:  # noqa: BLE001 - absent or unreadable means nothing to show
            raise DataUnavailable(f"recommendations_unreadable: {type(exc).__name__}") from exc
        return json.loads(body.decode("utf-8"))["recommendations"]

    def _ml_text(self, name: str) -> str:
        root = self.settings.ml_root or ""
        if not root.startswith("s3://"):
            raise OSError("FINOPS_ML_ROOT must be an s3:// location in athena mode")
        bucket, _, prefix = root[5:].partition("/")
        key = "/".join(part for part in (prefix.strip("/"), "runs", self.settings.ml_run_id, name)
                       if part)  # fmt: skip
        try:
            return self.s3_client.get_object(Bucket=bucket, Key=key)["Body"].read().decode("utf-8")
        except Exception as exc:  # noqa: BLE001 - any SDK failure means the run is unreadable
            raise OSError(f"cannot read {name}: {type(exc).__name__}") from exc


def build(settings) -> AthenaStore:
    import boto3

    if not settings.region:
        raise ValueError("AWS_REGION is required for FINOPS_STORE=athena")
    return AthenaStore(settings, boto3.client("athena", region_name=settings.region),
                       boto3.client("s3", region_name=settings.region))  # fmt: skip
