#!/bin/bash
set -eu
install -d -o postgres /tmp/pg /run/postgresql
runuser -u postgres -- /usr/lib/postgresql/16/bin/initdb -D /tmp/pg >/dev/null 2>&1
runuser -u postgres -- /usr/lib/postgresql/16/bin/pg_ctl -D /tmp/pg -o "-k /var/run/postgresql" -l /tmp/pg/log start >/dev/null
