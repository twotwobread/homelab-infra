#!/usr/bin/env bash
# Registry access for provider installation only. No live providers or backend.
set -euo pipefail
cd "$(dirname "$0")"
export CHECKPOINT_DISABLE=1
terraform fmt -check -recursive -diff
for root in vault aws; do
  terraform -chdir="$root" init -backend=false -input=false -lockfile=readonly
  terraform -chdir="$root" validate
  terraform -chdir="$root" test -filter=tests/target.tftest.hcl
  if [[ $root == vault ]]; then
    terraform -chdir="$root" test -filter=tests/phase2.tftest.hcl
  else
    terraform -chdir="$root" test -filter=tests/identity.tftest.hcl
    terraform -chdir="$root" test -filter=tests/cpu_worker.tftest.hcl
  fi
done
