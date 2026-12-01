#!/usr/bin/env bash
set +x
set -euo pipefail
umask 077
export AWS_PAGER=''
region=ap-northeast-2
mode="${PUBLISH_MODE:-existing-only}"
case "$mode" in existing-only|create-if-missing) ;; *) echo 'Unknown publish mode' >&2; exit 1;; esac
: "${TARGET_AWS_ACCOUNT:?Set the approved AWS account ID}"
: "${VAULT_ADDR:?Set the verified Vault HTTPS address}"
[[ "$VAULT_ADDR" == https://* && -z "${VAULT_SKIP_VERIFY:-}" ]]
vault_bin="${VAULT_BIN:-$HOME/.local/bin/vault}"
actual_account=$(aws sts get-caller-identity --query Account --output text)
[[ "$actual_account" == "$TARGET_AWS_ACCOUNT" ]] || { echo 'Unexpected AWS account' >&2; exit 1; }

# Use private temporary files; never pass payloads as arguments or print them.
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
keys=(tailscale-oauth-client k3s-agent-token)
declare -A operation
for key in "${keys[@]}"; do
  target="homelab/k3s/worker-bootstrap/$key"
  if aws secretsmanager describe-secret --region "$region" --secret-id "$target" \
      --query '{ARN:ARN,DeletedDate:DeletedDate}' --output json > "$tmp/target.json" 2> "$tmp/describe.error"; then
    if ! python3 -c 'import json, sys; d=json.load(sys.stdin); sys.exit(not (d.get("ARN") and d.get("DeletedDate") is None))' < "$tmp/target.json"; then
      printf 'Target is invalid or scheduled for deletion: %s\n' "$target" >&2
      exit 1
    fi
    operation[$key]=put-secret-value
  elif [[ "$mode" == create-if-missing ]] && grep -Fq 'ResourceNotFoundException' "$tmp/describe.error"; then
    operation[$key]=create-secret
  else
    printf 'Target unavailable or missing without creation approval: %s\n' "$target" >&2
    exit 1
  fi
done

read_vault() {
  local path=$1
  shift
  "$vault_bin" kv get -mount=worker-bootstrap -format=json "$path" |
    python3 -c 'import json, sys
try:
    data = json.load(sys.stdin)["data"]["data"]
    keys = sys.argv[1:]
    if not all(isinstance(data.get(k), str) and data[k].strip() for k in keys):
        raise ValueError
    json.dump({k: data[k] for k in keys}, sys.stdout)
except (ValueError, KeyError, TypeError, AttributeError):
    sys.exit("Missing or invalid required Vault fields")' "$@" > "$tmp/$path.json"
}
read_vault tailscale-oauth-client client_id client_secret
read_vault k3s-agent-token value

for key in "${keys[@]}"; do
  target="homelab/k3s/worker-bootstrap/$key"
  identifier=--secret-id
  if [[ "${operation[$key]}" == create-secret ]]; then identifier=--name; fi
  aws secretsmanager "${operation[$key]}" --region "$region" "$identifier" "$target" \
    --secret-string "file://$tmp/$key.json" --query '{ARN:ARN,VersionId:VersionId}' --output json
done
