#!/usr/bin/env python3
"""Offline GitOps contract checks; not Argo CD reconciliation/admission testing."""
from pathlib import Path
import importlib.util
import subprocess
import yaml

root = Path(__file__).resolve().parent
module_spec = importlib.util.spec_from_file_location('render_application', root / 'render-karpenter-application.py')
module = importlib.util.module_from_spec(module_spec)
module_spec.loader.exec_module(module)
project = yaml.safe_load((root / 'projects/homelab-infra.yaml').read_text())['spec']
apps = [yaml.safe_load(p.read_text()) for p in [root / 'applications' / name for name in ('karpenter.yaml', 'karpenter-workers.yaml')]]
for app in apps:
    spec = app['spec']
    assert app['metadata']['namespace'] == 'argocd'
    assert not app['metadata'].get('finalizers')
    assert spec['project'] == 'homelab-infra'
    is_controller = app['metadata']['name'] == 'karpenter'
    if is_controller:
        assert spec['syncPolicy']['automated'] == dict(enabled=True, prune=False, selfHeal=False, allowEmpty=False)
    else:
        assert app['metadata']['name'] == 'karpenter-workers' and 'automated' not in spec['syncPolicy']
    assert spec['destination'] in project['destinations']
    for source in spec.get('sources', [spec.get('source')]):
        assert source['repoURL'] in project['sourceRepos']
        if 'chart' in source:
            assert source['targetRevision'] == '1.15.1'
            assert source['helm']['skipCrds'] is False
        elif is_controller:
            assert source['targetRevision'] == 'develop' and 'path' not in source
        else:
            assert source['targetRevision'] == module.DRAFT or module.full_sha(source['targetRevision'])
            assert source['path'] == 'kubernetes/karpenter/workers'
controller = next(a['spec'] for a in apps if a['metadata']['name'] == 'karpenter')
assert controller['sources'][0]['helm']['valueFiles'] == ['$values/kubernetes/karpenter/controller-values.yaml']
assert controller['sources'][1]['ref'] == 'values'
assert 'path' not in controller['sources'][1]
for folder, kinds in [('workers', {'EC2NodeClass', 'NodePool'}), ('tests', {'Namespace', 'Pod'})]:
    output = subprocess.check_output(['kubectl', 'kustomize', str(root.parent/'karpenter'/folder)], text=True)
    objects = list(yaml.safe_load_all(output))
    assert {x['kind'] for x in objects} == kinds
    if folder == 'tests':
        assert sorted((x['kind'], x['metadata'].get('namespace', ''), x['metadata']['name']) for x in objects) == [
            ('Namespace', '', 'karpenter-poc'), ('Pod', 'karpenter-poc', 'cpu-smoke')]
    for obj in objects:
        if obj['kind'] == 'NodePool':
            assert obj['spec']['limits']['cpu'] == '0'
values = yaml.safe_load((root.parent/'karpenter/controller-values.yaml').read_text())
assert values['replicas'] == 1
expected = 'a' * 40
rendered = module.render(expected)
assert rendered['metadata']['name'] == 'karpenter'
assert rendered['spec']['sources'][1]['targetRevision'] == expected
assert rendered['spec']['sources'][0]['targetRevision'] == '1.15.1'
assert 'automated' not in rendered['spec']['syncPolicy']
for invalid in ['develop', 'HEAD', '9ab18de', '0' * 40, 'A' * 40]:
    try:
        module.render(invalid)
    except ValueError:
        continue
    raise AssertionError('invalid revision accepted')
print('PASS: controller values auto-sync, workers manual, pinned manual fallback, workers/tests separation, zero launch limits; revision renderer (1 positive, 5 negative)')
