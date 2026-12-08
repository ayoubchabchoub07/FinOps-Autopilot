"""Shared CLEAN -> CURATED Spark transformations, without I/O or cloud dependencies."""

from pyspark.sql import Window
from pyspark.sql import functions as F

SCOPE = ["data_source", "adapter", "role", "currency", "cost_basis"]
COST_DIMENSIONS = {
    "daily_cost_by_service": ["account_id", "region", "service_name"],
    "daily_cost_by_account": ["account_id", "region"],
    "daily_cost_by_team": ["account_id", "region", "team"],
}


def aggregate_costs(clean):
    """Preserve source/split and coverage; all-null groups stay null, never zero."""
    tables = {}
    for name, dimensions in COST_DIMENSIONS.items():
        grouped = clean.groupBy("usage_date", *SCOPE, *dimensions).agg(
            F.sum("cost_amount").alias("cost_amount"),
            F.count("*").alias("record_count"),
            F.count("cost_amount").alias("observed_count"),
            F.sum(F.when(F.col("cost_amount").isNull(), 1).otherwise(0)).alias("missing_count"),
            F.max("ingested_at").alias("last_ingested_at"),
        )
        tables[name] = grouped.withColumn(
            "observation_status",
            F.when(F.col("observed_count") == 0, "missing")
            .when(F.col("missing_count") > 0, "partial")
            .when(F.col("cost_amount") == 0, "zero_observed")
            .otherwise("observed"),
        )
    return tables


def aggregate_k8s(clean):
    """Sample-based daily means; no invented duration weights or billed costs."""
    metrics = ["cpu_request_cores", "cpu_usage_cores", "memory_request_bytes", "memory_usage_bytes"]
    grouped = (
        clean.withColumn("usage_date", F.to_date("observation_time"))
        .groupBy("usage_date", *SCOPE, "cluster_id", "namespace", "workload", "container")
        .agg(
            F.count("*").alias("sample_count"),
            F.min("observation_time").alias("first_observation_time"),
            F.max("observation_time").alias("last_observation_time"),
            F.max("ingested_at").alias("last_ingested_at"),
            F.sum("allocated_cost_amount").alias("allocated_cost_amount"),
            F.count("allocated_cost_amount").alias("allocated_observed_count"),
            F.array_sort(F.array_distinct(F.flatten(F.collect_list("quality_flags")))).alias(
                "quality_flags"
            ),
            *[
                expression
                for metric in metrics
                for expression in (
                    F.avg(metric).cast("decimal(38,12)").alias(metric + "_mean"),
                    F.count(metric).alias(metric + "_count"),
                )
            ],
            F.sum("cpu_usage_cores").alias("_used"),
            F.sum("cpu_request_cores").alias("_requested"),
        )
    )
    return grouped.withColumn(
        "cpu_request_utilization",
        F.when(
            (F.col("cpu_usage_cores_count") == F.col("sample_count"))
            & (F.col("cpu_request_cores_count") == F.col("sample_count"))
            & (F.col("_requested") > 0),
            F.col("_used").cast("double") / F.col("_requested").cast("double"),
        ),
    ).drop("_used", "_requested")


def inventory_snapshots(clean):
    """Latest observation per resource per UTC day, retaining historical days."""
    dated = clean.withColumn("snapshot_date", F.to_date("snapshot_at"))
    keys = [
        "snapshot_date",
        "data_source",
        "adapter",
        "role",
        "account_id",
        "region",
        "resource_type",
        "resource_id",
    ]
    # Conflicting simultaneous snapshots from distinct scopes are ambiguous.
    if dated.groupBy(*keys, "snapshot_at").count().filter("count > 1").limit(1).count():
        raise ValueError("ambiguous simultaneous inventory snapshots")
    window = Window.partitionBy(*keys).orderBy(F.col("snapshot_at").desc())
    return dated.withColumn("_rank", F.row_number().over(window)).filter("_rank = 1").drop("_rank")


def reconcile(clean, tables):
    """Exact equality by day/source/split/currency/basis, including row coverage."""
    keys = ["usage_date", *SCOPE]
    expected = (
        clean.groupBy(*keys)
        .agg(
            F.sum("cost_amount").alias("amount"),
            F.count("*").alias("records"),
            F.count("cost_amount").alias("observed"),
        )
        .select(*keys, "amount", "records", "observed")
    )
    results = {}
    for name in COST_DIMENSIONS:
        actual = (
            tables[name]
            .groupBy(*keys)
            .agg(
                F.sum("cost_amount").alias("amount"),
                F.sum("record_count").alias("records"),
                F.sum("observed_count").alias("observed"),
            )
            .select(*keys, "amount", "records", "observed")
        )
        if (
            expected.exceptAll(actual).limit(1).count()
            or actual.exceptAll(expected).limit(1).count()
        ):
            raise ValueError(f"CLEAN/CURATED reconciliation failed: {name}")
        results[name] = "PASS"
    return results
