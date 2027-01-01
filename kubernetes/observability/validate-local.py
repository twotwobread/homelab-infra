"""Check the four Argo applications and their local Helm/Kustomize renders."""
from pathlib import Path
import subprocess
import sys

import yaml

ROOT = Path(__file__).resolve().parents[2]
ARGO = ROOT / "kubernetes/argocd"
GIT = "https://github.com/twotwobread/homelab-infra.git"
REPO = "https://prometheus-community.github.io/helm-charts"
DEST = {"server": "https://kubernetes.default.svc", "namespace": "monitoring"}
VALUES = "kubernetes/observability/monitoring/values.yaml"
NAMES = {"tempo", "loki", "otel-collector", "monitoring"}
CLUSTER = {("apiextensions.k8s.io", "CustomResourceDefinition"),
           ("rbac.authorization.k8s.io", "ClusterRole"),
           ("rbac.authorization.k8s.io", "ClusterRoleBinding")}


def check_resources(name, objects, seen):
    for obj in objects:
        if not obj:
            continue
        kind = obj["kind"]
        if kind == "List":
            check_resources(name, obj["items"], seen)
            continue
        group = obj["apiVersion"].rpartition("/")[0]
        key = (group, kind)
        meta = obj["metadata"]
        spec = obj.get("spec", {})
        identity = (name, kind, meta["name"])
        seen.add(key)
        if key in CLUSTER:
            assert name == "monitoring" and "namespace" not in meta, identity
            if kind == "CustomResourceDefinition":
                assert spec["group"] == "monitoring.coreos.com", identity
        else:
            assert meta.get("namespace") == "monitoring", identity
        assert kind not in {"Ingress", "Gateway", "HTTPRoute", "TCPRoute", "UDPRoute", "TLSRoute", "GRPCRoute"}, identity
        if kind == "ClusterRoleBinding":
            assert obj["roleRef"]["name"].startswith("obs-monitor-"), identity
            assert all(subject["kind"] == "ServiceAccount" and subject["namespace"] == "monitoring"
                       for subject in obj["subjects"]), identity
        if kind == "Service":
            assert spec.get("type", "ClusterIP") == "ClusterIP" and not spec.get("externalIPs"), identity
        if kind in {"Deployment", "StatefulSet", "DaemonSet", "Prometheus", "Alertmanager"}:
            pod = spec.get("template", {}).get("spec", spec)
            assert pod.get("hostNetwork", "false") == "false", identity
            for container in pod.get("containers", []) + pod.get("initContainers", []):
                assert all(port.get("hostPort", "0") == "0" for port in container.get("ports", [])), identity
        if kind == "StatefulSet" and name in {"tempo", "loki"}:
            assert spec.get("volumeClaimTemplates"), identity
        if kind == "Prometheus":
            assert spec.get("storage", {}).get("volumeClaimTemplate"), identity
        if kind in {"StatefulSet", "Prometheus"}:
            policy = spec.get("persistentVolumeClaimRetentionPolicy", {})
            assert all(policy.get(k, "Retain") == "Retain" for k in ("whenScaled", "whenDeleted")), identity


def main(archive):
    project = yaml.safe_load((ARGO / "projects/observability.yaml").read_text())
    assert project["metadata"] == {"name": "observability", "namespace": "argocd"}
    project = project["spec"]
    assert project["destinations"] == [DEST] and set(project["sourceRepos"]) == {GIT, REPO}
    apps = ARGO / "applications"
    assert {p.stem for p in apps.glob("*.yaml")} == NAMES | {"karpenter", "karpenter-workers"}
    seen = set()
    for name in sorted(NAMES):
        app = yaml.safe_load((apps / f"{name}.yaml").read_text())
        assert app["metadata"] == {"name": name, "namespace": "argocd"}
        spec = app["spec"]
        assert spec["destination"] == DEST and spec["project"] == "observability"
        options = ["FailOnSharedResource=true"]
        path = f"kubernetes/observability/{name}"
        if name == "monitoring":
            options.append("ServerSideApply=true")
            chart, values = spec["sources"]
            assert "source" not in spec and values == {"repoURL": GIT, "targetRevision": "develop", "ref": "values"}
            files = chart["helm"]["valueFiles"]
            base = "$values/" + VALUES
            optional = {base.rsplit("/", 1)[0] + "/" + filename
                        for filename in ("slack-values.yaml", "grafana-dex.yaml")}
            assert files and files[0] == base and set(files[1:]) <= optional
            assert len(files) == len(set(files)), "duplicate monitoring values file"
            assert chart == {"chart": "kube-prometheus-stack", "repoURL": REPO, "targetRevision": "69.8.2",
                             "helm": {"releaseName": "obs-monitor", "skipTests": True, "valueFiles": files}}
            info = yaml.safe_load(subprocess.check_output(["helm", "show", "chart", archive]))
            assert (info["name"], info["version"]) == (chart["chart"], chart["targetRevision"])
            cmd = ["helm", "template", "obs-monitor", archive, "--namespace", "monitoring",
                   "--include-crds", "--skip-tests"]
            for file in files:
                cmd.extend(["-f", str(ROOT / file.removeprefix("$values/"))])
        else:
            assert "sources" not in spec and spec["source"] == {"repoURL": GIT, "targetRevision": "develop", "path": path}
            cmd = ["kubectl", "kustomize", str(ROOT / path)]
        assert spec["syncPolicy"] == {"syncOptions": options}
        output = subprocess.check_output(cmd, text=True)
        assert output.strip(), name
        check_resources(name, yaml.load_all(output, Loader=yaml.CBaseLoader), seen)
    for field, expected in [("clusterResourceWhitelist", CLUSTER), ("namespaceResourceWhitelist", seen - CLUSTER)]:
        allowed = {(r["group"], r["kind"]) for r in project[field]}
        assert allowed == expected, (field, allowed ^ expected)
    assert CLUSTER <= seen
    print("PASS: four manual Argo applications, rendered permissions, exposure and PVC policies")


if __name__ == "__main__":
    main(sys.argv[1])
