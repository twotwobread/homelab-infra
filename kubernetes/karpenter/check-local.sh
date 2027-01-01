#!/usr/bin/env bash
# Run from any directory. Only public upstream downloads and local rendering.
set -euo pipefail
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
HELM_BIN=${HELM_BIN:-helm}
OUT=$(mktemp -d)
trap 'rm -rf "$OUT"' EXIT
python3 - "$ROOT" "$OUT" <<'PY'
import json, pathlib, sys, urllib.request
root, out = map(pathlib.Path, sys.argv[1:])
lock = json.loads((root/'versions.json').read_text())
base = 'https://raw.githubusercontent.com/aws/karpenter-provider-aws/' + lock['providerCommit'] + '/pkg/apis/crds/'
for name in ['karpenter.k8s.aws_ec2nodeclasses.yaml', 'karpenter.sh_nodepools.yaml']:
    urllib.request.urlretrieve(base + name, out/name)
PY
kubectl kustomize "$ROOT/poc" > "$OUT/poc.yaml"
"$HELM_BIN" template karpenter oci://public.ecr.aws/karpenter/karpenter \
  --version 1.15.1 --namespace karpenter --kube-version 1.36.5 \
  -f "$ROOT/controller-values.yaml" > "$OUT/controller.yaml" 2> "$OUT/helm.log"
# Check the fetched OCI chart against the recorded release artifact.
python3 - "$ROOT/versions.json" "$OUT/helm.log" <<'PY'
import json, pathlib, sys
lock = json.loads(pathlib.Path(sys.argv[1]).read_text())
assert 'Digest: ' + lock['chartDigest'] in pathlib.Path(sys.argv[2]).read_text(), 'chart digest mismatch or unavailable'
PY
PYTHONDONTWRITEBYTECODE=1 python3 "$ROOT/validate-local.py" "$OUT"
python3 - "$OUT/poc.yaml" "$OUT/bootstrap.sh" <<'PY'
import pathlib, sys, yaml
objects = yaml.safe_load_all(pathlib.Path(sys.argv[1]).read_text())
pathlib.Path(sys.argv[2]).write_text(next(x['spec']['userData'] for x in objects if x['kind'] == 'EC2NodeClass'))
PY
bash -n "$OUT/bootstrap.sh"
sh -n "$ROOT/bootstrap/homelab-worker-bootstrap"
for suite in bootstrap guard image trial autoscale; do
  python3 -B -m unittest discover -s "$ROOT/$suite"
done
python3 -B "$ROOT/../../network/tailscale/test_policy.py"
echo 'PASS: shell syntax and offline worker tests. No AMI or live worker tested.'
