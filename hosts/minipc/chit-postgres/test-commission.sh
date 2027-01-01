#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
repo=${1:-/home/user/workspace/project/chit}
unset DOCKER_CONTEXT DOCKER_TLS_VERIFY DOCKER_CERT_PATH
d() { docker --host unix:///var/run/docker.sock "$@"; }
id=$(d run --pull=never -d --network none --add-host chit-db.internal:127.0.0.1 --tmpfs /work:mode=1777 --tmpfs /var/lib/postgresql/data --entrypoint sleep chit-pg16-drill:posix infinity)
trap 'd rm -fv "$id" >/dev/null' EXIT
git -C "$repo" archive ef796f1355dee56757a590cad8b5b45bc6959dc4 apps/api/migrations | d exec -i "$id" sh -c 'cat >/work/migrations.tar'
tar cf - commission-common.sh bootstrap.sql restrict-goose.sql pg_hba.conf.example | d exec -i "$id" tar -xC /work
d exec -iu postgres "$id" bash -se <<'DRILL'
set -euo pipefail
umask 077
cd /work
mkdir private
cd private
source ../commission-common.sh
here=/work
export PGDATA=$PWD/data LC_ALL=C
goose=/usr/local/bin/goose
ca=$PWD/ca.pem
client_ca=$ca
cert=$PWD/server.pem
key=$PWD/server.key
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=drill -keyout ca.key -out "$ca" 2>/dev/null
openssl req -new -newkey rsa:2048 -nodes -subj /CN=drill-server -keyout "$key" -out req 2>/dev/null
openssl x509 -req -in req -CA "$ca" -CAkey ca.key -days 1 -extfile <(echo subjectAltName=DNS:chit-db.internal) -out "$cert"
check_tls
if (key=$PWD/ca.key; check_tls) >/dev/null 2>&1; then exit 1; fi
migrator=$(openssl rand -hex 32)
api=$(openssl rand -hex 32)
check_inputs
if (goose=/bin/sh; check_inputs); then exit 1; fi
if extract_migrations /dev/null "$PWD"; then exit 1; fi
migrations=$PWD/apps/api/migrations
extract_migrations /work/migrations.tar "$PWD"
initdb --auth-local=peer --auth-host=scram-sha-256 >/dev/null
printf "listen_addresses='127.0.0.1'\nssl=on\nssl_cert_file='%s'\nssl_key_file='%s'\n" "$cert" "$key" >> "$PGDATA/postgresql.conf"
sed 's/API_SOURCE_CIDR/127.0.0.1\/32/' ../pg_hba.conf.example > "$PGDATA/pg_hba.conf"
pg_ctl -l server.log -w start
admin() { local db=$1; shift; psql -XAtqw -v ON_ERROR_STOP=1 -d "$db" "$@"; }
empty_cluster
admin postgres -c 'CREATE TABLE occupied(id int)'
if empty_cluster >/dev/null 2>&1; then exit 1; fi
admin postgres -c 'DROP TABLE occupied'
empty_cluster
schema
if (empty_cluster) >/dev/null 2>&1; then exit 1; fi
for secret in "$api" "$migrator"; do
    if grep -Fq -f <(printf '%s\n' "$secret") server.log; then exit 1; fi
done
dsn="host=chit-db.internal dbname=chit user=chit_api sslrootcert=$ca"
for options in "sslmode=disable" "sslmode=verify-full host=wrong.internal hostaddr=127.0.0.1"; do
    if PGPASSWORD=$api psql -Xqw "$dsn $options" -c 'SELECT 1' >/dev/null 2>&1; then exit 1; fi
done
conf=$PGDATA
state=$PWD/backup
mkdir "$state"
cp -p "$conf"/{postgresql.conf,pg_hba.conf} "$state/"
reload_config() { pg_ctl reload; }
set +e
(
    trap restore EXIT
    echo '# interrupted' >> "$conf/postgresql.conf"
    echo '# interrupted' >> "$conf/pg_hba.conf"
    exit 23
)
rc=$?
set -e
[[ $rc == 23 ]]
for file in postgresql.conf pg_hba.conf; do cmp "$state/$file" "$conf/$file"; done
[[ $(admin chit -c 'SELECT max(version_id) FROM goose_db_version') == 48 ]]
echo 'PASS existing data rejection, TLS denials, password log check and configuration recovery'
DRILL
