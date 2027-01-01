"""Render the manual tunnel candidate to stdout using local kustomize."""
import argparse
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import uuid

parser = argparse.ArgumentParser()
parser.add_argument("hostname")
parser.add_argument("tunnel_id", type=uuid.UUID)
args = parser.parse_args()
host = args.hostname
label = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
if len(host) > 253 or not re.fullmatch(rf"(?:{label}\.)+[a-z][a-z0-9-]*[a-z0-9]", host):
    parser.error("supply one lowercase DNS hostname")
if any(len(part) > 63 for part in host.split(".")):
    parser.error("DNS label exceeds 63 characters")

config = {
    "tunnel": str(args.tunnel_id),
    "credentials-file": "/etc/credentials/credentials.json",
    "ingress": [
        {"hostname": host, "path": r"^/(health|ready)(/|$)|//|/\.{1,2}(/|$)|\\|[%;]", "service": "http_status:404"},
        {"hostname": host, "service": "http://chit-api.chit-prod.svc.cluster.local:80"},
        {"service": "http_status:404"},
    ],
}
with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    shutil.copy(Path(__file__).with_name("deployment.yaml"), root)
    (root / "config.yml").write_text(json.dumps(config, indent=2))
    (root / "kustomization.yaml").write_text(
        "namespace: chit-prod\nresources: [deployment.yaml]\n"
        "configMapGenerator:\n- name: chit-cloudflared\n  files: [config.yml]\n"
    )
    subprocess.run(["kubectl", "kustomize", tmp], check=True)
