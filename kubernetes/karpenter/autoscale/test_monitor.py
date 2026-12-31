from contextlib import redirect_stdout
from io import StringIO
import json
import subprocess
import unittest
from unittest.mock import patch
from monitor import LABEL, estimate, main, observe, sample

RUN = "cpu-20261231T000000Z-1234abcd"


def item(kind):
    return {"kind": kind, "metadata": {"labels": {LABEL: RUN}}, "spec": {}}


class MonitorTests(unittest.TestCase):
    def setUp(self):
        self.items = [item("HorizontalPodAutoscaler"), item("Deployment")]
        self.items[1]["spec"]["replicas"] = 2

    def test_partial_price(self):
        self.assertAlmostEqual(estimate(3600, 0, 0), .031)
        self.assertAlmostEqual(estimate(0, 730*3600, 730*3600), 8*(.0912+.05))
        for bad in (-1, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                estimate(bad, 0, 0)

    def test_placement(self):
        for node in ("minipc", "i-"+"a"*17):
            pod = item("Pod")
            pod["spec"]["nodeName"] = node
            pod["status"] = {"conditions": [{"type": "Ready", "status": "True"}]}
            self.items.append(pod)
        self.items[0]["status"] = {"desiredReplicas": 2, "currentMetrics": [
            {"resource": {"name": "cpu", "current": {"averageUtilization": 103}}}]}
        row = sample(self.items, RUN)
        self.assertEqual((row["cpu_percent"], row["home_ready"], row["cloud_ready"]), (103, 1, 1))
        self.assertFalse(row["warnings"])
        self.assertNotIn("i-aaa", str(row))

    def test_alerts_and_ownership(self):
        self.items.extend([item("NodeClaim"), item("NodeClaim")])
        self.assertEqual(sample(self.items, RUN)["warnings"], ["NO_CPU_METRIC", "EXTRA_CLAIM"])
        self.items[0]["metadata"]["labels"].clear()
        with self.assertRaises(ValueError):
            sample(self.items, RUN)


    def test_ready_pod_metrics(self):
        self.items[0]["status"] = {"currentMetrics": [
            {"resource": {"name": "cpu", "current": {"averageUtilization": 103}}}]}
        for name in ("private-home", "private-cloud", "private-pending"):
            pod = item("Pod")
            pod["metadata"]["name"] = name
            if name != "private-pending":
                pod["status"] = {"conditions": [{"type": "Ready", "status": "True"}]}
            self.items.append(pod)
        data = json.dumps({"items": self.items})
        def metric(name, usage):
            return {"metadata": {"name": name}, "containers": [{"usage": usage}]}
        home = metric("private-home", {"cpu": "0"})
        cloud = metric("private-cloud", {"cpu": "25m"})
        for metrics, missing in [
                ([], 2), ([home], 1), ([home, metric("private-cloud", {"memory": "3Mi"})], 1),
                ([home, metric("unrelated", {"cpu": "12m"})], 1), ([home, cloud], 0)]:
            with patch("monitor.subprocess.check_output",
                       side_effect=[data, json.dumps({"items": metrics})]) as get:
                row = observe(RUN)
            self.assertEqual(row["cpu_percent"], 103)
            self.assertEqual(row["ready_missing_cpu"], missing)
            self.assertEqual("MISSING_POD_CPU" in row["warnings"], bool(missing))
            self.assertNotIn("private-", str(row))
            self.assertIn("pods.metrics.k8s.io", get.call_args.args[0])

    def test_metrics_failure_preserves_stop(self):
        self.items.extend([item("NodeClaim"), item("NodeClaim")])
        for failure in (subprocess.TimeoutExpired("private-name", 1),
                        subprocess.CalledProcessError(1, "private-name"), "invalid", "{}"):
            output = StringIO()
            with patch("monitor.subprocess.check_output",
                       side_effect=[json.dumps({"items": self.items}), failure]), \
                    patch("sys.argv", ["monitor.py", RUN]), redirect_stdout(output):
                self.assertEqual(main(), 2)
            row = json.loads(output.getvalue())
            self.assertIsNone(row["ready_missing_cpu"])
            self.assertIn("POD_METRICS_UNAVAILABLE", row["warnings"])
            self.assertIn("EXTRA_CLAIM", row["warnings"])
            self.assertNotIn("private-name", output.getvalue())
