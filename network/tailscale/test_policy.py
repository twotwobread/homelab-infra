"""Structural regression checks for the example's explicit worker grants."""
import json
from pathlib import Path
import unittest


WORKER = "tag:k3s-worker"
KUBELET = f"{WORKER}:10250"


class WorkerPolicyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        lines = Path(__file__).with_name("policy.hujson.example").read_text().splitlines()
        cls.policy = json.loads("\n".join(s for s in lines if not s.lstrip().startswith("//")))

    def test_worker_access(self):
        self.assertEqual(self.policy["hosts"]["minipc"], "<MINIPC_TAILSCALE_IPV4>")
        self.assertFalse(self.policy.get("acls"))
        grants = [g for g in self.policy["grants"] if WORKER in g["dst"] or "*" in g["dst"]]
        self.assertCountEqual(grants, [
            {"src": ["minipc"], "dst": [WORKER], "ip": ["tcp:10250"]},
            {"src": ["minipc", "minipc-lan", "homelab-pi-lan", WORKER],
             "dst": [WORKER], "ip": ["udp:8472"]},
        ])

    def test_policy_assertions(self):
        tests = self.policy["tests"]
        for src in ["minipc", "minipc-lan", "homelab-pi", "homelab-pi-lan", WORKER, "admin-laptop"]:
            field = "accept" if src == "minipc" else "deny"
            with self.subTest(src=src):
                self.assertTrue(any(t["src"] == src and t.get("proto") == "tcp"
                                    and KUBELET in t.get(field, []) for t in tests))
        self.assertTrue(any(t["src"] == "minipc" and t.get("proto") == "udp"
                            and KUBELET in t.get("deny", []) for t in tests))


if __name__ == "__main__":
    unittest.main()
