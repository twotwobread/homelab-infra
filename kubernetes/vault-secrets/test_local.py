"""Offline cluster regression, using only synthetic inputs and local renderers."""
import base64
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from urllib.parse import parse_qs, unquote, urlsplit

import jsonschema
import yaml

from supply import api_fields, ghcr_fields

ROOT = Path(__file__).resolve().parent
HELM = os.environ.get("HELM", "helm")


class LocalContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        chart = subprocess.check_output([ROOT / "operator.sh", "render"])
        cls.operator = [o for o in yaml.safe_load_all(chart) if o]
        resources = yaml.safe_load_all(subprocess.check_output(["kubectl", "kustomize", ROOT / "sync"]))
        cls.resources = {(o["kind"], o["metadata"]["name"]): o for o in resources}

    def test_operator(self):
        dep, = [o for o in self.operator if o["kind"] == "Deployment"]
        pod = dep["spec"]["template"]["spec"]
        self.assertEqual(dep["metadata"]["namespace"], "vault-secrets-operator-system")
        self.assertEqual(pod.get("nodeSelector"), {"kubernetes.io/hostname": "minipc"})
        self.assertEqual(pod["hostAliases"], [{"ip": "100.64.29.60", "hostnames": ["nika.tail132c0e.ts.net"]}])
        manager, = [c for c in pod["containers"] if c["name"] == "manager"]
        self.assertIn("--client-cache-persistence-model=none", manager["args"])
        self.assertIn("--global-transformation-options=exclude-raw", manager["args"])
        self.assertEqual(manager["image"], "hashicorp/vault-secrets-operator:1.0.1")
        self.assertFalse(any(o["kind"] in ("VaultAuth", "VaultConnection") for o in self.operator))

    def test_schemas_and_identity(self):
        schemas = {o["spec"]["names"]["kind"]: o["spec"]["versions"][0]["schema"]["openAPIV3Schema"]
                   for o in self.operator if o["kind"] == "CustomResourceDefinition"}
        for (kind, _), obj in self.resources.items():
            if kind in schemas:
                jsonschema.validate(obj, schemas[kind])
            if not kind.startswith("Cluster"):
                self.assertEqual(obj["metadata"]["namespace"], "chit-prod")
        role = self.resources["ClusterRole", "homelab-chit-tokenreview"]
        self.assertEqual(role["rules"], [{"apiGroups": ["authentication.k8s.io"],
                                         "resources": ["tokenreviews"], "verbs": ["create"]}])
        self.assertEqual(self.resources["VaultConnection", "chit-vault"]["spec"],
                         {"address": "https://nika.tail132c0e.ts.net:8200", "skipTLSVerify": False})
        subjects = self.resources["ClusterRoleBinding", "homelab-chit-tokenreview"]["subjects"]
        self.assertCountEqual(subjects, [{"kind": "ServiceAccount", "namespace": "chit-prod",
                                         "name": f"chit-{s}-sync"} for s in ("api", "ghcr")])
        for scope in ("api", "ghcr"):
            name = f"chit-{scope}-sync"
            self.assertIs(self.resources["ServiceAccount", name]["automountServiceAccountToken"], False)
            role = json.loads((ROOT / "vault" / f"{name}.json").read_text())
            auth = self.resources["VaultAuth", name]["spec"]
            self.assertEqual(auth["mount"], "homelab-k8s")
            self.assertEqual(auth["vaultConnectionRef"], "chit-vault")
            self.assertEqual(auth["kubernetes"]["role"], name)
            self.assertEqual(auth["kubernetes"]["tokenExpirationSeconds"], 600)
            self.assertEqual(auth["kubernetes"]["audiences"], [role["audience"]])
            self.assertEqual(auth["kubernetes"]["serviceAccount"], name)
            self.assertEqual(role["bound_service_account_names"], [name])
            self.assertEqual(role["bound_service_account_namespaces"], ["chit-prod"])
            self.assertEqual(role["token_policies"], [name])
            self.assertIs(role["token_no_default_policy"], True)
            self.assertEqual((role["token_type"], role["token_ttl"], role["token_max_ttl"]), ("batch", "60s", "60s"))
            policy = (ROOT / "vault" / f"{name}.hcl").read_text().split()
            self.assertEqual(policy, ["path", f'"homelab-chit/data/prod/{scope}"', "{", "capabilities", "=", '["read"]', "}"])
            vss = self.resources["VaultStaticSecret", name]["spec"]
            self.assertEqual(vss["vaultAuthRef"], name)
            dest = vss["destination"]
            expected = ("chit-api-runtime", "Opaque") if scope == "api" else ("chit-ghcr-pull", "kubernetes.io/dockerconfigjson")
            self.assertEqual((dest["name"], dest["type"]), expected)
            self.assertEqual((vss["mount"], vss["type"]), ("homelab-chit", "kv-v2"))
            self.assertEqual(vss["path"], f"prod/{scope}")
            self.assertTrue(vss["hmacSecretData"])
            self.assertEqual(vss.get("rolloutRestartTargets", []),
                             [{"kind": "Deployment", "name": "chit-api"}] if scope == "api" else [])

    def render_fields(self, scope, fields):
        transform = self.resources["VaultStaticSecret", f"chit-{scope}-sync"]["spec"]["destination"]["transformation"]
        self.assertTrue(transform["excludeRaw"])
        self.assertEqual(transform["excludes"], [".*"])
        with tempfile.TemporaryDirectory() as tmp:
            chart = Path(tmp)
            (chart / "templates").mkdir()
            (chart / "Chart.yaml").write_text("apiVersion: v2\nname: fixture\nversion: 0.1.0\n")
            (chart / "values.yaml").write_text(yaml.safe_dump({"Secrets": fields}))
            outputs = {}
            for key, template in transform["templates"].items():
                (chart / "templates" / "test.yaml").write_text(
                    'apiVersion: v1\nkind: ConfigMap\nmetadata: {name: fixture}\ndata:\n  value: |-\n    '
                    '{{ with .Values }}' + template["text"] + '{{ end }}')
                output = subprocess.run([HELM, "template", "fixture", chart], capture_output=True, check=True)
                outputs[key] = yaml.safe_load(output.stdout)["data"]["value"]
            return outputs

    def test_templates(self):
        fields = {"DATABASE_URL": "db-fixture", "AUTH_TOKEN_SECRET": "key-fixture"}
        self.assertEqual(self.render_fields("api", dict(fields, extra="excluded")), fields)
        ghcr = self.render_fields("ghcr", {"username": "fixture", "token": "synthetic", "other": "excluded"})
        self.assertEqual(set(ghcr), {".dockerconfigjson"})
        self.assertEqual(json.loads(ghcr[".dockerconfigjson"]), {"auths": {"ghcr.io": {
            "username": "fixture", "auth": base64.b64encode(b"fixture:synthetic").decode()}}})
        for scope, fields in [("api", {"DATABASE_URL": "db"}), ("api", {"AUTH_TOKEN_SECRET": "key"}),
                              ("ghcr", {"username": "user", "token": " "}), ("ghcr", {"token": "token"})]:
            with self.assertRaises(subprocess.CalledProcessError):
                self.render_fields(scope, fields)

    def test_supply(self):
        key = base64.b64encode(bytes(range(32))).decode()
        password = "a:@/?% 한"
        fields = api_fields(password, key)
        url = urlsplit(fields["DATABASE_URL"])
        self.assertEqual((url.username, unquote(url.password), url.hostname, url.port, url.path),
                         ("chit_api", password, "chit-db.internal", 5432, "/chit"))
        self.assertEqual(parse_qs(url.query), {"sslmode": ["verify-full"], "sslrootcert": ["/etc/chit/db/ca.crt"]})
        self.assertEqual(fields["AUTH_TOKEN_SECRET"], key)
        for bad in ("invalid", base64.b64encode(bytes(31)).decode()):
            with self.assertRaises(ValueError):
                api_fields(password, bad)
        with self.assertRaises(ValueError):
            ghcr_fields("", "token")


if __name__ == "__main__":
    unittest.main()
