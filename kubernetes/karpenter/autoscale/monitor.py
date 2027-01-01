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


STOP = {"EXTRA_CLAIM", "EXTRA_REPLICA"}
QUERY_ERRORS = (OSError, subprocess.SubprocessError, ValueError, TypeError, KeyError, AttributeError)
MAX_AGE = 45  # Three 15-second collection periods.


def timestamp(metric):
    try:
        ts = datetime.fromisoformat(metric["timestamp"].replace("Z", "+00:00"))
        if ts.tzinfo is not None:
            return ts
    except (ValueError, KeyError, TypeError, AttributeError):
        pass
    return None


class Rounds:
    """Count distinct complete CPU collections for the same Ready pods."""
    def __init__(self):
        self.previous = {}
        self.count = 0

    def update(self, stamps):
        if not stamps:
            self.previous = {}
            self.count = 0
        elif (stamps.keys() != self.previous.keys() or
              any(not 0 <= (t - self.previous[k]).total_seconds() <= MAX_AGE
                  for k, t in stamps.items())):
            self.previous = stamps
            self.count = 1
        elif all(t > self.previous[k] for k, t in stamps.items()):
            self.previous = stamps
            self.count += 1
        return self.count


def observe(run, rounds=None):
    cmd = ["kubectl", "--context", "homelab", "-n", "karpenter-poc", "--request-timeout=10s", "get"]
    data = subprocess.check_output(
        cmd + ["hpa,deploy,pods,nodeclaims", "-l", LABEL + "=" + run, "-o", "json"],
        timeout=45, stderr=subprocess.DEVNULL)
    items = json.loads(data)["items"]
    row = sample(items, run)
    rounds = rounds or Rounds()
    row.update(ready_missing_cpu=None, ready_stale_cpu=None, cpu_rounds=0)
    if STOP.intersection(row["warnings"]):
        return row
    # A healthy aggregate can mask a Ready replica without metrics. Join by name
    # in the same namespace; the metrics API need not propagate workload labels.
    try:
        result = subprocess.check_output(cmd + ["pods.metrics.k8s.io", "-o", "json"],
                                         timeout=15, stderr=subprocess.DEVNULL)
        metrics = json.loads(result)["items"]
        if not isinstance(metrics, list):
            raise ValueError("invalid pod metrics")
        measured = {m["metadata"]["name"]: timestamp(m) for m in metrics
                    if m["containers"] and all(c.get("usage", {}).get("cpu") not in (None, "")
                                               for c in m["containers"])}
    except QUERY_ERRORS:
        rounds.update({})
        row["warnings"].append("POD_METRICS_UNAVAILABLE")
        return row
    now = datetime.now(timezone.utc)
    names = {p["metadata"]["name"] for p in items if p["kind"] == "Pod" and ready(p)}
    stamps = {n: measured[n] for n in names if n in measured}
    row["ready_missing_cpu"] = len(names) - len(stamps)
    row["ready_stale_cpu"] = sum(ts is None or not -5 <= (now - ts).total_seconds() <= MAX_AGE
                                 for ts in stamps.values())
    if row["ready_missing_cpu"]:
        row["warnings"].append("MISSING_POD_CPU")
    if row["ready_stale_cpu"]:
        row["warnings"].append("STALE_POD_CPU")
    complete = not row["ready_missing_cpu"] and not row["ready_stale_cpu"]
    row["cpu_rounds"] = rounds.update(stamps if complete else {})
    return row


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("run")
    cli.add_argument("--samples", type=int, default=1)
    cli.add_argument("--interval", type=int, default=10)
    cli.add_argument("--seconds", nargs=3, type=float, metavar=("VM", "VOLUME", "SNAPSHOT"))
    cli.add_argument("--retries", type=int, choices=(0, 1), default=1)
    args = cli.parse_args()
    if not 1 <= args.samples <= 360 or args.interval < 5:
        cli.error("use 1..360 samples, interval >= 5s")
    if args.seconds:
        try:
            cost = estimate(*args.seconds)
        except ValueError:
            cli.error("use finite non-negative durations")
        print(json.dumps({"partial_usd": round(cost, 6)}), flush=True)
    if not re.fullmatch(r"cpu-[0-9]{8}T[0-9]{6}Z-[a-f0-9]{8}", args.run):
        cli.error("invalid run")
    rounds = Rounds()
    for i in range(args.samples):
        if i:
            time.sleep(args.interval)
        for attempt in range(args.retries + 1):
            if attempt:
                time.sleep(1)
            try:
                row = observe(args.run, rounds)
            except QUERY_ERRORS:
                rounds.update({})
                row = {"warnings": ["OBSERVATION_UNAVAILABLE"], "cpu_rounds": 0}
            if STOP.intersection(row["warnings"]):
                code = 2
                break
            if not {"OBSERVATION_UNAVAILABLE", "POD_METRICS_UNAVAILABLE"}.intersection(row["warnings"]):
                code = 0
                break
            code = 1
        print(json.dumps(dict(time=datetime.now(timezone.utc).isoformat(), retries=attempt, **row)), flush=True)
        if code:
            return code
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
