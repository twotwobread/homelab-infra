import unittest
from monitor import LABEL, estimate, sample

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
