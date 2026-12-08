"""Deterministic waste detectors. `unused` is never treated as `safe to delete`.

Input resource (inventory contract fields plus an observation window):
  {resource_id, resource_type, account_id, region, state, tags, attachment_state,
   cloudformation_stack_id, environment: prod|dev|test|None, critical: bool,
   attributes: {...}, metrics: {...}, observation_days: int}
"""

from dataclasses import dataclass, field
from decimal import Decimal

from agent import pricing

MIN_DAYS = 14


@dataclass
class OptimizationFinding:
    resource: dict
    finding_type: str
    action: str  # downsize | review_only | rightsize_requests
    evidence: dict
    estimate: dict
    uncertainties: list[str] = field(default_factory=list)
    metrics_missing: bool = False
    data_risk: bool = False
    reversible: bool = True
    change: dict | None = None  # allowlisted, machine-applicable change if any


def _window(resource) -> tuple[dict, int]:
    return resource.get("metrics") or {}, int(resource.get("observation_days") or 0)


def _evidence(resource, **values) -> dict:
    return {"source": resource.get("data_source", "synthetic"), "label": "SYNTHETIC/DEMO",
            "observation_days": resource.get("observation_days"), **values}  # fmt: skip


def ec2_underutilized(resource, prices):
    if resource["resource_type"] != "AWS::EC2::Instance" or resource.get("state") != "running":
        return None
    metrics, days = _window(resource)
    kind = (resource.get("attributes") or {}).get("instance_type")
    current = (
        pricing.monthly(prices["ec2_hourly"][kind], prices)
        if kind in prices["ec2_hourly"]
        else None
    )
    average, peak = metrics.get("cpu_avg_pct"), metrics.get("cpu_p95_pct")
    if average is None or peak is None or days < MIN_DAYS:
        # Not enough evidence to call it idle: surface for review, propose nothing.
        if days and (average is None or peak is None):
            return OptimizationFinding(
                resource, "ec2_utilization_unknown", "review_only",
                _evidence(resource, cpu_avg_pct=average, cpu_p95_pct=peak),
                pricing.estimate(current, None),
                ["CPU metrics missing or window shorter than 14 days"], metrics_missing=True)  # fmt: skip
        return None
    if not (Decimal(str(average)) < 10 and Decimal(str(peak)) < 40):
        return None
    target = prices["ec2_downsize"].get(kind)
    proposed = pricing.monthly(prices["ec2_hourly"][target], prices) if target else None
    uncertainties = ["Memory, disk and network peaks not observed"] \
        if metrics.get("mem_avg_pct") is None else []  # fmt: skip
    return OptimizationFinding(
        resource, "ec2_underutilized", "downsize" if target else "review_only",
        _evidence(resource, cpu_avg_pct=average, cpu_p95_pct=peak,
                  mem_avg_pct=metrics.get("mem_avg_pct"), instance_type=kind,
                  thresholds={"cpu_avg_pct_lt": 10, "cpu_p95_pct_lt": 40}),
        pricing.estimate(current, proposed), uncertainties,
        metrics_missing=metrics.get("mem_avg_pct") is None,
        change={"parameter": "InstanceSize", "from": kind, "to": target} if target else None)  # fmt: skip


def ebs_detached(resource, prices):
    if resource["resource_type"] != "AWS::EC2::Volume":
        return None
    if (
        resource.get("attachment_state") not in (None, "detached")
        or resource.get("state") != "available"
    ):
        return None
    attributes = resource.get("attributes") or {}
    days, size = attributes.get("detached_days"), attributes.get("size_gb")
    if days is None or days < 7:
        return None
    current = Decimal(str(size)) * Decimal(prices["ebs_gb_month"]) if size is not None else None
    return OptimizationFinding(
        resource, "ebs_detached", "review_only",
        _evidence(resource, detached_days=days, size_gb=size),
        # V1 never deletes a volume: the proposed cost is unknown until a human decides.
        pricing.estimate(current, None),
        ["Detached does not mean disposable: content and snapshot policy unknown"],
        data_risk=True, reversible=False)  # fmt: skip


def nat_suspect(resource, prices):
    if resource["resource_type"] != "AWS::EC2::NatGateway":
        return None
    metrics, days = _window(resource)
    volume = metrics.get("bytes_out_14d")
    current = pricing.monthly(prices["nat_gateway_hourly"], prices)
    if volume is None or days < MIN_DAYS:
        return None
    if volume > 1_000_000:
        return None
    return OptimizationFinding(
        resource, "nat_gateway_low_traffic", "review_only",
        _evidence(resource, bytes_out_14d=volume, threshold_bytes=1_000_000),
        pricing.estimate(current, None),
        ["Low traffic may hide a rarely used but required egress path"], reversible=False)  # fmt: skip


def k8s_overrequested(resource, prices):
    if resource["resource_type"] != "Kubernetes::Workload":
        return None
    metrics, days = _window(resource)
    requested, used = metrics.get("cpu_request_cores"), metrics.get("cpu_usage_p95_cores")
    if requested is None or used is None or days < 7 or Decimal(str(requested)) <= 0:
        return None
    requested, used = Decimal(str(requested)), Decimal(str(used))
    if used / requested >= Decimal("0.3"):
        return None
    proposed_request = (used * Decimal("1.3")).quantize(Decimal("0.01"))
    unit = Decimal(prices["k8s_cpu_core_month"])
    return OptimizationFinding(
        resource, "k8s_cpu_overrequested", "rightsize_requests",
        _evidence(resource, cpu_request_cores=str(requested), cpu_usage_p95_cores=str(used),
                  utilization=str((used / requested).quantize(Decimal("0.001"))),
                  proposed_cpu_request_cores=str(proposed_request), headroom="p95 x 1.3",
                  cost_kind="allocated_estimate, not a billed AWS cost"),
        pricing.estimate(requested * unit, proposed_request * unit),
        ["Allocation estimate; node count may not shrink, so the bill may not change"])  # fmt: skip


DETECTORS = (ec2_underutilized, ebs_detached, nat_suspect, k8s_overrequested)


def detect(resources: list[dict], prices: dict) -> list[OptimizationFinding]:
    findings = []
    for resource in resources:
        for detector in DETECTORS:
            finding = detector(resource, prices)
            if finding:
                findings.append(finding)
    return findings
