"""Run with python3 test_stage.py /path/to/homelab-apps (read-only input)."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import yaml

STAGE = Path(__file__).resolve().parent
APPS = Path(sys.argv.pop(1)).resolve()
COLLECTOR = STAGE.parents[1] / "kubernetes/observability/otel-collector"
LABEL = "app.kubernetes.io/name"


def render(directory):
    data = subprocess.check_output(["kubectl", "kustomize", directory], text=True)
    return {(d["kind"], d["metadata"]["name"]): d for d in yaml.safe_load_all(data)}


class Stage(unittest.TestCase):
    def test_manual_application(self):
        objects = render(STAGE / "argocd")
        project = objects.pop(("AppProject", "chit"))
        app = objects.pop(("Application", "chit"))
        self.assertFalse(objects)
        for obj in [project, app]:
            self.assertEqual(obj["metadata"], {"name": "chit", "namespace": "argocd"})
        repo = "https://github.com/twotwobread/homelab-apps.git"
        dest = {"namespace": "chit-prod", "server": "https://kubernetes.default.svc"}
        self.assertEqual(app["spec"], {
            "project": "chit", "source": {"repoURL": repo, "targetRevision": "main",
                                          "path": "apps/chit/production"},
            "destination": dest,
        })
        self.assertEqual(project["spec"], {
            "sourceRepos": [repo], "destinations": [dest], "clusterResourceWhitelist": [],
            "namespaceResourceWhitelist": [{"group": "apps", "kind": "Deployment"},
                                          {"group": "", "kind": "Service"}],
        })

    def test_opt_in_patch(self):
        base = APPS / "apps/chit/base"
        original = render(base)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            shutil.copytree(base, path / "base")
            shutil.copy(STAGE / "obi/sidecar.patch.yaml", path)
            (path / "kustomization.yaml").write_text(
                "resources: [base]\npatches: [{path: sidecar.patch.yaml}]\n")
            candidate = render(path)
        self.assertEqual(candidate.keys(), original.keys())
        deploy = ("Deployment", "chit-api")
        pod = candidate[deploy]["spec"]["template"]
        self.assertEqual(pod["metadata"]["labels"].pop("chit-obi"), "enabled")
        spec = pod["spec"]
        self.assertIs(spec.pop("shareProcessNamespace"), True)
        obi = next(c for c in spec["containers"] if c["name"] == "obi")
        spec["containers"].remove(obi)
        # Compare the rest of the pod, including its original database CA volume.
        volume = {"name": "obi-config", "configMap": {"name": "chit-obi-config"}}
        self.assertEqual(spec["volumes"].count(volume), 1)
        spec["volumes"].remove(volume)
        if not spec["volumes"]:
            del spec["volumes"]
        self.assertEqual(candidate, original)
        self.assertRegex(obi["image"], r":v1\.0\.1@sha256:[0-9a-f]{64}$")
        self.assertEqual(obi["args"], ["--config=/config/obi.yaml"])
        self.assertEqual(obi["volumeMounts"], [
            {"name": "obi-config", "mountPath": "/config", "readOnly": True}])
        self.assertFalse({"env", "envFrom"} & obi.keys())
        security = obi["securityContext"]
        self.assertFalse(security["privileged"] or security["allowPrivilegeEscalation"])
        self.assertEqual(security["capabilities"]["drop"], ["ALL"])
        self.assertEqual(set(security["capabilities"]["add"]), {
            "BPF", "PERFMON", "CHECKPOINT_RESTORE", "DAC_READ_SEARCH", "SYS_PTRACE", "NET_RAW"})

    def test_trace_route(self):
        staged = render(STAGE / "obi")
        cm = staged.pop(("ConfigMap", "chit-obi-config"))
        self.assertEqual(cm["metadata"]["namespace"], "chit-prod")
        config = yaml.safe_load(cm["data"]["obi.yaml"])
        capture = config["extensions"]["obi"]["capture"]
        self.assertEqual(capture["policy"], {"default_action": "exclude"})
        self.assertEqual(capture["rules"], [{"action": "include", "match": {
            "process": {"open_ports": "8080", "language_glob": ["go"]}}}])
        self.assertFalse({"meter_provider", "logger_provider"} & config.keys())
        tracer = config["tracer_provider"]
        self.assertEqual(tracer["sampler"], {"trace_id_ratio_based": {"ratio": 0.05}})
        policy = staged.pop(("NetworkPolicy", "otel-collector-from-chit-obi"))
        self.assertFalse(staged)
        service_name = "otel-collector"
        gateway = render(COLLECTOR)
        svc = gateway["Service", service_name]
        ns = svc["metadata"]["namespace"]
        port = 4317
        self.assertEqual(tracer["processors"], [{"batch": {"exporter": {"otlp_grpc": {
            "endpoint": f"http://{service_name}.{ns}.svc:{port}", "tls": {"insecure": True}}}}}])
        self.assertEqual(ns, policy["metadata"]["namespace"])
        self.assertEqual(policy["spec"], {
            "podSelector": {"matchLabels": svc["spec"]["selector"]}, "policyTypes": ["Ingress"],
            "ingress": [{"from": [{"namespaceSelector": {"matchLabels": {
                "kubernetes.io/metadata.name": "chit-prod"}}, "podSelector": {
                    "matchLabels": {LABEL: "chit-api", "chit-obi": "enabled"}}}],
                         "ports": [{"protocol": "TCP", "port": port}]}],
        })
        pod = gateway["Deployment", service_name]["spec"]["template"]
        self.assertEqual(svc["spec"]["selector"], pod["metadata"]["labels"])
        self.assertTrue(any(p["port"] == p.get("targetPort", p["port"]) == port
                            for p in svc["spec"]["ports"]))
        current = gateway["NetworkPolicy", "otel-collector-ingress"]["spec"]
        self.assertEqual(current["podSelector"], policy["spec"]["podSelector"])
        for rule in current["ingress"]:
            for peer in rule["from"]:
                self.assertEqual(set(peer), {"podSelector"})
        volume = next(v for v in pod["spec"]["volumes"] if v["name"] == "config")
        raw = gateway["ConfigMap", volume["configMap"]["name"]]["data"]["gateway.yaml"]
        cfg = yaml.safe_load(raw)
        self.assertEqual(cfg["receivers"]["otlp"]["protocols"]["grpc"]["endpoint"], "0.0.0.0:4317")
        traces = cfg["service"]["pipelines"]["traces"]
        self.assertEqual(traces["receivers"], ["otlp"])
        self.assertEqual(traces["exporters"], ["otlp/tempo"])
        self.assertEqual(cfg["exporters"]["otlp/tempo"]["endpoint"], "tempo:4317")


if __name__ == "__main__":
    unittest.main()
