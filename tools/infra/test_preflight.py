import concurrent.futures
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest
import uuid


class PreflightTest(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.home = Path(home.name)
        self.state = self.home / ".homelab-infra-preflight"
        self.request = dict(project="homelab-infra", target="minipc-host",
                            operation="access-check", authentication="simulated",
                            approval="local-dry-run", id=str(uuid.uuid4()))

    def invoke(self, data, *args):
        return subprocess.run(
            [sys.executable, Path(__file__).with_name("preflight.py"), *args],
            input=data, capture_output=True, text=True,
            env={**os.environ, "HOME": str(self.home)},
        )

    def test_rejects_without_echo_or_state(self):
        secret = "test-secret"
        for changes in (dict(project="chit"), dict(target="cluster"), dict(approval="missing"),
                        dict(authentication="failed"), dict(authentication="authenticated"),
                        dict(operation=secret), dict(command=secret), dict(id="../bad")):
            with self.subTest(changes=changes):
                result = self.invoke(json.dumps(self.request | changes))
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout + result.stderr, "Local preflight refused.\n")
        self.assertNotEqual(self.invoke(json.dumps(self.request), secret).returncode, 0)
        self.assertFalse(self.state.exists())

    def test_concurrent_and_later_replay(self):
        data = json.dumps(self.request)
        with concurrent.futures.ThreadPoolExecutor(4) as pool:
            codes = [r.returncode for r in pool.map(self.invoke, [data] * 4)]
        self.assertEqual(sorted(codes), [0, 1, 1, 1])
        self.assertNotEqual(self.invoke(data).returncode, 0)
        marker, = self.state.iterdir()
        self.assertEqual(stat.S_IMODE(self.state.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(marker.stat().st_mode), 0o600)
        self.assertEqual(marker.read_bytes(), b"")

    def test_other_review_operations(self):
        for operation in ("package-pg16-review", "database-pg16-r2-review"):
            request = self.request | dict(operation=operation, id=str(uuid.uuid4()))
            self.assertEqual(self.invoke(json.dumps(request)).returncode, 0)

    def test_unsafe_state(self):
        self.state.mkdir(mode=0o755)
        self.state.chmod(0o755)
        self.assertNotEqual(self.invoke(json.dumps(self.request)).returncode, 0)
        self.state.rmdir()
        self.state.symlink_to(self.home)
        self.assertNotEqual(self.invoke(json.dumps(self.request)).returncode, 0)


if __name__ == "__main__":
    unittest.main()
