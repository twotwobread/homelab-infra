"""Structural regression checks for the example's explicit worker and Pi Vault grants."""
import json
from pathlib import Path
import unittest


WORKER = "tag:k3s-worker"
KUBELET = f"{WORKER}:10250"


class PolicyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        lines = Path(__file__).with_name("policy.hujson.example").read_text().splitlines()
        cls.policy = json.loads("\n".join(s for s in lines if not s.lstrip().startswith("//")))

    def test_pi_vault_grant(self):
        self.assertEqual(self.policy["hosts"]["homelab-pi"], "<PI_TAILSCALE_IPV4>")
        grants = [g for g in self.policy["grants"] if {"homelab-pi", "*"} & set(g["src"])]
        self.assertEqual(grants, [{"src": ["homelab-pi"], "dst": ["minipc"], "ip": ["tcp:8200"]}])

    def test_pi_vault_assertions(self):
        cases = [
            ("homelab-pi", "tcp", "accept", {"minipc:8200"}),
            ("homelab-pi", "tcp", "deny", {"minipc:22", "minipc:8201", "minipc-lan:8200"}),
            ("homelab-pi", "udp", "deny", {"minipc:8200"}),
            ("homelab-pi-lan", "tcp", "deny", {"minipc:8200"}),
            (WORKER, "tcp", "deny", {"minipc:8200"}),
        ]
        for src, proto, field, expected in cases:
            with self.subTest(src=src, proto=proto, field=field):
                targets = {target for t in self.policy["tests"]
                           if t["src"] == src and t.get("proto") == proto
                           for target in t.get(field, [])}
                self.assertFalse(expected - targets, expected - targets)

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
