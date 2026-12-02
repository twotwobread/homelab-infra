#!/usr/bin/env bash
# Approved operational change only. No kubeconfig/Secret copies or payload output.
set -euo pipefail
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
HELM_BIN=${HELM_BIN:-helm}
KUBECONFIG_PATH=${KUBECONFIG_PATH:-$HOME/.kube/contexts/minipc-k3s.yaml}
if [[ ${APPROVE_ARGOCD_INSTALL:-} != homelab ]]; then
  echo 'Requires explicit approval: APPROVE_ARGOCD_INSTALL=homelab' >&2
  exit 2
fi
kubectl --kubeconfig "$KUBECONFIG_PATH" config get-contexts homelab
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
read -r VERSION SHA < <(python3 - "$ROOT/versions.json" <<'PY'
import json, sys
v = json.load(open(sys.argv[1]))
print(v['chartVersion'], v['chartSHA256'])
PY
)
"$HELM_BIN" pull argo-cd --repo https://argoproj.github.io/argo-helm --version "$VERSION" --destination "$TMP"
CHART="$TMP/argo-cd-$VERSION.tgz"
printf '%s  %s\n' "$SHA" "$CHART" | sha256sum --check --status
"$HELM_BIN" template argocd "$CHART" --namespace argocd --kube-version 1.36.5 \
  -f "$ROOT/values.yaml" | python3 "$ROOT/check-render.py"
# Server dry-run output is discarded: never display or save generated Secret bodies.
"$HELM_BIN" upgrade --install argocd "$CHART" \
  --kubeconfig "$KUBECONFIG_PATH" --kube-context homelab --namespace argocd \
  --create-namespace -f "$ROOT/values.yaml" --dry-run=server --hide-secret >/dev/null
"$HELM_BIN" upgrade --install argocd "$CHART" \
  --kubeconfig "$KUBECONFIG_PATH" --kube-context homelab --namespace argocd \
  --create-namespace -f "$ROOT/values.yaml" --atomic --wait --timeout 8m --history-max 5 --hide-notes
