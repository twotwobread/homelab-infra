#!/bin/bash
# Nonprivileged guards and transaction parser fixtures. Never invoke APT or sudo.
set -euo pipefail
cd "$(dirname "$0")"
expect_refusal() {
    local result
    if result=$("$@" 2>&1); then exit 1; fi
    [[ $result == "Refused: $reason" ]]
}
reason=arguments
expect_refusal ./install.sh unsafe
reason='use sudo env -i'
expect_refusal env -i PGDATA=/untrusted ./install.sh
if (( EUID != 0 )); then
    reason='requires sudo'
    expect_refusal env -i ./install.sh
fi
# Load only the pure simulation check from the reviewed script.
eval "$(sed -n '/^plan() {/,/^}/p' install.sh)"
die() { exit 1; }
simulate() { printf '%s\n' "$fixture"; }
apt=(simulate)
fixture=$'Inst libjson-perl (4.10000-1 Ubuntu:24.04/noble [all])\nInst postgresql-16 (16.16-0ubuntu0.24.04.1 Ubuntu:24.04/noble-updates [amd64])\n0 upgraded, 2 newly installed, 0 to remove and 0 not upgraded.'
plan libjson-perl postgresql-16=16.16-0ubuntu0.24.04.1
for fixture in "${fixture/Inst libjson-perl/Inst unexpected}" "${fixture/Inst postgresql-16/Inst postgresql-16 [16.15]}" "${fixture/0 upgraded/1 upgraded}" "$fixture"$'\nRemv x'; do
    if (plan libjson-perl postgresql-16); then exit 1; fi
done
echo 'refusal and APT plan checks passed'
