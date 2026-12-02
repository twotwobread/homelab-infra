"""Offline regression: installation safeguards must survive Python optimization."""
from pathlib import Path
import subprocess
import sys
import unittest

import yaml


class RenderGateTest(unittest.TestCase):
    def test_service_exposure(self):
        configs = [
            {'kind': 'ConfigMap', 'metadata': {'name': 'argocd-cm'},
             'data': {'admin.enabled': 'false', 'users.anonymous.enabled': 'false'}},
            {'kind': 'ConfigMap', 'metadata': {'name': 'argocd-cmd-params-cm'},
             'data': {'server.insecure': 'false'}},
        ]
        for flags in ([], ['-O']):
            for service in ('ClusterIP', 'LoadBalancer'):
                with self.subTest(flags=flags, service=service):
                    docs = configs + [{'kind': 'Service', 'spec': {'type': service}}]
                    proc = subprocess.run([sys.executable, *flags, Path(__file__).with_name('check-render.py')],
                                          input=yaml.safe_dump_all(docs), text=True, capture_output=True)
                    self.assertEqual(proc.returncode == 0, service == 'ClusterIP')
                    if service == 'LoadBalancer':
                        self.assertIn('expected internal Service', proc.stderr)
                        self.assertNotIn('PASS', proc.stdout)


if __name__ == '__main__':
    unittest.main()
