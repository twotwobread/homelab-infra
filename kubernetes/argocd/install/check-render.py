#!/usr/bin/env python3
"""Consume Helm YAML in memory; never print Secret bodies or rendered manifests."""
import sys
import yaml

objects = [x for x in yaml.safe_load_all(sys.stdin) if x]
assert objects
for obj in objects:
    kind, spec = obj['kind'], obj.get('spec', {})
    assert kind not in {'Ingress', 'HTTPRoute', 'Gateway', 'Application', 'ApplicationSet', 'NodePool'}
    if kind == 'Service':
        assert spec.get('type', 'ClusterIP') == 'ClusterIP'
        assert not spec.get('externalIPs')
    if kind in {'Deployment', 'StatefulSet', 'Job'}:
        pod = spec['template']['spec']
        assert pod['nodeSelector']['kubernetes.io/hostname'] == 'minipc'
        assert not pod.get('hostNetwork')
        for container in pod.get('containers', []) + pod.get('initContainers', []):
            assert not any(p.get('hostPort') for p in container.get('ports', []))
            assert ':latest' not in container['image']
    if kind == 'Secret':
        # Bootstrap manifests must not carry credential payloads.
        assert not obj.get('data') and not obj.get('stringData')
cm = next(x['data'] for x in objects if x['kind'] == 'ConfigMap' and x['metadata']['name'] == 'argocd-cm')
assert cm['admin.enabled'] == 'false'
assert cm['users.anonymous.enabled'] == 'false'
params = next(x['data'] for x in objects if x['kind'] == 'ConfigMap' and x['metadata']['name'] == 'argocd-cmd-params-cm')
assert params['server.insecure'] == 'false'
print(f'PASS: {len(objects)} objects, private services, minipc scheduling, no credential payloads, no managed Applications')
