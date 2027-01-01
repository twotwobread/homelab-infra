#!/usr/bin/env bash
# All runtime resources belong to one disposable container on the local daemon.
set -euo pipefail
umask 077
repo=${1:?Pass the local Chit checkout}
mode=${2:-posix}
case "$mode" in posix|s3) ;; *) exit 2 ;; esac
docker_local() { docker --host unix:///var/run/docker.sock "$@"; }
unset DOCKER_CONTEXT DOCKER_TLS_VERIFY DOCKER_CERT_PATH
here=$(cd "$(dirname "$0")" && pwd)
rev=ee307e4a2ff1e53cd328502823119a8d82b29b52
tmp=$(mktemp -d)
container=''
cleanup() {
    if [[ -n $container ]]; then docker_local rm -fv "$container" >/dev/null; fi
    rm -rf -- "$tmp"
}
trap cleanup EXIT
trap 'exit 130' INT TERM HUP
git -C "$repo" archive "$rev" apps/api/migrations | tar -xC "$tmp"
chmod -R a+rX "$tmp/apps/api/migrations"
container=$(docker_local run --pull=never --network none --tmpfs /work:mode=1777 \
    --tmpfs /var/lib/postgresql/data --detach --entrypoint sleep "chit-pg16-drill:$mode" infinity)
tar -C "$tmp/apps/api" -cf - migrations | docker_local exec -i "$container" tar -xC /work -f -
tar -C "$here" --mode=0644 -cf - drill/run.sh bootstrap.sql restrict-goose.sql tls.conf.example \
    pg_hba.conf.example pgbackrest.conf.example | docker_local exec -i "$container" tar -xC /work -f -
docker_local exec -u postgres "$container" bash /work/drill/run.sh "$mode"
