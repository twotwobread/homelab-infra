#!/usr/bin/env python3
"""Offline checks. Input directory holds rendered YAML and pinned upstream CRDs.

Requires PyYAML and jsonschema. JSON Schema checks do not evaluate Kubernetes CEL.
No AWS/Kubernetes requests and no secret reads.
"""
import importlib.util
import json
from pathlib import Path
import sys

import jsonschema
import yaml

root = Path(sys.argv[1])
objects = list(yaml.safe_load_all((root / "poc.yaml").read_text()))
by_kind = {item["kind"]: item for item in objects}
for kind, filename in [
    ("EC2NodeClass", "karpenter.k8s.aws_ec2nodeclasses.yaml"),
    ("NodePool", "karpenter.sh_nodepools.yaml"),
]:
    crd = yaml.safe_load((root / filename).read_text())
    schema = next(v["schema"]["openAPIV3Schema"] for v in crd["spec"]["versions"] if v["name"] == "v1")
    jsonschema.Draft7Validator(schema).validate(by_kind[kind])

nc = by_kind["EC2NodeClass"]["spec"]
np = by_kind["NodePool"]["spec"]
pod = by_kind["Pod"]["spec"]
assert nc["amiFamily"] == "Custom"
assert nc["instanceProfile"] == "homelab-k3s-worker-bootstrap" and "role" not in nc
assert nc["metadataOptions"]["httpTokens"] == "required"
assert nc["metadataOptions"]["httpPutResponseHopLimit"] == 1
assert all(x["ebs"]["deleteOnTermination"] and x["ebs"]["encrypted"] for x in nc["blockDeviceMappings"])
assert np["limits"] == {"cpu": "0", "memory": "0Gi"}
assert np["disruption"]["budgets"] == [{"nodes": "0"}]
assert np["template"]["spec"]["nodeClassRef"]["name"] == by_kind["EC2NodeClass"]["metadata"]["name"]
assert pod["nodeSelector"]["karpenter.sh/nodepool"] == by_kind["NodePool"]["metadata"]["name"]
assert not any(t["key"] == "karpenter.sh/unregistered" for t in pod["tolerations"])
assert pod["automountServiceAccountToken"] is False

controller = list(yaml.safe_load_all((root / "controller.yaml").read_text()))
deployment = next(x for x in controller if x and x["kind"] == "Deployment")
assert deployment["spec"]["replicas"] == 1
container = deployment["spec"]["template"]["spec"]["containers"][0]
lock = json.loads(Path(__file__).with_name('versions.json').read_text())
assert container['image'] == lock['controllerImage'] + '@' + lock['controllerImageDigest']
env = {v["name"]: v.get("value") for v in container["env"]}
assert env["AWS_REGION"] == "ap-northeast-2"
assert env["AWS_EC2_METADATA_DISABLED"] == "true"
refs = {v['name']: v.get('valueFrom') for v in container['env']}
assert len(refs) == len(container['env']), 'duplicate controller env'
assert refs['CLUSTER_ENDPOINT'] == {'configMapKeyRef': {'name': 'karpenter-controller-config', 'key': 'CLUSTER_ENDPOINT'}}
for key in ('AWS_ACCESS_KEY_ID', 'AWS_SECRET_ACCESS_KEY', 'AWS_SESSION_TOKEN'):
    assert refs[key] == {'secretKeyRef': {'name': 'karpenter-controller-aws', 'key': key}}
assert env["EKS_CONTROL_PLANE"] == "false"
assert env["ENABLE_ZONAL_SHIFT"] == "false"
assert not any(x and x["kind"] == "Secret" for x in objects + controller)

spec = importlib.util.spec_from_file_location("agent", Path(__file__).with_name("render-agent-config.py"))
agent = importlib.util.module_from_spec(spec)
spec.loader.exec_module(agent)
args = ["i-0123456789abcdef0", "ap-northeast-2a", "100.100.0.10", "https://k3s.example.invalid:6443"]
config = agent.agent_config(*args)
assert config["kubelet-arg"][0] == "provider-id=aws:///ap-northeast-2a/i-0123456789abcdef0"
assert config["node-taint"] == ["karpenter.sh/unregistered:NoExecute"]
assert not any("token" in k for k in config)
for index, value in [(0, "i-bad"), (1, "us-east-1a"), (2, "1.1.1.1"),
                     (3, "http://k3s.example.invalid:6443"),
                     (3, "https://user:password@k3s.example.invalid:6443")]:
    bad = args.copy()
    bad[index] = value
    try:
        agent.agent_config(*bad)
    except ValueError:
        continue
    raise AssertionError("invalid metadata accepted")
print("PASS: upstream CRD structural schemas; closed provisioning gates; controller render; agent metadata (1 positive, 5 negative)")
print("NOT CHECKED: CEL, admission, IAM/auth, AMI/bootstrap, live registration or cleanup")
