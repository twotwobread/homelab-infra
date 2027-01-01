#!/bin/bash
# Trusted operator console. Only the reviewed public request goes to the terminal.
set -eu
cd "$(dirname "$0")"
coproc RUNNER { exec python3 -I run.py "$@"; }
pid=$RUNNER_PID
trap 'kill "$pid" 2>/dev/null || true' EXIT
exec {reader}<&"${RUNNER[0]}"
writer=${RUNNER[1]}
read -r action identifier kind public <&"$reader"
[[ $action == "$1" && $identifier == "$2" && $kind == ssh-ed25519 ]]
printf 'Review: %s %s %s %s\n' "$action" "$identifier" "$kind" "$public" >&2
python3 -I approve.py "$action" "$identifier" "$kind" "$public" >&"$writer"
exec {writer}>&-
cat <&"$reader"
trap - EXIT
wait "$pid"
