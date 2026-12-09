"""Hosted store: same answers as the local one when Athena is replaced by a fake.

The fake runs each query on the local DuckDB snapshot after translating it back from the
Athena dialect, and returns results in Athena's wire shape (strings, header row, pages).
It proves the plumbing and the SQL translation of every KPI query; it proves nothing
about the real service.
"""

import io
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
import sqlglot
from fastapi.testclient import TestClient
from sqlglot import exp

from backend.app.assistant.providers import LLMResponse, ScriptedProvider, ToolCall
from backend.app.core.config import Settings
from backend.app.main import create_app
from backend.app.services.athena import AthenaConnection, AthenaStore, convert, literal
from backend.app.services.store import DataUnavailable, QueryTimeout
from backend.tests.support import ADMIN, ANALYST_A, environment
from data.analytics.catalog import connect

KINDS = {"DATE": "date", "BIGINT": "bigint", "INTEGER": "integer", "HUGEINT": "bigint",
         "VARCHAR": "varchar", "BOOLEAN": "boolean", "DOUBLE": "double", "FLOAT": "float"}  # fmt: skip


class FakeAthena:
    def __init__(self, connection, page_size=2, states=("SUCCEEDED",)):
        self.connection, self.page_size, self.states = connection, page_size, list(states)
        self.requests, self.results, self.stopped = [], {}, []

    def start_query_execution(self, **request):
        self.requests.append(request)
        tree = sqlglot.parse_one(request["QueryString"], read="athena")
        values = iter(request.get("ExecutionParameters", []))
        for placeholder in list(tree.find_all(exp.Placeholder, bfs=False)):  # textual order
            value = next(values)
            if value.startswith("TIMESTAMP '"):
                # Athena compares a timestamp literal with a timestamptz column implicitly;
                # the local engine behind this fake needs the cast spelled out.
                value = f"CAST({value[10:]} AS TIMESTAMPTZ)"
            placeholder.replace(sqlglot.parse_one(value, read="duckdb"))
        cursor = self.connection.execute(tree.sql(dialect="duckdb"))
        kinds = [("timestamp" if "TIMESTAMP" in str(c[1]) else "decimal" if "DECIMAL" in str(c[1])
                  else KINDS.get(str(c[1]), "varchar")) for c in cursor.description]  # fmt: skip
        columns = [{"Name": c[0], "Type": kind} for c, kind in zip(cursor.description, kinds)]
        rows = [{"Data": [{} if v is None else {"VarCharValue": str(v).lower() if isinstance(
            v, bool) else str(v)} for v in row]} for row in cursor.fetchall()]  # fmt: skip
        header = {"Data": [{"VarCharValue": c["Name"]} for c in columns]}
        query_id = f"q{len(self.requests)}"
        self.results[query_id] = (columns, [header, *rows])
        return {"QueryExecutionId": query_id}

    def get_query_execution(self, QueryExecutionId):  # noqa: N803 - boto3 argument names
        state = self.states.pop(0) if len(self.states) > 1 else self.states[0]
        return {"QueryExecution": {"Status": {"State": state}}}

    def stop_query_execution(self, QueryExecutionId):  # noqa: N803
        self.stopped.append(QueryExecutionId)

    def get_query_results(self, QueryExecutionId, NextToken=None):  # noqa: N803
        columns, rows = self.results[QueryExecutionId]
        start = int(NextToken or 0)
        page = {"ResultSet": {"Rows": rows[start:start + self.page_size],
                              "ResultSetMetadata": {"ColumnInfo": columns}}}  # fmt: skip
        if start + self.page_size < len(rows):
            page["NextToken"] = str(start + self.page_size)
        return page


class FakeS3:
    def __init__(self, root: Path):
        self.root, self.keys = root, []

    def get_object(self, Bucket, Key):  # noqa: N803
        self.keys.append((Bucket, Key))
        if Key.startswith("agent/"):
            fixture = Path(__file__).resolve().parents[2] / "docs/evidence/B14-recommendations.json"
            if Key != "agent/recommendations.json":
                raise KeyError(Key)
            return {"Body": io.BytesIO(fixture.read_bytes())}
        return {"Body": io.BytesIO((self.root / Key.removeprefix("ml/predictions/")).read_bytes())}


@pytest.fixture(scope="module")
def stores(tmp_path_factory):
    env = environment(tmp_path_factory.mktemp("athena"))
    hosted = {**env, "FINOPS_MODE": "aws-demo", "FINOPS_AWS_ENABLED": "true",
              "FINOPS_AUTH_MODE": "required", "FINOPS_STORE": "athena",
              "FINOPS_ATHENA_WORKGROUP": "wg", "FINOPS_ATHENA_DATABASE": "db",
              "FINOPS_ML_ROOT": "s3://lake/ml/predictions", "AWS_REGION": "demo-region"}  # fmt: skip
    fake = FakeAthena(connect(env["FINOPS_CURATED_ROOT"], env["FINOPS_CURATED_RUN_ID"]))
    s3 = FakeS3(Path(env["FINOPS_ML_ROOT"]))
    store = AthenaStore(Settings.from_env(hosted), fake, s3)
    return env, hosted, store, fake, s3


PATHS = ["/meta", "/kpis/overview", "/budgets", "/forecast", "/anomalies", "/resources",
         "/costs?start=2025-11-01&end=2025-11-30&group_by=service",
         "/costs?start=2025-11-01&end=2025-12-10&group_by=day&service=EC2"]  # fmt: skip


@pytest.mark.parametrize("path", PATHS)
@pytest.mark.parametrize("who", [ADMIN, ANALYST_A], ids=["admin", "restricted"])
def test_hosted_store_gives_the_same_answer_as_the_local_one(stores, path, who):
    env, hosted, store, fake, s3 = stores
    with TestClient(create_app(env)) as local, TestClient(create_app(hosted, store=store)) as aws:
        expected, observed = local.get(path, headers=who), aws.get(path, headers=who)
        assert aws.get(path).status_code == 401
    assert observed.status_code == 200, observed.text
    assert observed.json()["data"] == expected.json()["data"]
    assert all(r["WorkGroup"] == "wg" and r["QueryExecutionContext"] == {"Database": "db"}
               for r in fake.requests)  # fmt: skip
    assert all(
        bucket == "lake" and key.startswith("ml/predictions/runs/") for bucket, key in s3.keys
    )


def test_values_travel_as_parameters_and_generated_sql_stays_in_athena_dialect(stores):
    env, hosted, store, fake, _ = stores
    fake.requests.clear()
    store._connection()._cache.clear()  # earlier tests share this store: look at real requests
    sql = (
        "SELECT account_id, SUM(cost_amount) AS total FROM daily_cost_by_service WHERE "
        "usage_date BETWEEN DATE '2025-11-01' AND DATE '2025-11-30' GROUP BY account_id"
    )
    replies = [LLMResponse(tool_calls=[ToolCall("run_athena_query", {"sql": sql})]),
               LLMResponse(text="See the computed result.")]  # fmt: skip
    with TestClient(create_app(hosted, llm=ScriptedProvider(replies), store=store)) as aws:
        body = aws.post("/chat", json={"question": "by account"}, headers=ANALYST_A).json()
    result = body["tool_results"][0]
    assert result["engine"] == "athena" and [r["account_id"] for r in result["data"]] == ["acct-a"]
    generated = fake.requests[-1]
    assert "account_id IN ('acct-a')" in generated["QueryString"]
    scoped = [r for r in fake.requests if "ExecutionParameters" in r]
    assert scoped and all("'synthetic'" in r["ExecutionParameters"] for r in scoped)
    assert all("synthetic" not in r["QueryString"] for r in scoped)


def test_literals_and_wire_types():
    assert literal("o'brien") == "'o''brien'" and literal(date(2025, 1, 2)) == "DATE '2025-01-02'"
    assert literal(Decimal("1.50")) == "1.50" and literal(None) == "NULL" and literal(3) == "3"
    with pytest.raises(ValueError):
        literal(1.5)
    assert convert("12.5", "decimal") == Decimal("12.5") and convert(None, "bigint") is None
    assert convert("2025-01-02", "date") == date(2025, 1, 2) and convert("7", "bigint") == 7
    assert convert("2025-01-02 03:04:05.000", "timestamp").hour == 3


def test_failed_cancelled_and_slow_queries_are_reported_safely(stores):
    env, *_ = stores
    duck = connect(env["FINOPS_CURATED_ROOT"], env["FINOPS_CURATED_RUN_ID"])
    for state in ("FAILED", "CANCELLED"):
        with pytest.raises(DataUnavailable, match=f"athena_query_{state.lower()}"):
            AthenaConnection(FakeAthena(duck, states=[state]), "wg", "db").execute("SELECT 1 AS x")
    slow = FakeAthena(duck, states=["RUNNING"])
    with pytest.raises(QueryTimeout):
        AthenaConnection(slow, "wg", "db", poll=0.01).execute("SELECT 1 AS x", timeout=0.05)
    assert slow.stopped == ["q1"]
    with pytest.raises(DataUnavailable):
        AthenaConnection(slow, "", "db")


def test_athena_store_is_refused_in_local_mode(stores):
    env, *_ = stores
    with pytest.raises(ValueError, match="FINOPS_STORE"):
        create_app({**env, "FINOPS_STORE": "athena"})


def test_identical_queries_are_answered_from_memory_and_keyed_on_parameters(stores):
    env, *_ = stores
    fake = FakeAthena(connect(env["FINOPS_CURATED_ROOT"], env["FINOPS_CURATED_RUN_ID"]))
    conn = AthenaConnection(fake, "wg", "db")
    assert conn.execute("SELECT ? AS x", ("a",)).fetchall() == [("a",)]
    conn.fetchall().append(("changed by the caller",))  # a caller cannot alter the next answer
    again = conn.execute("SELECT ? AS x", ("a",))
    assert again.fetchall() == [("a",)] and again.description[0][0] == "x"
    assert len(fake.requests) == 1
    assert conn.execute("SELECT ? AS x", ("b",)).fetchone() == ("b",) and len(fake.requests) == 2
    conn.cache_seconds = -1  # an expired entry is queried again
    conn.execute("SELECT ? AS x", ("c",))
    conn.execute("SELECT ? AS x", ("c",))
    assert len(fake.requests) == 4


def test_recommendations_are_read_from_s3_when_published_there(stores):
    _, hosted, _, fake, s3 = stores
    place = {**hosted, "FINOPS_RECOMMENDATIONS_PATH": "s3://lake/agent/recommendations.json"}
    store = AthenaStore(Settings.from_env(place), fake, s3)
    assert len(store.recommendations()) == 7 and s3.keys[-1] == (
        "lake",
        "agent/recommendations.json",
    )
    missing = {**hosted, "FINOPS_RECOMMENDATIONS_PATH": "s3://lake/agent/absent.json"}
    with pytest.raises(DataUnavailable, match="recommendations_unreadable"):
        AthenaStore(Settings.from_env(missing), fake, s3).recommendations()
    assert AthenaStore(Settings.from_env(hosted), fake, s3).recommendations() == []  # not published
