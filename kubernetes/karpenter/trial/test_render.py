import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import render

RUN = "cpu-20261231T112233Z-1234abcd"
ARGS = ("ami-" + "1"*17, "subnet-" + "2"*17, "sg-" + "3"*17, RUN)


class Trial(unittest.TestCase):
    def setUp(self):
        self.objects = render.render(*ARGS)

    def test_identifiers(self):
        for i, bad in [(0, "ami-"+"0"*17), (1, "subnet-short"), (2, ARGS[1]),
                       (3, RUN+"\n"), (3, RUN.replace("1231", "0231")), (3, RUN.upper())]:
            args = list(ARGS)
            args[i] = bad
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                render.render(*args)

    def test_class(self):
        obj = self.objects["nodeclass.json"]
        spec = obj["spec"]
        self.assertEqual(obj["kind"], "EC2NodeClass")
        for key, value in zip(["ami", "subnet", "securityGroup"], ARGS[:3]):
            self.assertEqual(spec[key+"SelectorTerms"], [{"id": value}])
        self.assertEqual(spec["tags"], {"HomelabRun": RUN, "HomelabPool": "homelab-cpu-poc",
                                        "HomelabExperiment": "karpenter-single-cpu"})
        self.assertEqual(spec["blockDeviceMappings"], [{"deviceName": "/dev/sda1", "ebs": {
            "volumeType": "gp3", "volumeSize": "8Gi", "encrypted": True, "deleteOnTermination": True}}])
        self.assertEqual(spec["metadataOptions"]["httpTokens"], "required")
        self.assertEqual(spec["metadataOptions"]["httpPutResponseHopLimit"], 1)

    def test_pool(self):
        obj = self.objects["nodepool.json"]["spec"]
        self.assertEqual(obj["limits"], {"cpu": "0", "memory": "0Gi"})
        self.assertEqual(obj["disruption"]["budgets"], [{"nodes": "0"}])
        labels = obj["template"]["metadata"]["labels"]
        selector = self.objects["pod.json"]["spec"]["nodeSelector"]
        self.assertEqual(selector["homelab.local/run"], RUN)
        self.assertLessEqual(labels.items(), selector.items())

    def test_http(self):
        obj = self.objects["pod.json"]
        self.assertEqual(obj["metadata"]["namespace"], "karpenter-poc")
        spec = obj["spec"]
        self.assertFalse(spec["automountServiceAccountToken"])
        self.assertTrue(spec["securityContext"]["runAsNonRoot"])
        self.assertEqual(spec["securityContext"]["fsGroup"], 65534)
        self.assertEqual(spec["nodeSelector"]["kubernetes.io/arch"], "amd64")
        self.assertEqual(spec["nodeSelector"]["kubernetes.io/os"], "linux")
        server, = spec["containers"]
        self.assertRegex(server["image"], r"^docker.io/library/busybox:1.37@sha256:[0-9a-f]{64}$")
        self.assertIn("httpd -f -p 8080 -h /tmp", server["args"][0])
        self.assertEqual(server["env"][0]["value"], RUN)
        self.assertEqual(server["readinessProbe"]["httpGet"]["port"], server["ports"][0]["name"])
        self.assertEqual(server["volumeMounts"][0]["name"], spec["volumes"][0]["name"])
        self.assertEqual(spec["volumes"][0]["emptyDir"]["medium"], "Memory")
        self.assertTrue(server["securityContext"]["readOnlyRootFilesystem"])
        self.assertFalse(server["securityContext"]["allowPrivilegeEscalation"])
        self.assertEqual(server["securityContext"]["capabilities"]["drop"], ["ALL"])

    def test_private_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp).resolve() / "trial"
            render.write(out, self.objects)
            self.assertEqual(out.stat().st_mode & 0o777, 0o700)
            self.assertEqual(len(list(out.iterdir())), 3)
            for path in out.iterdir():
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                self.assertEqual(json.loads(path.read_text()), self.objects[path.name])
            with self.assertRaises(FileExistsError):
                render.write(out, self.objects)

    def test_template_change(self):
        with patch.object(Path, "read_bytes", return_value=b"unexpected: input"):
            with self.assertRaises(ValueError):
                render.render(*ARGS)
