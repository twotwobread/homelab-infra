#!/usr/bin/env python3
"""Render a closed CPU trial. No Kubernetes or AWS API access."""
import argparse
import base64
import gzip
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re

import yaml

ROOT = Path(__file__).resolve().parents[1]
POOL = "homelab-cpu-poc"
IMAGE = "docker.io/library/busybox:1.37@sha256:aa0fa572d0630601cc88d8f42cd617c4703cef2448bef4a1dbfdcd7c64c39e8a"
# Only consume the reviewed, immutable launch and test definitions.
REVIEWED = {
    "workers/nodeclass.yaml": "50c7bbc5bb06f83430e9260c191f42e5d721ce4849856fe42b83b07912bab635",
    "workers/nodepool.yaml": "4320224806205882a4d82083dc61b8ebccea1ae744d65dc88bd0f832e4899440",
    "tests/pod.yaml": "f4b8d49473471fa42cc1f890e31a52e72e9abd9ee94f26aef4840484b66cb8fa",
}


def template(key, run):
    raw = (ROOT / key).read_bytes()
    if hashlib.sha256(raw).hexdigest() != REVIEWED[key]:
        raise ValueError("review amended trial templates before use")
    obj = yaml.safe_load(raw)
    obj["metadata"]["labels"] = {"homelab.local/run": run}
    return obj


OLD_SHA = "4a05eb6a51fc8145d801cee25ea25e524fbeb5633f9a1e9bd9f8b4dfef1a54ac"
NEW_SHA = "b7d730ecfd3d476755db2ebb0f202276ad948c50fbc7dfc1cc97c3abaecf9228"


def refresh_script():
    raw = (ROOT / "bootstrap/bootstrap.py").read_bytes()
    if hashlib.sha256(raw).hexdigest() != NEW_SHA:
        raise ValueError("review bootstrap revision before embedding")
    payload = base64.encodebytes(gzip.compress(raw, mtime=0)).decode()
    script = f"""#!/bin/bash
set -euo pipefail
set +x
umask 077
cd /usr/local/libexec
file=homelab-worker.py
[[ $EUID == 0 && -f "$file" && ! -L "$file" && -x ./homelab-worker-bootstrap ]]
echo '{OLD_SHA}  homelab-worker.py' | sha256sum --check --status
tmp=$(mktemp .worker.XXXXXXXX)
trap 'rm -f -- "$tmp"' EXIT
base64 -d <<'PAYLOAD' | gzip -d > "$tmp"
{payload}PAYLOAD
echo "{NEW_SHA}  $tmp" | sha256sum --check --status
chown root:root "$tmp"
chmod 0755 "$tmp"
mv -fT -- "$tmp" "$file"
trap - EXIT
exec /usr/local/libexec/homelab-worker-bootstrap
"""
    if len(script.encode()) >= 16384:
        raise ValueError("EC2 user data too large")
    return script


def render(ami, subnet, sg, run, refresh_bootstrap=False):
    for prefix, value in (("ami", ami), ("subnet", subnet), ("sg", sg)):
        if not re.fullmatch(prefix + "-[0-9a-f]{17}", value) or value.endswith("0" * 17):
            raise ValueError("invalid launch identifier")
    match = re.fullmatch(r"cpu-([0-9]{8}T[0-9]{6}Z)-[0-9a-f]{8}", run)
    if not match:
        raise ValueError("invalid CPU run ID")
    datetime.strptime(match[1], "%Y%m%dT%H%M%SZ")
    nodeclass = template("workers/nodeclass.yaml", run)
    spec = nodeclass["spec"]
    if refresh_bootstrap:
        spec["userData"] = refresh_script()
    spec["amiSelectorTerms"] = [{"id": ami}]
    spec["subnetSelectorTerms"] = [{"id": subnet}]
    spec["securityGroupSelectorTerms"] = [{"id": sg}]
    spec["blockDeviceMappings"][0]["deviceName"] = "/dev/sda1"
    spec["tags"] = {"HomelabRun": run, "HomelabPool": POOL,
                    "HomelabExperiment": "karpenter-single-cpu"}

    pool = template("workers/nodepool.yaml", run)
    pool["spec"]["limits"] = {"cpu": "0", "memory": "0Gi"}
    pool["spec"]["disruption"]["budgets"] = [{"nodes": "0"}]
    pool["spec"]["template"]["metadata"]["labels"]["homelab.local/run"] = run

    pod = template("tests/pod.yaml", run)
    spec = pod["spec"]
    spec["nodeSelector"].update({"kubernetes.io/os": "linux", "kubernetes.io/arch": "amd64",
                                 "homelab.local/run": run})
    spec["enableServiceLinks"] = False
    spec["securityContext"].update(runAsGroup=65534, fsGroup=65534)
    spec["volumes"] = [{"name": "web", "emptyDir": {"medium": "Memory", "sizeLimit": "1Mi"}}]
    server, = spec["containers"]
    server.update(name="http", image=IMAGE,
                  command=["/bin/sh", "-ec"],
                  args=['echo "$RUN_ID" > /tmp/index.html; exec httpd -f -p 8080 -h /tmp'],
                  env=[{"name": "RUN_ID", "value": run}],
                  volumeMounts=[{"name": "web", "mountPath": "/tmp"}],
                  ports=[{"name": "http", "containerPort": 8080}],
                  readinessProbe={"httpGet": {"path": "/", "port": "http"}, "periodSeconds": 3})
    return {"nodeclass.json": nodeclass, "nodepool.json": pool, "pod.json": pod}


def write(out, objects):
    if not out.is_absolute() or out.parent.resolve(strict=True) != out.parent:
        raise ValueError("use a new absolute path under an existing canonical directory")
    out.mkdir(mode=0o700)
    for name, obj in objects.items():
        with (out / name).open("x") as stream:
            os.fchmod(stream.fileno(), 0o600)
            json.dump(obj, stream, indent=2)
            stream.write("\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    for option in ("ami", "subnet", "sg", "run"):
        parser.add_argument("--" + option, required=True)
    parser.add_argument("--refresh-bootstrap", action="store_true")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    try:
        write(args.out, render(args.ami, args.subnet, args.sg, args.run, args.refresh_bootstrap))
    except (OSError, ValueError, yaml.YAMLError):
        parser.exit(1, "Render failed. Do not use partial output.\n")
    print("Rendered three private JSON files. Pool closed. No API calls made.")


if __name__ == "__main__":
    main()
