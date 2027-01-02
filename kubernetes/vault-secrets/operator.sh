#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
helm=${HELM:-helm}
ns=vault-secrets-operator-system
case "${1:-}" in
  render) args=(template vso --include-crds) ;;
  install) args=(upgrade --install vso --create-namespace --atomic --kube-context "${KUBE_CONTEXT:?}") ;;
  uninstall) exec "$helm" uninstall vso --wait --namespace "$ns" --kube-context "${KUBE_CONTEXT:?}" ;;
  *) echo "usage: $0 {render|install|uninstall}" >&2; exit 2 ;;
esac

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
chart="$tmp/vault-secrets-operator-1.0.1.tgz"
curl -fsSL https://helm.releases.hashicorp.com/vault-secrets-operator-1.0.1.tgz -o "$chart"
echo "5019344a8781114a42e125551bdd9578885f512921ba4a76fd1186c11dce02db  $chart" | sha256sum --check --status
"$helm" "${args[@]}" "$chart" --namespace "$ns" --values operator-values.yaml
