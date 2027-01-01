#!/usr/bin/env python3
"""Offline, one-run HPA experiment. Always render closed provisioning limits."""
import argparse
import os
import re
from pathlib import Path
import sys

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from trial import render as trial

NAME = "cpu-web"
NS = "karpenter-poc"
IMAGE = "docker.io/library/python:3.13-slim-bookworm@sha256:e7eb637a371cde6969075753238611dfda78dc9eeea4b5790708ebf4f1addee7"
# A single request consumes a fixed amount of process CPU, independent of throttling.
SERVER = """import os
import re
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

body = os.environ["RUN_ID"].encode()

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path == "/work":
            end = time.process_time() + 0.03
            while time.process_time() < end:
                pass
        elif self.path != "/":
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

HTTPServer(("0.0.0.0", 8080), Handler).serve_forever()
"""


def render(ami, subnet, sg, run):
    docs = trial.render(ami, subnet, sg, run)
    docs["nodepool.json"]["spec"]["disruption"]["budgets"] = [{"nodes": "1"}]
    owner = {"homelab.local/run": run}
    labels = {**owner, "app.kubernetes.io/name": NAME}
    selector = {"matchLabels": labels}
    meta = {"name": NAME, "namespace": NS, "labels": labels}

    # Only one eligible amd64 node at home. No cloud-only label on the first replica.
    pod = docs.pop("pod.json")["spec"]
    pod["restartPolicy"] = "Always"
    pod["nodeSelector"] = {"kubernetes.io/os": "linux", "kubernetes.io/arch": "amd64"}
    pod["affinity"] = {"podAntiAffinity": {
        "requiredDuringSchedulingIgnoredDuringExecution": [
            {"topologyKey": "kubernetes.io/hostname", "labelSelector": selector}
        ]
    }}
    del pod["volumes"]
    http, = pod["containers"]
    del http["volumeMounts"]
    http.update(image=IMAGE, command=["python3", "-I", "-B", "-c"], args=[SERVER])
    http["resources"]["limits"] = {"cpu": "400m", "memory": "64Mi"}
    http["readinessProbe"]["timeoutSeconds"] = 2

    docs["ns.json"] = dict(apiVersion="v1", kind="Namespace", metadata=dict(
        name=NS, labels={**owner, "pod-security.kubernetes.io/enforce": "restricted"}))
    docs["deployment.json"] = dict(apiVersion="apps/v1", kind="Deployment", metadata=meta, spec=dict(
        selector=selector, strategy={"type": "Recreate"},
        template=dict(metadata={"labels": labels}, spec=pod)))
    docs["service.json"] = dict(apiVersion="v1", kind="Service", metadata=meta, spec=dict(
        type="ClusterIP", selector=labels, ports=[dict(name="http", port=8080, targetPort="http")]))
    docs["hpa.json"] = dict(apiVersion="autoscaling/v2", kind="HorizontalPodAutoscaler",
                            metadata=meta, spec=dict(
        scaleTargetRef=dict(apiVersion="apps/v1", kind="Deployment", name=NAME),
        minReplicas=1, maxReplicas=2, behavior=dict(scaleDown=dict(stabilizationWindowSeconds=60)),
        metrics=[dict(type="Resource", resource=dict(
            name="cpu", target=dict(type="Utilization", averageUtilization=60)))]))
    return docs


def serving(ami, subnet, sg):
    """Render design-only capacity. The trial IAM grant cannot launch this pool."""
    name = "homelab-cpu-serving"
    labels = {"homelab.local/workload": "cpu-serving"}
    pool = trial.template("workers/nodepool.yaml", None)
    nodeclass = trial.template("workers/nodeclass.yaml", None)
    for obj in (pool, nodeclass):
        obj["metadata"] = {"name": name, "labels": labels}
    spec = nodeclass["spec"]
    for prefix, value, key in (("ami", ami, "amiSelectorTerms"),
                               ("subnet", subnet, "subnetSelectorTerms"),
                               ("sg", sg, "securityGroupSelectorTerms")):
        if not re.fullmatch(prefix + "-[0-9a-f]{17}", value) or value.endswith("0" * 17):
            raise ValueError("invalid launch identifier")
        spec[key] = [{"id": value}]
    spec["blockDeviceMappings"][0]["deviceName"] = "/dev/sda1"
    spec["tags"] = {"HomelabPool": name}
    template = pool["spec"]["template"]
    template["metadata"]["labels"] = labels
    template["spec"]["nodeClassRef"]["name"] = name
    template["spec"]["taints"] = [dict(key="homelab.local/workload", value="cpu-serving",
                                       effect="NoSchedule")]
    pool["spec"]["limits"] = {"cpu": "0", "memory": "0Gi"}
    pool["spec"]["disruption"]["budgets"] = [{"nodes": "1"}]
    return {"nodeclass.json": nodeclass, "nodepool.json": pool}


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--profile", choices=["trial", "serving"], default="trial")
    parser.add_argument("--run")
    for key in ("ami", "subnet", "sg"):
        parser.add_argument("--" + key, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    try:
        if args.profile == "serving":
            if args.run is not None:
                parser.error("serving must not receive a trial run")
            docs = serving(args.ami, args.subnet, args.sg)
        else:
            if not args.run:
                parser.error("trial requires --run")
            docs = render(args.ami, args.subnet, args.sg, args.run)
        trial.write(args.out, docs)
    except (OSError, ValueError, yaml.YAMLError):
        parser.exit(1, "Render failed. Discard partial output.\n")


if __name__ == "__main__":
    main()
