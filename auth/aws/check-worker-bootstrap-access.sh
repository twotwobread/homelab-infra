#!/usr/bin/env bash
# Read-only IAM preflight. Does not retrieve secrets or launch instances.
set +x
set -euo pipefail
export AWS_PAGER=''
export AWS_DEFAULT_REGION=ap-northeast-2
account=579138739082
role="arn:aws:iam::$account:role/homelab-k3s-worker-bootstrap"
[[ $(aws sts get-caller-identity --query Account --output text) == "$account" ]] || {
  echo 'FAIL: unexpected AWS account' >&2
  exit 1
}
failed=0
for suffix in tailscale-oauth-client k3s-agent-token; do
  name="homelab/k3s/worker-bootstrap/$suffix"
  arn=$(aws secretsmanager describe-secret --region ap-northeast-2 \
    --secret-id "$name" --query ARN --output text)
  [[ "$arn" == "arn:aws:secretsmanager:ap-northeast-2:$account:secret:$name-"* ]] || {
    echo 'FAIL: unexpected secret ARN' >&2
    exit 1
  }
  if ! aws iam simulate-principal-policy --policy-source-arn "$role" \
    --action-names secretsmanager:GetSecretValue --resource-arns "$arn" \
    --context-entries \
      ContextKeyName=aws:RequestedRegion,ContextKeyValues=ap-northeast-2,ContextKeyType=string \
      ContextKeyName=aws:SecureTransport,ContextKeyValues=true,ContextKeyType=boolean \
    --output json |
    python3 -c '
import json, sys
expected = sys.argv[1]
results = json.load(sys.stdin).get("EvaluationResults", [])
if len(results) != 1 or results[0].get("EvalResourceName") != expected:
    sys.exit("FAIL: simulation result does not match requested ARN")
r = results[0]
print(json.dumps({"resource": expected, "decision": r.get("EvalDecision"),
                  "organizations": r.get("OrganizationsDecisionDetail"),
                  "missingContext": r.get("MissingContextValues", [])}))
sys.exit(0 if r.get("EvalDecision") == "allowed" and not r.get("MissingContextValues") else 1)
' "$arn"; then
    failed=1
  fi
done
if (( failed )); then
  echo 'BLOCKED: simulation did not allow both reads; no resources created.' >&2
  exit 1
fi
echo 'PASS: simulation only; real EC2 access remains unverified.'
