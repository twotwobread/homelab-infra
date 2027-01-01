FROM ubuntu:24.04
ENV DEBIAN_FRONTEND=noninteractive
WORKDIR /opt/homelab-install
RUN set -eu; \
    test "$(dpkg --print-architecture)" = amd64; \
    pkg=postgresql-16=16.16-0ubuntu0.24.04.1; \
    apt-get update; \
    deps="$(apt-cache show "$pkg" | sed -n 's/^Depends: //p' | head -1)"; \
    test -n "$deps"; \
    apt-get satisfy -y --no-install-recommends "$deps"; \
    apt-get install -y --no-install-recommends openssh-server sudo python3-paramiko; \
    apt-get download "$pkg"; \
    sum="$(apt-cache show "$pkg" | sed -n 's/^SHA256: //p' | head -1)"; \
    printf '%s  %s\n' "$sum" postgresql-16_16.16-0ubuntu0.24.04.1_amd64.deb > SHA256SUMS; \
    sha256sum -c SHA256SUMS; \
    test ! -e /usr/lib/postgresql/16/bin/postgres; \
    printf 'create_main_cluster = false\n' > /etc/postgresql-common/createcluster.conf; \
    printf '#!/bin/sh\nexit 101\n' > /usr/sbin/policy-rc.d; chmod 755 /usr/sbin/policy-rc.d; \
    rm -rf /var/lib/apt/lists/* /etc/ssh/ssh_host_*
RUN chown root:root . SHA256SUMS *.deb && chmod 555 . && chmod 444 SHA256SUMS *.deb
WORKDIR /fixture
