"""Render pinned cert-manager for the private Karpenter issuer. Output is a Kubernetes List."""
import hashlib
import json
import sys
import urllib.request
import yaml

url = 'https://github.com/cert-manager/cert-manager/releases/download/v1.22.0/cert-manager.yaml'
digest = '31988d40b809e2a07393c3fbcb954601bc262fb50e2c6bfb394f8acf57a348fd'
raw = urllib.request.urlopen(url, timeout=45).read()
if hashlib.sha256(raw).hexdigest() != digest:
    sys.exit('cert-manager release digest mismatch')
items = [obj for obj in yaml.safe_load_all(raw) if obj]
for obj in items:
    meta = obj['metadata']
    if obj['kind'] == 'ClusterRole':
        # Do not grant certificate access to existing admin/edit/view bindings.
        labels = meta['labels']
        meta['labels'] = {k: v for k, v in labels.items() if 'aggregate-to-' not in k}
    if obj['kind'] == 'Deployment' and meta['name'] == 'cert-manager':
        pod = obj['spec']['template']['spec']
        pod['nodeSelector']['kubernetes.io/hostname'] = 'minipc'
        pod['hostAliases'] = [{'ip': '100.64.29.60', 'hostnames': ['nika.tail132c0e.ts.net']}]
        pod['containers'][0]['args'].append('--namespace=karpenter')
json.dump({'apiVersion': 'v1', 'kind': 'List', 'items': items}, sys.stdout)
