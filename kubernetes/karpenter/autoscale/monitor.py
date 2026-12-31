#!/usr/bin/env python3
"""Read-only HPA and placement samples. Never print API objects or credentials."""
import argparse
from datetime import datetime, timezone
import json
import math
import re
import subprocess
import time

# AWS public on-demand Seoul list prices checked 2026-12-31. USD, excluding tax.
EC2 = 0.026
IPV4 = 0.005
GP3 = 0.0912
SNAPSHOT = 0.05
LABEL = "homelab.local/run"


def estimate(vm_seconds, volume_seconds, snapshot_seconds):
    for seconds in (vm_seconds, volume_seconds, snapshot_seconds):
        if not math.isfinite(seconds) or seconds < 0:
            raise ValueError("use non-negative aggregate seconds")
    return (vm_seconds * (EC2 + IPV4) / 3600 +
            8 * (volume_seconds * GP3 + snapshot_seconds * SNAPSHOT) / (730 * 3600))


def ready(obj):
    return any(c["type"] == "Ready" and c["status"] == "True"
               for c in obj.get("status", {}).get("conditions", []))


def sample(items, run):
    if not re.fullmatch(r"cpu-[0-9]{8}T[0-9]{6}Z-[a-f0-9]{8}", run):
        raise ValueError("invalid run")
    if any(x["metadata"].get("labels", {}).get(LABEL) != run for x in items):
        raise ValueError("unexpected owner")
    hpa, = [x for x in items if x["kind"] == "HorizontalPodAutoscaler"]
    deploy, = [x for x in items if x["kind"] == "Deployment"]
    pods = [x for x in items if x["kind"] == "Pod"]
    claims = [x for x in items if x["kind"] == "NodeClaim"]
    status = hpa.get("status", {})
    cpu = next((m["resource"]["current"].get("averageUtilization")
                for m in status.get("currentMetrics", [])
                if m.get("resource", {}).get("name") == "cpu"), None)
    warnings = []
    if cpu is None:
        warnings.append("NO_CPU_METRIC")
    if len(claims) > 1:
        warnings.append("EXTRA_CLAIM")
    if deploy["spec"].get("replicas", 1) > 2 or len(pods) > 2:
        warnings.append("EXTRA_REPLICA")
    if any(c.get("status") == "False" and c["type"] in ("AbleToScale", "ScalingActive")
           for c in status.get("conditions", [])):
        warnings.append("HPA_INACTIVE")
    return dict(cpu_percent=cpu, desired=status.get("desiredReplicas"),
                replicas=deploy["spec"].get("replicas", 1), ready=sum(map(ready, pods)),
                home_ready=sum(ready(p) and p["spec"].get("nodeName") == "minipc" for p in pods),
                cloud_ready=sum(ready(p) and bool(re.fullmatch("i-[a-f0-9]{17}",
                                p["spec"].get("nodeName", ""))) for p in pods),
                unscheduled=sum(not p["spec"].get("nodeName") for p in pods),
                claims=len(claims), claims_ready=sum(map(ready, claims)), warnings=warnings)


def observe(run):
    cmd = ["kubectl", "--context", "homelab", "-n", "karpenter-poc", "--request-timeout=10s", "get"]
    data = subprocess.check_output(
        cmd + ["hpa,deploy,pods,nodeclaims", "-l", LABEL + "=" + run, "-o", "json"],
        timeout=45, stderr=subprocess.DEVNULL)
    items = json.loads(data)["items"]
    row = sample(items, run)
    # A healthy aggregate can mask a Ready replica without metrics. Join by name
    # in the same namespace; the metrics API need not propagate workload labels.
    try:
        result = subprocess.check_output(cmd + ["pods.metrics.k8s.io", "-o", "json"],
                                         timeout=15, stderr=subprocess.DEVNULL)
        metrics = json.loads(result)["items"]
        if not isinstance(metrics, list):
            raise ValueError("invalid pod metrics")
        measured = {m["metadata"]["name"] for m in metrics
                    if m["containers"] and all(c.get("usage", {}).get("cpu") not in (None, "")
                                               for c in m["containers"])}
    except (OSError, subprocess.SubprocessError, ValueError, TypeError, KeyError, AttributeError):
        row["ready_missing_cpu"] = None
        row["warnings"].append("POD_METRICS_UNAVAILABLE")
    else:
        row["ready_missing_cpu"] = sum(p["metadata"]["name"] not in measured for p in items
                                       if p["kind"] == "Pod" and ready(p))
        if row["ready_missing_cpu"]:
            row["warnings"].append("MISSING_POD_CPU")
    return row


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("run")
    cli.add_argument("--samples", type=int, default=1)
    cli.add_argument("--interval", type=int, default=10)
    cli.add_argument("--seconds", nargs=3, type=float, metavar=("VM", "VOLUME", "SNAPSHOT"))
    args = cli.parse_args()
    if not 1 <= args.samples <= 360 or args.interval < 5:
        cli.error("use 1..360 samples, interval >= 5s")
    if args.seconds:
        print(json.dumps({"partial_usd": round(estimate(*args.seconds), 6)}), flush=True)
    if not re.fullmatch(r"cpu-[0-9]{8}T[0-9]{6}Z-[a-f0-9]{8}", args.run):
        cli.error("invalid run")
    for i in range(args.samples):
        if i:
            time.sleep(args.interval)
        row = observe(args.run)
        print(json.dumps(dict(time=datetime.now(timezone.utc).isoformat(), **row)), flush=True)
        if set(row["warnings"]) & {"EXTRA_CLAIM", "EXTRA_REPLICA"}:
            return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
