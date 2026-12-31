import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest

import install as image


class Image(unittest.TestCase):
    def setUp(self):
        self.addCleanup(os.umask, os.umask(0o022))
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.write("/usr/lib/os-release", b'ID=ubuntu\nVERSION_ID="24.04"\n')
        self.write("/usr/lib/systemd/system/tailscaled.service", b"[Service]\n")
        self.cfg = dict(account="123456789012", serverIPv4="172.30.1.70",
                        caSHA256="f"*64, runtimeKubeconfigApproved=True, sha256={})
        for name in (*image.BINARIES, "/usr/bin/python3.12"):
            data = b"\x7fELF\x02\x01" + bytes(12) + b"\x3e\x00" + name.encode()
            self.write(name, data).chmod(0o755)
            if name in image.BINARIES:
                self.cfg["sha256"][name] = hashlib.sha256(data).hexdigest()
        self.path("/usr/bin/python3").symlink_to("python3.12")

    def path(self, name):
        return self.root / name.lstrip("/")

    def write(self, name, data):
        target = self.path(name)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return target

    def reject(self):
        with self.assertRaises(ValueError):
            image.install(self.root, self.cfg)
        self.assertFalse(self.path(image.CONFIG).exists())

    def test_offline_layout(self):
        image.install(self.root, self.cfg)
        units = self.path(image.UNITS)
        enabled = units / "local-fs.target.requires"
        self.assertEqual(len(list(enabled.iterdir())), 5)
        for name in ("etc-rancher-node", "var-lib-kubelet", "var-lib-tailscale",
                     r"run-homelab\x2dagent"):
            mount = enabled / (name + ".mount")
            self.assertTrue(mount.is_symlink())
            self.assertIn("Type=tmpfs", mount.read_text())
        bind = (enabled / r"run-homelab\x2dagent-agent-containerd.mount").read_text()
        self.assertIn("What=/var/lib/homelab-containerd", bind)
        self.assertIn("Where=/run/homelab-agent/agent/containerd", bind)
        self.assertIn("Options=bind", bind)
        self.assertIn("--state=mem:", (units / "tailscaled.service.d/volatile.conf").read_text())
        self.assertFalse((units / "multi-user.target.wants/homelab-worker.service").exists())
        self.assertEqual(json.loads(self.path(image.CONFIG).read_text()), self.cfg)
        self.assertEqual(self.path(image.CONFIG).stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.path("/usr/local/libexec/homelab-worker.py").read_bytes(),
                         (image.SOURCE / "bootstrap.py").read_bytes())
        with self.assertRaises(ValueError):
            image.install(self.root, self.cfg)

    def test_host(self):
        with self.assertRaises(ValueError):
            image.install(Path("/"), self.cfg)

    def test_path_escape(self):
        self.path("/etc").symlink_to("/")
        self.reject()

    def test_state(self):
        self.write("/var/lib/tailscale/tailscaled.state", b"existing")
        self.reject()

    def test_password(self):
        self.write("/etc/rancher/node/password", b"synthetic")
        self.reject()

    def test_config(self):
        for key, value in [("account", "bad"), ("serverIPv4", "100.64.0.3"),
                           ("runtimeKubeconfigApproved", 1), ("caSHA256", "xyz"),
                           ("token", "synthetic")]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                image.install(self.root, dict(self.cfg, **{key: value}))
        self.assertFalse(self.path(image.CONFIG).exists())

    def test_hash(self):
        self.cfg["sha256"]["/usr/local/bin/aws"] = "a"*64
        self.reject()

    def test_elf(self):
        self.write("/usr/bin/python3.12", b"arm64")
        self.reject()

    def test_aws_bundle(self):
        aws = self.path("/usr/local/bin/aws")
        binary = self.path("/opt/homelab/aws/dist/aws")
        binary.parent.mkdir(parents=True)
        aws.rename(binary)
        aws.symlink_to("../../../opt/homelab/aws/dist/aws")
        image.install(self.root, self.cfg)
        self.assertTrue(aws.samefile(binary))

    def test_aws_escape(self):
        aws = self.path("/usr/local/bin/aws")
        for invalid in ("/opt/homelab/aws/dist/aws", "../../../../opt/homelab/aws/dist/aws",
                        "../../../opt/other/aws"):
            aws.unlink()
            aws.symlink_to(invalid)
            self.reject()
        aws.unlink()
        aws.symlink_to("../../../opt/homelab/aws/dist/aws")
        self.path("/opt").symlink_to("/")
        self.reject()

    def test_swap(self):
        self.write("/etc/fstab", b"/swapfile none swap sw 0 0")
        self.reject()

    def test_conflict(self):
        self.write(image.UNITS + "/var-lib-kubelet.mount", b"existing")
        self.reject()


if __name__ == "__main__":
    unittest.main()
