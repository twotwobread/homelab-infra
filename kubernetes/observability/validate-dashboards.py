"""Verify sidecar discovery and panel integrity after Helm tpl evaluation."""
import json
import re
import subprocess
import sys
from pathlib import Path

import yaml

values = Path(__file__).resolve().parent / "monitoring/values.yaml"
output = subprocess.check_output([
    "helm", "template", "obs-monitor", sys.argv[1], "-n", "monitoring",
    "-f", str(values), "--show-only", "templates/extra-objects.yaml",
], text=True)
expected = {"homelab-overview", "homelab-hybrid", "homelab-karpenter", "homelab-observability"}
found = set()
jobs = {
    job["job_name"]: job
    for job in yaml.safe_load(values.read_text())["prometheus"]["prometheusSpec"]["additionalScrapeConfigs"]
}
scrape_metrics = set()

for obj in yaml.safe_load_all(output):
    if obj["kind"] != "ConfigMap":
        continue
    for key, content in obj.get("data", {}).items():
        if not key.endswith(".json"):
            continue
        board = json.loads(content)
        uid = board["uid"]
        assert uid not in found, uid
        found.add(uid)
        assert obj["metadata"]["namespace"] == "monitoring"
        assert obj["metadata"]["labels"]["grafana_dashboard"] == "1"
        if uid == "homelab-observability":
            storage, = (panel for panel in board["panels"] if panel["title"] == "Storage PVC utilization")
            target, = storage["targets"]
            selector, = re.findall(r'persistentvolumeclaim=~"([^"]+)"', target["expr"])
            for claim in ("prometheus-obs-monitor-db-0", "data-tempo-0", "data-loki-0"):
                assert re.fullmatch(selector, claim), f"Storage PVC utilization omits {claim}"
            assert not re.fullmatch(selector, "unrelated-0"), selector
        if uid in expected:
            panels = board["panels"]
            assert panels and len({p["id"] for p in panels}) == len(panels)
            for panel in panels:
                assert panel["targets"] and panel["fieldConfig"]["defaults"]["unit"]
                assert all(t["expr"] and t["legendFormat"] for t in panel["targets"])
                for target in panel["targets"]:
                    for metric, job in re.findall(r'(\w+)\{job="(otel-gateway|loki|tempo)"\}', target["expr"]):
                        rule, = jobs[job]["metric_relabel_configs"]
                        assert rule["source_labels"] == ["__name__"] and rule["action"] == "keep"
                        assert re.fullmatch(rule["regex"], metric), (job, metric)
                        scrape_metrics.add(metric)
assert {"otelcol_receiver_accepted_spans", "otelcol_receiver_refused_spans",
        "otelcol_exporter_send_failed_spans", "otelcol_exporter_send_failed_log_records",
        "loki_distributor_lines_received_total", "loki_discarded_samples_total",
        "tempo_ingester_blocks_flushed_total", "tempo_ingester_failed_flushes_total"} <= scrape_metrics
assert expected | {"homelab-autoscaling"} <= found, sorted(expected - found)
print("PASS: four dashboards and existing autoscaling dashboard rendered")
