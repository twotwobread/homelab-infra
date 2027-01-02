"""Review each short-lived SA token using the same token as the API credential."""
import http.client
import json
import os
import ssl
import subprocess
import sys
from urllib.parse import urlsplit

audience = "https://kubernetes.default.svc.cluster.local"
api = urlsplit(os.environ["K3S_API"])
if api.scheme != "https" or not api.hostname or api.username or api.path not in ("", "/") or api.query or api.fragment:
    sys.exit("K3S_API must be an HTTPS origin")
tls = ssl.create_default_context(cafile=os.environ["K3S_CA"])
for name in ("chit-api-sync", "chit-ghcr-sync"):
    jwt = subprocess.check_output([
        "kubectl", "--context", os.environ["KUBE_CONTEXT"], "-n", "chit-prod", "create", "token",
        name, "--duration=10m", "--audience", audience
    ], text=True).strip()
    request = {"apiVersion": "authentication.k8s.io/v1", "kind": "TokenReview",
               "spec": {"token": jwt, "audiences": [audience]}}
    conn = http.client.HTTPSConnection(api.hostname, api.port, context=tls, timeout=10)
    conn.request("POST", "/apis/authentication.k8s.io/v1/tokenreviews", json.dumps(request),
                 {"Authorization": "Bearer " + jwt, "Content-Type": "application/json"})
    response = conn.getresponse()
    if response.status != 201:
        sys.exit(f"{name}: TokenReview HTTP {response.status}")
    status = json.load(response)["status"]
    conn.close()
    if (status.get("authenticated") is not True or audience not in status.get("audiences", [])
            or status.get("user", {}).get("username") != f"system:serviceaccount:chit-prod:{name}"):
        sys.exit(f"{name}: identity or audience mismatch")
    print(f"{name}: TokenReview passed")
