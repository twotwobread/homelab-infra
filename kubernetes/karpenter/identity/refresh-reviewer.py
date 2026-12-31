"""Refresh only the TokenReview credential. No token or response body is logged."""
import datetime
import json
from pathlib import Path
import ssl
import sys
from urllib.error import HTTPError
from urllib.request import HTTPSHandler, HTTPRedirectHandler, ProxyHandler, Request, build_opener


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def post(url, data, headers, ca=None):
    ctx = ssl.create_default_context(cafile=ca)
    client = build_opener(ProxyHandler({}), HTTPSHandler(context=ctx), NoRedirect())
    req = Request(url, data=json.dumps(data).encode(),
                  headers={"Content-Type": "application/json", **headers})
    with client.open(req, timeout=10) as resp:
        return json.load(resp) if resp.status != 204 else {}


def refresh():
    vault = "https://nika.tail132c0e.ts.net:8200/v1/auth/karpenter-controller-kubernetes"
    api = "https://172.30.1.70:6443"
    jwt = Path("/identity/vault").read_text()
    auth = post(vault + "/login", {"role": "refresh-reviewer", "jwt": jwt}, {})
    path = "/api/v1/namespaces/cert-manager/serviceaccounts/karpenter-controller-reviewer/token"
    sa = Path("/identity/api").read_text()
    ca = Path("/identity/ca.crt")
    status = post(api + path, {
        "kind": "TokenRequest", "apiVersion": "authentication.k8s.io/v1",
        "spec": {"expirationSeconds": 259200}
    }, {"Authorization": "Bearer " + sa}, str(ca))["status"]
    expiry = datetime.datetime.fromisoformat(status["expirationTimestamp"])
    if expiry - datetime.datetime.now(datetime.timezone.utc) < datetime.timedelta(hours=48):
        raise ValueError("unexpected duration")
    post(vault + "/config", {
        "kubernetes_host": api, "kubernetes_ca_cert": ca.read_text(),
        "disable_local_ca_jwt": True, "token_reviewer_jwt": status["token"]
    }, {"X-Vault-Token": auth["auth"]["client_token"]})
    print("reviewer renewed until", expiry.isoformat())


try:
    refresh()
except HTTPError as err:
    sys.exit("refresh failed at " + err.url.split("/")[-1] + " HTTP " + str(err.code))
except Exception as err:
    sys.exit("refresh failed: " + type(err).__name__)
