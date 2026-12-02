#!/usr/bin/env bash
set +x
set -euo pipefail
export AWS_PAGER=''
: "${1:?Usage: bash terminate-worker-read-test.sh RUN_ID}"
[[ "$1" =~ ^worker-read-[0-9]{8}T[0-9]{6}Z$ ]] || exit 2
[[ $(aws sts get-caller-identity --query Account --output text) == 579138739082 ]] || exit 1
ids=$(aws ec2 describe-instances --region ap-northeast-2 \
  --filters "Name=tag:WorkerReadTest,Values=$1" Name=instance-state-name,Values=pending,running,stopping,stopped \
  --query 'Reservations[].Instances[].InstanceId' --output text)
if [[ -n "$ids" && "$ids" != None ]]; then
  [[ "$ids" =~ ^i-[0-9a-f]+$ ]] || { echo 'Expected exactly one matching instance; stopping.' >&2; exit 1; }
  aws ec2 terminate-instances --region ap-northeast-2 --instance-ids "$ids" \
    --query 'TerminatingInstances[].{Id:InstanceId,State:CurrentState.Name}' --output json
fi
