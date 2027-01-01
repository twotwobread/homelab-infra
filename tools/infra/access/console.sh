#!/bin/bash
# Trusted operator console. Only the reviewed public request goes to the terminal.
set -euo pipefail
cd "$(dirname "$0")"
owner=0
if [[ ${1:-} == --nika ]]; then
    shift
    [[ $# == 2 && ( $1 == package || $1 == database ) ]]
    owner=1
fi
coproc RUNNER { exec python3 -I run.py "$@"; }
pid=$RUNNER_PID
trap 'kill "$pid" 2>/dev/null || true' EXIT
exec {reader}<&"${RUNNER[0]}"
writer=${RUNNER[1]}
read -r action identifier kind public <&"$reader"
[[ $action == "$1" && $identifier == "$2" && $kind == ssh-ed25519 ]]
printf 'Review: %s %s %s %s\n' "$action" "$identifier" "$kind" "$public" >&2
if ((owner)); then
    python3 -I nika/vault_owner.py issue | python3 -I approve.py "$action" "$identifier" "$kind" "$public" >&"$writer"
else
    python3 -I approve.py "$action" "$identifier" "$kind" "$public" >&"$writer"
fi
exec {writer}>&-
cat <&"$reader"
trap - EXIT
wait "$pid"
