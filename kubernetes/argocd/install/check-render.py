#!/usr/bin/env python3
"""Validate Helm YAML in memory; never print manifests, Secret bodies or parser context."""
import sys
import yaml


class PolicyViolation(Exception):
    """Safe to display: messages must not include manifest data."""


def require(ok, message):
    if not ok:
        raise PolicyViolation(message)


def validate(objects):
    require(objects, 'empty render')
    for obj in objects:
        kind, spec = obj['kind'], obj.get('spec', {})
        require(kind not in {'Ingress', 'HTTPRoute', 'Gateway', 'Application', 'ApplicationSet', 'NodePool'}, 'unexpected resource kind')
        if kind == 'Service':
            require(spec.get('type', 'ClusterIP') == 'ClusterIP' and not spec.get('externalIPs'), 'expected internal Service')
        if kind in {'Deployment', 'StatefulSet', 'Job'}:
            pod = spec['template']['spec']
            require(pod['nodeSelector']['kubernetes.io/hostname'] == 'minipc', 'expected minipc placement')
            require(not pod.get('hostNetwork'), 'host network not allowed')
            for container in pod.get('containers', []) + pod.get('initContainers', []):
                require(not any(p.get('hostPort') for p in container.get('ports', [])), 'host port not allowed')
                require(':latest' not in container['image'], 'latest tag not allowed')
        if kind == 'Secret':
            require(not obj.get('data') and not obj.get('stringData'), 'credential payload not allowed')
    configs = {x['metadata']['name']: x.get('data', {}) for x in objects if x['kind'] == 'ConfigMap'}
    cm = configs['argocd-cm']
    require(cm['admin.enabled'] == cm['users.anonymous.enabled'] == 'false', 'unexpected authentication settings')
    require(configs['argocd-cmd-params-cm']['server.insecure'] == 'false', 'server TLS required')


if __name__ == '__main__':
    try:
        objects = [obj for obj in yaml.safe_load_all(sys.stdin) if obj is not None]
        validate(objects)
    except PolicyViolation as exc:
        sys.exit(f'FAIL: {exc}')
    except (yaml.YAMLError, ValueError, KeyError, TypeError, AttributeError):
        sys.exit('FAIL: invalid or incomplete render')
    print(f'PASS: {len(objects)} objects, private services, minipc scheduling, no credential payloads, no managed Applications')
