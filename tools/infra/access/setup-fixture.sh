#!/bin/bash
set -eu
cd /fixture
mkdir -p /run/sshd /run/tls /etc/homelab-access /usr/local/libexec /var/empty/homelab-access
install -m755 server /usr/local/libexec/homelab-access
useradd -M -d /var/empty/homelab-access -s /usr/local/libexec/homelab-access -p '*' homelab-ops
chown homelab-ops /var/lib/homelab-access
install -m440 sudoers /etc/sudoers.d/homelab-access
visudo -cf /etc/sudoers >/dev/null
ssh-keygen -q -t ed25519 -N '' -f /etc/ssh/homelab-access-host
awk '{print "[localhost]:2222", $1, $2}' /etc/ssh/homelab-access-host.pub > /etc/homelab-access/known_hosts
echo '{"host":"localhost","vault":"https://localhost:8200"}' > /etc/homelab-access/site.json
install -d -o postgres /tmp/pg /run/postgresql
runuser -u postgres -- /usr/lib/postgresql/16/bin/initdb -D /tmp/pg >/dev/null 2>&1
runuser -u postgres -- /usr/lib/postgresql/16/bin/pg_ctl -D /tmp/pg -o "-k /var/run/postgresql" -l /tmp/pg/log start >/dev/null
exec python3 -B e2e.py
