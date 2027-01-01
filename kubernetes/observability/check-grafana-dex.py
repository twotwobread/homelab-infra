"""Render both Grafana profiles offline using the CI-pinned chart."""
import configparser
from pathlib import Path
import subprocess
import sys

import jmespath
import yaml

ROOT = Path(__file__).resolve().parents[2]
VALUES = ROOT / "kubernetes/observability/monitoring"
CALLBACK = "https://nika.tail132c0e.ts.net:8443/grafana/login/generic_oauth"
dex = yaml.safe_load((ROOT / "auth/dex/config.yaml.example").read_text())
clients = {client["id"]: client for client in dex["staticClients"]}
assert "homelab-grafana" not in clients
[client] = yaml.safe_load((ROOT / "auth/dex/grafana-client.yaml.example").read_text())
assert client == {
    "id": "homelab-grafana", "name": "Homelab Grafana",
    "secretEnv": "GRAFANA_OIDC_CLIENT_SECRET", "redirectURIs": [CALLBACK],
}, "missing or incorrect confidential Grafana client"
assert clients["homelab-kubectl"]["public"] and clients["homelab-kubectl"]["redirectURIs"] == ["http://localhost:8000"]
assert clients["homelab-vault"]["secretEnv"] == "VAULT_OIDC_CLIENT_SECRET"
assert clients["homelab-vault"]["redirectURIs"] == ["https://<VAULT_DNS_NAME>:8200/ui/vault/auth/oidc/oidc/callback"]
assert dex["oauth2"]["pkce"] == {"enforce": True, "codeChallengeMethodsSupported": ["S256"]}


def render(active):
    cmd = ["helm", "template", "obs-monitor", sys.argv[1], "-n", "monitoring",
           "-f", str(VALUES / "values.yaml"), "--show-only", "charts/grafana/templates/configmap.yaml",
           "--show-only", "charts/grafana/templates/deployment.yaml"]
    if active:
        cmd.extend(["-f", str(VALUES / "grafana-dex.yaml")])
    docs = {doc["kind"]: doc for doc in yaml.safe_load_all(subprocess.check_output(cmd))}
    ini = configparser.ConfigParser(interpolation=None)
    ini.read_string(docs["ConfigMap"]["data"]["grafana.ini"])
    pod = docs["Deployment"]["spec"]["template"]["spec"]
    aliases = [{"ip": "10.42.0.1", "hostnames": ["nika.tail132c0e.ts.net"]}]
    assert pod.get("hostAliases", []) == (aliases if active else [])
    assert not pod.get("hostNetwork", False)
    containers = pod["containers"]
    container = next(c for c in containers if c["name"] == "grafana")
    return ini, {entry["name"]: entry for entry in container["env"]}


for active in (False, True):
    ini, env = render(active)
    for var, key in [("USER", "admin-user"), ("PASSWORD", "admin-password")]:
        assert env["GF_SECURITY_ADMIN_" + var]["valueFrom"]["secretKeyRef"] == {"name": "obs-grafana", "key": key}
    assert not ini["auth.anonymous"].getboolean("enabled")
    if not active:
        assert "auth.generic_oauth" not in ini and "obs-grafana-dex" not in str(env)
        continue

    oauth = ini["auth.generic_oauth"]
    assert not ini["auth"].getboolean("oauth_allow_insecure_email_lookup")
    assert oauth.getboolean("allow_sign_up") and "openid" in oauth["scopes"].split()
    assert not oauth.get("org_mapping") and not oauth.getboolean("skip_org_role_sync", fallback=False)
    assert ini["server"]["root_url"] + "login/generic_oauth" == CALLBACK
    assert not ini["server"].getboolean("serve_from_sub_path")
    assert ini["security"].getboolean("cookie_secure")
    assert not ini["auth"].getboolean("disable_login_form") and not oauth.getboolean("auto_login")
    assert oauth["client_id"] == "homelab-grafana"
    assert all(oauth.getboolean(key) for key in ("enabled", "use_pkce", "validate_id_token", "role_attribute_strict"))
    assert not oauth.getboolean("tls_skip_verify_insecure") and not oauth.getboolean("allow_assign_grafana_admin")
    for key, path in [("auth_url", "auth"), ("token_url", "token"), ("api_url", "userinfo"), ("jwk_set_url", "keys")]:
        assert oauth[key] == "https://${DEX_DNS_NAME}:8443/" + path
    for key, var in [("client-secret", "GF_AUTH_GENERIC_OAUTH_CLIENT_SECRET"), ("approved-sub", "DEX_APPROVED_SUB"),
                     ("dex-dns-name", "DEX_DNS_NAME")]:
        assert env[var]["valueFrom"]["secretKeyRef"] == {"name": "obs-grafana-dex", "key": key}
    for approved in ["approved", ""]:
        expr = oauth["role_attribute_path"].replace("${DEX_APPROVED_SUB}", approved)
        for sub in ["approved", "approved2", "", None]:
            claims = {"sub": sub} if sub is not None else {}
            assert jmespath.search(expr, claims) == ("Viewer" if approved and sub == approved else "")
print("PASS: base and active Grafana renders, Dex clients, single-subject role mapping")
