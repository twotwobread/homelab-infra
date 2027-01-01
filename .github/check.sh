#!/usr/bin/env bash
# Run from the repository root on Linux amd64. Only public downloads are required.
set -euo pipefail
tools=$(mktemp -d)
trap 'rm -rf "$tools"' EXIT
export PATH="$tools:$PATH"
export AWS_EC2_METADATA_DISABLED=true
export KUBECONFIG=/dev/null
unset AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN AWS_PROFILE VAULT_TOKEN
export HOME="$tools"

fetch() {
  curl --fail --silent --show-error --location --retry 3 "$1" -o "$tools/$2"
  echo "$3  $tools/$2" | sha256sum --check
}

case "${1:-}" in
  terraform)
    fetch https://releases.hashicorp.com/terraform/1.14.3/terraform_1.14.3_linux_amd64.zip terraform.zip \
      178b2a602251bb68b94732aceca2cc1023d87597cb83dba92cab31b6689edb4d
    unzip -q "$tools/terraform.zip" terraform -d "$tools"
    bash terraform/check-local.sh
    ;;
  manifests)
    fetch https://get.helm.sh/helm-v3.19.0-linux-amd64.tar.gz helm.tgz \
      a7f81ce08007091b86d8bd696eb4d86b8d0f2e1b9f6c714be62f82f96a594496
    tar -xzf "$tools/helm.tgz" -C "$tools" --strip-components=1 linux-amd64/helm
    fetch https://dl.k8s.io/release/v1.36.5/bin/linux/amd64/kubectl kubectl \
      33bc88a24c3b09cf55bfd59e6ca977881b61fc3f25ab65bc80c65b430248648e
    chmod +x "$tools/kubectl"
    python3 -m venv "$tools/venv"
    export PATH="$tools/venv/bin:$PATH"
    python3 -m pip install --only-binary=:all: PyYAML==6.0.3 jsonschema==4.25.1
    bash kubernetes/karpenter/check-local.sh
    python3 -B kubernetes/argocd/validate-local.py
    fetch https://github.com/prometheus-community/helm-charts/releases/download/kube-prometheus-stack-69.8.2/kube-prometheus-stack-69.8.2.tgz monitoring.tgz \
      cc531ea8291ceb5fe332d5fa4c9b56a214face960a82fb7f7abae42b5d52ccf9
    python3 -B kubernetes/observability/validate-local.py "$tools/monitoring.tgz"
    python3 -B kubernetes/observability/validate-dashboards.py "$tools/monitoring.tgz"
    python3 -m pip install --only-binary=:all: jmespath==1.0.1
    python3 -B kubernetes/observability/check-grafana-dex.py "$tools/monitoring.tgz"
    python3 -B -m unittest discover -s auth/dex -p test_relay.py
    fetch https://github.com/prometheus/alertmanager/releases/download/v0.28.1/alertmanager-0.28.1.linux-amd64.tar.gz am.tgz \
      5ac7ab5e4b8ee5ce4d8fb0988f9cb275efcc3f181b4b408179fafee121693311
    tar -xzf "$tools/am.tgz" -C "$tools" --strip-components=1 alertmanager-0.28.1.linux-amd64/amtool
    python3 -B kubernetes/observability/monitoring/check-slack.py "$tools/monitoring.tgz"
    ;;
  secrets)
    # Include intermediate commits even if the final diff removed the credential.
    : "${BASE_SHA:?Set BASE_SHA to the base commit}" "${HEAD_SHA:?Set HEAD_SHA to the PR head}"
    git cat-file -e "$BASE_SHA^{commit}"
    git cat-file -e "$HEAD_SHA^{commit}"
    fetch https://github.com/gitleaks/gitleaks/releases/download/v8.28.0/gitleaks_8.28.0_linux_x64.tar.gz gitleaks.tgz \
      a65b5253807a68ac0cafa4414031fd740aeb55f54fb7e55f386acb52e6a840eb
    tar -xzf "$tools/gitleaks.tgz" -C "$tools" gitleaks
    gitleaks git --redact=100 --log-opts="$BASE_SHA..$HEAD_SHA" .
    ;;
  *) echo 'Expected terraform, manifests or secrets' >&2; exit 2 ;;
esac
