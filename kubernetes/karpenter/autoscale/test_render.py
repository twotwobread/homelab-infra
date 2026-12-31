import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from render import render

RUN = "cpu-20261231T120000Z-1234abcd"
ARGS = ["ami-" + "1"*17, "subnet-" + "2"*17, "sg-" + "3"*17, RUN]


class ScalingTests(unittest.TestCase):
    def setUp(self):
        self.docs = render(*ARGS)
        self.deployment = self.docs["deployment.json"]["spec"]
        self.pod = self.deployment["template"]["spec"]

    def test_closed_capacity_and_automatic_empty_cleanup(self):
        pool = self.docs["nodepool.json"]["spec"]
        self.assertEqual(pool["limits"], {"cpu": "0", "memory": "0Gi"})
        self.assertEqual(pool["disruption"], dict(consolidationPolicy="WhenEmpty",
                                                 consolidateAfter="60s", budgets=[{"nodes": "1"}]))
        self.assertEqual(pool["template"]["spec"]["expireAfter"], "Never")
        tags = self.docs["nodeclass.json"]["spec"]["tags"]
        self.assertEqual(tags["HomelabRun"], RUN)
        self.assertEqual(tags["HomelabPool"], "homelab-cpu-poc")

    def test_owner_and_routing(self):
        self.assertEqual(len(self.docs), 6)
        for obj in self.docs.values():
            self.assertEqual(obj["metadata"]["labels"]["homelab.local/run"], RUN)
        labels = self.deployment["template"]["metadata"]["labels"]
        self.assertEqual(labels, self.deployment["selector"]["matchLabels"])
        self.assertEqual(labels, self.docs["service.json"]["spec"]["selector"])
        self.assertEqual(labels["homelab.local/run"], RUN)
        self.assertEqual(self.docs["service.json"]["spec"]["type"], "ClusterIP")

    def test_placement(self):
        self.assertEqual(self.pod["nodeSelector"], {"kubernetes.io/arch":"amd64", "kubernetes.io/os":"linux"})
        anti = self.pod["affinity"]["podAntiAffinity"]["requiredDuringSchedulingIgnoredDuringExecution"]
        self.assertEqual(anti, [dict(labelSelector=self.deployment["selector"], topologyKey="kubernetes.io/hostname")])
        taint, = self.docs["nodepool.json"]["spec"]["template"]["spec"]["taints"]
        self.assertIn(dict(taint, operator="Equal"), self.pod["tolerations"])

    def test_hpa(self):
        hpa = self.docs["hpa.json"]["spec"]
        self.assertEqual(hpa["scaleTargetRef"], dict(apiVersion="apps/v1", kind="Deployment", name="cpu-web"))
        self.assertEqual((hpa["minReplicas"], hpa["maxReplicas"]), (1, 2))
        self.assertEqual(hpa["behavior"]["scaleDown"]["stabilizationWindowSeconds"], 60)
        self.assertEqual(hpa["metrics"][0]["resource"], dict(name="cpu", target=dict(
            type="Utilization", averageUtilization=60)))
        http, = self.pod["containers"]
        self.assertEqual(http["resources"]["requests"]["cpu"], "100m")
        self.assertEqual(http["resources"]["limits"]["cpu"], "400m")
        self.assertFalse(self.pod["automountServiceAccountToken"])
        self.assertTrue(http["securityContext"]["readOnlyRootFilesystem"])
        self.assertIn("@sha256:", http["image"])
        compile(http["args"][0], "<http>", "exec")

    def test_cli(self):
        with tempfile.TemporaryDirectory() as root:
            out = Path(root).resolve() / "output"
            cli = [sys.executable, "-B", str(Path(__file__).with_name("render.py")), "--ami", ARGS[0],
                   "--subnet", ARGS[1], "--sg", ARGS[2], "--run", RUN, "--out", str(out)]
            subprocess.run(cli, check=True)
            for f, expected in self.docs.items():
                self.assertEqual(json.loads((out / f).read_text()), expected)
                self.assertEqual((out / f).stat().st_mode & 0o777, 0o600)
            self.assertNotEqual(subprocess.run(cli, capture_output=True).returncode, 0)
            with self.assertRaises(ValueError):
                render(*ARGS[:3], "../wrong")


class ServingTests(unittest.TestCase):
    def test_serving_is_separate_and_closed(self):
        from render import serving
        docs = serving(*ARGS[:3])
        self.assertEqual(set(docs), {"nodepool.json", "nodeclass.json"})
        for doc in docs.values():
            self.assertEqual(doc["metadata"]["name"], "homelab-cpu-serving")
        for marker in ("HomelabRun", "HomelabExperiment", "homelab.local/run",
                       "homelab.local/experiment", "cpu-poc", "cpu-20"):
            self.assertNotIn(marker, json.dumps(docs))
        pool = docs["nodepool.json"]["spec"]
        self.assertEqual(pool["limits"], {"cpu": "0", "memory": "0Gi"})
        self.assertEqual(pool["disruption"], dict(consolidationPolicy="WhenEmpty",
                                                 consolidateAfter="60s", budgets=[{"nodes": "1"}]))
        node = pool["template"]["spec"]
        self.assertEqual(node["nodeClassRef"]["name"], "homelab-cpu-serving")
        self.assertEqual(node["taints"], [dict(key="homelab.local/workload", value="cpu-serving",
                                              effect="NoSchedule")])
        self.assertEqual(pool["template"]["metadata"]["labels"], {"homelab.local/workload": "cpu-serving"})
        reqs = {r["key"]: r["values"] for r in node["requirements"]}
        self.assertEqual(reqs["node.kubernetes.io/instance-type"], ["t3.small"])
        self.assertEqual(reqs["topology.kubernetes.io/region"], ["ap-northeast-2"])
        self.assertEqual(docs["nodeclass.json"]["spec"]["tags"]["HomelabPool"], "homelab-cpu-serving")
        with self.assertRaises(ValueError):
            serving("ami-" + "0"*17, *ARGS[1:3])

    def test_serving_cli(self):
        with tempfile.TemporaryDirectory() as root:
            out = Path(root).resolve() / "serving"
            cli = [sys.executable, "-B", str(Path(__file__).with_name("render.py")), "--ami", ARGS[0],
                   "--subnet", ARGS[1], "--sg", ARGS[2], "--out", str(out)]
            self.assertNotEqual(subprocess.run(cli, capture_output=True).returncode, 0)
            cli += ["--profile", "serving"]
            self.assertNotEqual(subprocess.run(cli + ["--run", RUN], capture_output=True).returncode, 0)
            subprocess.run(cli, check=True)
            self.assertEqual(sorted(p.name for p in out.iterdir()), ["nodeclass.json", "nodepool.json"])
