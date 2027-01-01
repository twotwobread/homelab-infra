import base64
import io
from pathlib import Path
import stat
import subprocess
import tarfile
import tempfile
import unittest
import zipfile

import extract_aws
import render_builder as b


class Builder(unittest.TestCase):
    def setUp(self):
        self.args = ("1"*12, "a"*64, "R"*64)
        self.raw = b.render(*self.args)

    def test_shell(self):
        self.assertTrue(self.raw.startswith("#!/bin/bash\n"))
        self.assertLessEqual(len(self.raw.encode()), 16384)
        self.assertEqual(self.raw, b.render(*self.args))
        self.assertNotIn("systemctl start", self.raw)
        self.assertNotIn("systemctl enable", self.raw)
        self.assertIn("--property=After=cloud-final.service --no-block", self.raw)
        final = self.raw.split("<<'FINALIZE'\n")[1].split("\nFINALIZE\n")[0]
        for script in (self.raw, final):
            subprocess.run(["/bin/bash", "-n"], input=script, text=True, check=True)
            self.assertIn("HOMELAB_BUILD_FAILED " + self.args[2], script)
        success = final.index("HOMELAB_BUILD_OK " + self.args[2])
        self.assertLess(final.index("cloud-init clean --logs --machine-id"), success)
        self.assertLess(final.index("! -e /var/lib/cloud/instances"), success)
        self.assertLess(final.index("/etc/ssh/ssh_host_*"), success)
        self.assertGreater(final.rindex("systemctl poweroff"), success)

    def test_console_observation_window(self):
        final = self.raw.split("<<'FINALIZE'\n")[1].split("\nFINALIZE\n")[0]
        self.assertIn('$stage" >/dev/console\n    sleep 90\n    systemctl poweroff', self.raw)
        self.assertIn('finalize" >/dev/console; sleep 90; systemctl poweroff', final)
        self.assertIn(f"sync\necho 'HOMELAB_BUILD_OK {self.args[2]}' >/dev/console\n"
                      "trap - EXIT\nsleep 90\nsystemctl poweroff", final)

    def test_no_injection(self):
        for account, ca, run in [("x", "a"*64, "run"), ("1"*12, "0"*64, "r"),
                                 ("1"*12, "a"*64, "a;exit 1"), ("1"*12, "a"*64, "r\n")]:
            with self.assertRaises(ValueError):
                b.render(account, ca, run)

    def test_pins(self):
        doc = (b.HERE / "README.md").read_text()
        for name, (url, sha) in b.PACKAGES.items():
            self.assertIn(url, doc)
            self.assertIn(sha, doc)
            self.assertIn(f"fetch {name} '{url}' {sha}", self.raw)
        self.assertIn("sha256sum -c -", self.raw)
        self.assertIn("systemd/tailscaled.defaults /etc/default/tailscaled", self.raw)

    def test_layout(self):
        data = self.raw.split("<<'PAYLOAD' | tar -xzf -\n")[1].split("\nPAYLOAD")[0]
        with tarfile.open(fileobj=io.BytesIO(base64.b64decode(data))) as tar:
            for name, content in b.install.mount_units():
                self.assertEqual(tar.extractfile("mounts/" + name).read(), content)
            for name in tar.getnames():
                self.assertNotIn("..", Path(name).parts)
                self.assertFalse(Path(name).is_absolute())
                if name.startswith("bootstrap/"):
                    self.assertEqual(tar.extractfile(name).read(),
                                     (b.install.SOURCE.parent / name).read_bytes())
        self.assertIn('account="' + self.args[0] + '"', self.raw)
        self.assertIn('caSHA256="' + self.args[1] + '"', self.raw)

    def test_zip(self):
        for target in ("aws", "../../escape"):
            with tempfile.TemporaryDirectory() as tmp:
                archive, dist = Path(tmp) / "aws.zip", Path(tmp) / "dist"
                with zipfile.ZipFile(archive, "w") as z:
                    exe = zipfile.ZipInfo("aws/dist/aws")
                    exe.external_attr = (stat.S_IFREG | 0o755) << 16
                    z.writestr(exe, b"synthetic")
                    link = zipfile.ZipInfo("aws/dist/link")
                    link.external_attr = (stat.S_IFLNK | 0o777) << 16
                    z.writestr(link, target)
                if target == "aws":
                    extract_aws.unpack(archive, dist)
                    self.assertTrue((dist / "aws").stat().st_mode & 0o111)
                    self.assertTrue((dist / "link").samefile(dist / "aws"))
                else:
                    with self.assertRaises(ValueError):
                        extract_aws.unpack(archive, dist)
