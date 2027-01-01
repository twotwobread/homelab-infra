#!/bin/bash
set -eu
cd /fixture
mkdir -p /run/sshd /run/tls /etc/homelab-access /usr/local/libexec /var/empty/homelab-access
install -m755 server /usr/local/libexec/homelab-access
useradd -M -d /var/empty/homelab-access -s /usr/local/libexec/homelab-access -p '*' homelab-ops
useradd -M -d /var/empty/homelab-access -s /usr/local/libexec/homelab-access -p '*' homelab-install
groupadd homelab-audit
usermod -aG homelab-audit homelab-ops
usermod -aG homelab-audit homelab-install
chown root:homelab-audit /var/lib/homelab-access
chmod 1770 /var/lib/homelab-access
install -m755 install/helper /usr/local/libexec/homelab-install-pg16
install -m440 install/sudoers /etc/sudoers.d/homelab-install
# Extend only this isolated listener. The status-only configuration stays deployable.
sed -e 's/^AllowUsers homelab-ops$/& homelab-install/' \
    -e 's/^Match User homelab-ops$/&,homelab-install/' \
    -e 's/ principal %i$/ principal %i %u/' sshd.conf > /run/fixture-sshd.conf
install -m440 sudoers /etc/sudoers.d/homelab-access
visudo -cf /etc/sudoers >/dev/null
ssh-keygen -q -t ed25519 -N '' -f /etc/ssh/homelab-access-host
awk '{print "[localhost]:2222", $1, $2}' /etc/ssh/homelab-access-host.pub > /etc/homelab-access/known_hosts
echo '{"host":"localhost","vault":"https://localhost:8200"}' > /etc/homelab-access/site.json
exec python3 -B e2e.py
