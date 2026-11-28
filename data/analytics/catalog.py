"""Open one verified immutable CURATED snapshot as local DuckDB views."""

from pathlib import Path

import duckdb

from data.analytics.snapshots import filesystem_root, local_path, verify

TABLES = {
    "daily_cost_by_service",
    "daily_cost_by_account",
    "daily_cost_by_team",
    "daily_k8s_usage",
    "resource_inventory_snapshot",
    "finops_budgets",
}
VIEWS = Path(__file__).with_name("sql") / "views.sql"


def connect(root, run_id: str):
    root = filesystem_root(root)
    report = verify(root, run_id, "curated_paths")
    if set(report["curated_paths"]) != TABLES:
        raise ValueError("incomplete catalogue tables")
    conn = duckdb.connect(
        config={"autoinstall_known_extensions": False, "autoload_known_extensions": False}
    )
    try:
        conn.execute("SET TimeZone = 'UTC'")
        for name, relative in report["curated_paths"].items():
            files = sorted(local_path(root, relative).rglob("*.parquet"))
            if not files:
                raise ValueError(f"no Parquet schema for {name}")
            # Identifiers are fixed allowlist; file literals escape quotes.
            # Keep native extended Windows spelling: //?/ is treated as a glob,
            # whereas \\?\ is the supported long-path prefix on that platform.
            literals = ",".join("'" + str(p).replace("'", "''") + "'" for p in files)
            conn.execute(
                f"CREATE VIEW {name} AS SELECT * FROM read_parquet([{literals}], hive_partitioning=true)"
            )
        conn.execute(local_path(root, f"runs/{run_id}/views.sql").read_text(encoding="utf-8"))
        return conn
    except Exception:
        conn.close()
        raise
