"""Exercise the rendered ingress with the pinned image and networking disabled."""
import argparse
from pathlib import Path
import subprocess
import sys
import tempfile

import yaml

here = Path(__file__).resolve().parent
parser = argparse.ArgumentParser()
parser.add_argument("hostname", nargs="?", default="chit.example.invalid")
host = parser.parse_args().hostname
tunnel = "00000000-0000-4000-8000-000000000001"


def render(hostname):
    return subprocess.run([sys.executable, here / "render.py", hostname, tunnel],
                          capture_output=True, text=True)


for invalid in ("*.example.invalid", "", "https://chit.example.invalid"):
    assert render(invalid).returncode != 0

result = render(host)
result.check_returncode()
config, deployment = yaml.safe_load_all(result.stdout)
assert [config["kind"], deployment["kind"]] == ["ConfigMap", "Deployment"]
assert all(obj["metadata"]["namespace"] == "chit-prod" for obj in (config, deployment))
pod = deployment["spec"]["template"]["spec"]
assert pod["volumes"][0]["configMap"]["name"] == config["metadata"]["name"]
assert pod["volumes"][1]["secret"]["secretName"] == "chit-tunnel-credentials"
image = pod["containers"][0]["image"]
assert "@sha256:" in image
with tempfile.TemporaryDirectory() as tmp:
    candidate = Path(tmp) / "config.yml"
    candidate.write_text(config["data"]["config.yml"])
    candidate.chmod(0o444)
    cli = ["docker", "run", "--rm", "--pull=never", "--network=none",
           "--user=65532:65532", "--cap-drop=ALL", "--read-only",
           "--security-opt=no-new-privileges", "-v", f"{candidate}:/config.yml:ro",
           image, "tunnel", "--config", "/config.yml", "ingress"]
    subprocess.run(cli + ["validate"], check=True)
    origin = "http://chit-api.chit-prod.svc.cluster.local:80"
    for url, service in [
        (f"{host}/api", origin), (f"{host}/health?probe=1", "http_status:404"),
        (f"{host}/ready", "http_status:404"), (f"{host}/ready/", "http_status:404"),
        (f"{host}/a/../health", "http_status:404"), (f"{host}//ready", "http_status:404"),
        (f"{host}/%68ealth", "http_status:404"), (f"other.{host}/api", "http_status:404"),
    ]:
        output = subprocess.check_output(cli + ["rule", "https://" + url], text=True)
        assert f"service: {service}" in output, output
        print(url, service)
