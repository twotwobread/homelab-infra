#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
mode=${1:-regression}
case "$mode" in
    regression) state=(--tmpfs /var/lib/homelab-access:mode=700) ;;
    --nika) state=() ;;
    *) exit 2 ;;
esac
docker build -q -t homelab-local-access-fixture - < Dockerfile >/dev/null
box=$(docker run -d --network none --memory 1g --memory-swap 1g --log-driver none --ulimit core=0 --tmpfs /run:mode=755 --tmpfs /tmp:mode=1777 --tmpfs /etc/ssh:mode=755 "${state[@]}" homelab-local-access-fixture sleep infinity)
trap 'docker rm -f "$box" >/dev/null' EXIT
docker cp "${VAULT_BINARY:-$HOME/.local/bin/vault}" "$box:/usr/local/bin/vault"
docker cp . "$box:/fixture"
if [[ $mode == --nika ]]; then
    docker exec "$box" python3 -B /fixture/nika/test_fixture.py
else
    docker exec "$box" bash /fixture/setup-fixture.sh
fi
