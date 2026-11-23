"""Shared Spark DataFrame transformations. No filesystem, SDK, Glue or cloud calls."""

import json

from pyspark.sql import Window
from pyspark.sql import functions as F
from pyspark.sql import types as T

DECIMAL = "decimal(38,12)"
LINEAGE = [
    "adapter",
    "dataset",
    "data_source",
    "source_file",
    "ingestion_run_id",
    "ingested_at",
    "raw_object_id",
    "source_scope",
    "revision",
    "role",
    "raw_line",
]
QUARANTINE = LINEAGE + ["raw_record", "reasons"]


def valid_string_map(text):
    """Reject coercion of non-string tag values and ambiguous duplicate keys."""

    def unique_pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError("duplicate tag key")
            result[key] = value
        return result

    try:
        value = json.loads(text, object_pairs_hook=unique_pairs)
        return isinstance(value, dict) and all(isinstance(v, str) for v in value.values())
    except (TypeError, ValueError):
        return False


def envelope_frame(spark, rows):
    fields = [
        T.StructField("values", T.MapType(T.StringType(), T.StringType())),
        T.StructField("raw_record", T.StringType()),
        T.StructField("parse_error", T.StringType()),
    ]
    fields += [
        T.StructField(name, T.LongType() if name in {"revision", "raw_line"} else T.StringType())
        for name in LINEAGE + ["declared_basis", "declared_currency"]
    ]
    return spark.createDataFrame(rows, T.StructType(fields))


def normalize(frame, dataset):
    """Return typed clean candidates and exhaustive rejected/duplicate rows."""
    if dataset not in {"cloud_costs", "k8s_usage", "resource_inventory"}:
        raise ValueError("unsupported CLEAN dataset")
    if frame.sparkSession.conf.get("spark.sql.session.timeZone") != "UTC":
        raise ValueError("Spark session timezone must be UTC")
    if frame.sparkSession.conf.get("spark.sql.timestampType") != "TIMESTAMP_LTZ":
        raise ValueError("Spark timestamp type must be TIMESTAMP_LTZ")
    df = frame.filter(F.col("dataset") == dataset)
    reasons, columns = [], []

    def v(name):
        return F.nullif(F.trim(F.col("values").getItem(name)), F.lit(""))

    mappings = {
        "public": {
            "source_record_id": "x_SourceRecordId",
            "usage_start_time": "ChargePeriodStart",
            "account_id": "BillingAccountId",
            "service_name": "ServiceName",
            "cost_amount": "BilledCost",
            "currency": "BillingCurrency",
            "region": "RegionId",
            "resource_id": "ResourceId",
            "tags": "Tags",
        },
        "aws_cur": {
            "source_record_id": "identity_line_item_id",
            "usage_start_time": "line_item_usage_start_date",
            "account_id": "line_item_usage_account_id",
            "service_name": "line_item_product_code",
            "cost_amount": "line_item_unblended_cost",
            "currency": "line_item_currency_code",
            "region": "product_region",
            "resource_id": "line_item_resource_id",
            "charge_type": "line_item_line_item_type",
            "tags": "resource_tags",
        },
    }

    def native(name):
        result = v(name)
        for adapter, mapping in mappings.items():
            result = F.when(F.col("adapter") == adapter, v(mapping.get(name, name))).otherwise(
                result
            )
        return result

    def reject(condition, reason):
        reasons.append(F.when(F.coalesce(condition, F.lit(False)), F.lit(reason)))

    def add(name, expression):
        nonlocal df
        df = df.withColumn(name, expression)
        columns.append(name)

    def string(name, required=False):
        add(name, native(name))
        if required:
            reject(F.col(name).isNull(), name.upper())

    def timestamp(name):
        raw = native(name)
        add(name, F.try_to_timestamp(raw))
        reject(
            raw.isNull() | ~raw.rlike(r"T.*(Z|[+-]\d{2}:\d{2})$") | F.col(name).isNull(),
            "TIMESTAMP",
        )

    def amount(name, nullable=False, nonnegative=False):
        raw = native(name)
        add(name, raw.try_cast(DECIMAL))
        bad = raw.isNotNull() & (~raw.rlike(r"^-?\d+(\.\d+)?$") | F.col(name).isNull())
        if not nullable:
            bad = bad | raw.isNull()
        reject(bad, "AMOUNT")
        reject(F.length(F.regexp_extract(raw, r"\.(\d+)$", 1)) > 12, "AMOUNT_PRECISION")
        if nonnegative:
            reject(F.col(name) < 0, "NEGATIVE_METRIC")

    reject(F.col("parse_error").isNotNull(), "ROW_STRUCTURE")
    # Validate source labels if present; never silently promote a row to real billing.
    reject(v("data_source").isNotNull() & (v("data_source") != F.col("data_source")), "DATA_SOURCE")
    reject(v("dataset_label").isNotNull() & (v("dataset_label") != "DEMO"), "DATASET_LABEL")
    df = df.withColumn("_raw_ingested_at", F.col("ingested_at"))
    ingested = F.col("_raw_ingested_at")
    reject(
        F.try_to_timestamp(ingested).isNull() | ~ingested.rlike(r"T.*(Z|[+-]\d{2}:\d{2})$"),
        "INGESTED_AT",
    )
    df = df.withColumn("ingested_at", F.try_to_timestamp(ingested))

    if dataset != "resource_inventory":
        add("currency", F.upper(native("currency")))
        reject(
            F.col("currency").isNull()
            | (F.col("currency") != "USD")
            | (F.col("currency") != F.col("declared_currency")),
            "CURRENCY",
        )
        basis = F.coalesce(F.lower(v("cost_basis")), F.col("declared_basis"))
        add("cost_basis", basis)
        reject(basis.isNull() | (basis != F.col("declared_basis")), "COST_BASIS")

    if dataset == "cloud_costs":
        timestamp("usage_start_time")
        add("usage_date", F.to_date("usage_start_time"))
        reject(
            v("usage_date").isNotNull()
            & (
                v("usage_date").try_cast("date").isNull()
                | (v("usage_date").try_cast("date") != F.col("usage_date"))
            ),
            "USAGE_DATE",
        )
        string("source_record_id", True)
        string("account_id")
        reject(F.col("account_id").isNull(), "ACCOUNT")
        service = native("service_name")
        aliases = {
            "ec2": "AmazonEC2",
            "amazonec2": "AmazonEC2",
            "amazon elastic compute cloud": "AmazonEC2",
            "s3": "AmazonS3",
            "amazons3": "AmazonS3",
            "rds": "AmazonRDS",
            "amazonrds": "AmazonRDS",
        }
        mapping = F.create_map(*[F.lit(value) for item in aliases.items() for value in item])
        add("service_name", F.coalesce(F.element_at(mapping, F.lower(service)), service))
        reject(F.col("service_name").isNull(), "SERVICE")
        for field in ("region", "resource_id", "charge_type"):
            string(field)
        raw_tags = F.coalesce(native("tags"), F.lit("{}"))
        tags = F.from_json(raw_tags, T.MapType(T.StringType(), T.StringType()))
        add("tags", tags)
        reject(~F.udf(valid_string_map, T.BooleanType())(raw_tags), "TAGS")
        add("team", F.nullif(F.trim(F.col("tags").getItem("team")), F.lit("")))
        status = F.when(F.col("adapter") == "synthetic", v("observation_status")).otherwise(
            F.lit("observed")
        )
        add("observation_status", status)
        amount("cost_amount", nullable=True)
        reject(
            status.isNull() | ~status.isin("observed", "missing", "zero_observed"),
            "OBSERVATION_STATUS",
        )
        reject(
            ((status == "missing") & native("cost_amount").isNotNull())
            | ((status != "missing") & native("cost_amount").isNull()),
            "AMOUNT",
        )
        reject((status == "zero_observed") & (F.col("cost_amount") != 0), "ZERO_STATUS")
        key_fields = ["source_record_id"]
    elif dataset == "k8s_usage":
        timestamp("observation_time")
        for field in ("cluster_id", "namespace", "workload", "container"):
            string(field, field in {"cluster_id", "namespace"})
        for field in ("cpu_request_cores", "cpu_usage_cores"):
            amount(field, nullable=True, nonnegative=True)
        for field in ("memory_request_bytes", "memory_usage_bytes"):
            add(field, v(field).try_cast("long"))
            reject(
                v(field).isNotNull() & (~v(field).rlike(r"^\d+$") | F.col(field).isNull()),
                "MEMORY_BYTES",
            )
        amount("allocated_cost_amount", nullable=True)
        add("quality_flags", F.from_json(v("quality_flags"), T.ArrayType(T.StringType())))
        reject(F.col("quality_flags").isNull(), "QUALITY_FLAGS")
        reject(F.col("cost_basis") != "allocated_estimate", "COST_BASIS")
        key_fields = ["observation_time", "cluster_id", "namespace", "workload", "container"]
        add("run_id", F.col("ingestion_run_id"))
    else:
        timestamp("snapshot_at")
        for field in (
            "account_id",
            "region",
            "resource_type",
            "resource_id",
            "state",
            "attachment_state",
            "cloudformation_stack_id",
        ):
            string(field, field not in {"attachment_state", "cloudformation_stack_id"})
        for field in ("tags", "metrics_coverage"):
            add(field, F.from_json(v(field), T.MapType(T.StringType(), T.StringType())))
            reject(F.col(field).isNull(), field.upper())
        reject(~F.udf(valid_string_map, T.BooleanType())(v("tags")), "TAGS")
        key_fields = ["snapshot_at", "account_id", "region", "resource_type", "resource_id"]
        add("run_id", F.col("ingestion_run_id"))

    # Scope, profile and split are part of identity: CUR IDs are not globally stable.
    key = ["dataset", "data_source", "adapter", "source_scope", "role"] + key_fields
    df = df.withColumn("business_key", F.sha2(F.to_json(F.struct(*key)), 256))
    df = df.withColumn(
        "reasons", F.array_distinct(F.filter(F.array(*reasons), lambda x: x.isNotNull()))
    )
    valid = df.filter(F.size("reasons") == 0)
    rejected = df.filter(F.size("reasons") > 0).select(*QUARANTINE)
    semantic = [c for c in columns if c != "run_id"]
    # Canonicalize maps for comparison; JSON key order is not a business difference.
    signature = [
        F.sort_array(F.map_entries(F.col(c))).alias(c)
        if c in {"tags", "metrics_coverage"}
        else F.col(c)
        for c in semantic
    ]
    valid = valid.withColumn("_signature", F.sha2(F.to_json(F.struct(*signature)), 256))
    variants = valid.groupBy("business_key").agg(F.countDistinct("_signature").alias("_variants"))
    valid = valid.join(variants, "business_key")
    window = Window.partitionBy("business_key").orderBy("raw_object_id", "raw_line")
    valid = valid.withColumn("_rank", F.row_number().over(window))
    discarded = valid.filter((F.col("_variants") > 1) | (F.col("_rank") > 1)).withColumn(
        "reasons",
        F.array(
            F.when(F.col("_variants") > 1, F.lit("DUPLICATE_CONFLICT")).otherwise(
                F.lit("DUPLICATE_IDENTICAL")
            )
        ),
    )
    rejected = rejected.unionByName(discarded.select(*QUARANTINE))
    output_columns = list(dict.fromkeys(LINEAGE + columns + ["business_key"]))
    accepted = valid.filter((F.col("_variants") == 1) & (F.col("_rank") == 1)).select(
        *output_columns
    )
    return accepted, rejected
