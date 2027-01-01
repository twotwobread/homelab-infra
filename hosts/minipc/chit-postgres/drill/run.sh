#!/usr/bin/env bash
# Invoked inside rehearse.sh's fresh, network-isolated Docker container.
set -euo pipefail
umask 077
export LC_ALL=C
mode=$1
cd /work
mkdir private
cd private
base=$PWD
export PGDATA=$base/source
mkdir tls socket repo log
sql() { psql -XAtqw -v ON_ERROR_STOP=1 "$@"; }
admin() { sql -h "$base/socket" -U postgres "$@"; }
refuse() {
    local pattern=$1
    shift
    if "$@" >denied.log 2>&1; then
        echo "Unexpected success: $pattern" >&2
        exit 1
    fi
    if ! grep -Eq "$pattern" denied.log; then
        echo "Missing expected rejection: $pattern" >&2
        exit 1
    fi
}
for ca in ca wrong-ca; do
    openssl req -x509 -newkey rsa:2048 -nodes -days 2 -subj "/CN=drill-$ca" \
        -keyout "tls/$ca.key" -out "tls/$ca.crt" >/dev/null 2>&1
done
openssl req -new -newkey rsa:2048 -nodes -subj /CN=localhost \
    -keyout tls/server.key -out tls/server.csr >/dev/null 2>&1
printf 'subjectAltName=DNS:localhost\nextendedKeyUsage=serverAuth\n' >tls/extensions
openssl x509 -req -in tls/server.csr -CA tls/ca.crt -CAkey tls/ca.key -CAcreateserial \
    -days 2 -extfile tls/extensions -out tls/server.crt 2>/dev/null

initdb --data-checksums --auth-local=peer --auth-host=scram-sha-256 >log/init
sed 's/API_SOURCE_CIDR/127.0.0.1\/32/' ../pg_hba.conf.example >"$PGDATA/pg_hba.conf"
sed "s|/etc/postgresql/16/chit/tls|$base/tls|g" ../tls.conf.example >>"$PGDATA/postgresql.conf"
export PGBACKREST_CONFIG=$base/pgbackrest.conf
if [[ $mode == s3 ]]; then
    mkdir -p minio/certs
    cp tls/server.key minio/certs/private.key
    cp tls/server.crt minio/certs/public.crt
    s3secret=$(openssl rand -hex 24)
    MINIO_ROOT_USER=drill MINIO_ROOT_PASSWORD=$s3secret minio server --address 127.0.0.1:9000 \
        --console-address 127.0.0.1:9001 --certs-dir "$base/minio/certs" "$base/minio/data" >log/minio 2>&1 &
    sed -e 's/REPLACE_PRIVATE_BUCKET/chit-drill/' \
        -e 's/REPLACE_ACCOUNT_ID.r2.cloudflarestorage.com/localhost/' \
        ../pgbackrest.conf.example >"$PGBACKREST_CONFIG"
else
    sed -e '/^repo1-s3-/d' -e 's/repo1-type=s3/repo1-type=posix/' \
        -e "s|^repo1-path=.*|repo1-path=$base/repo|" ../pgbackrest.conf.example >"$PGBACKREST_CONFIG"
fi
sed -i "s|/var/lib/postgresql/16/chit|$PGDATA|" "$PGBACKREST_CONFIG"
# Add per-run settings in their respective sections.
{
    echo "[global]"
    echo "repo1-cipher-pass=$(openssl rand -hex 32)"
    echo "log-path=$base/log"
    if [[ $mode == s3 ]]; then
        echo "repo1-storage-port=9000"
        echo "repo1-storage-ca-file=$base/tls/ca.crt"
        echo "repo1-s3-key=drill"
        echo "repo1-s3-key-secret=$s3secret"
    fi
    echo "[chit]"
    echo "pg1-socket-path=$base/socket"
} >>"$PGBACKREST_CONFIG"
br() { pgbackrest --stanza=chit "$@"; }
if [[ $mode == s3 ]]; then
    export MC_CONFIG_DIR=$base/minio-client
    mkdir -p "$MC_CONFIG_DIR/certs/CAs"
    cp tls/ca.crt "$MC_CONFIG_DIR/certs/CAs/"
    export MC_HOST_local="https://drill:$s3secret@localhost:9000"
    timeout 45 mc ready local >/dev/null
    mc mb local/chit-drill >/dev/null
    unset MC_HOST_local
fi
cat >>"$PGDATA/postgresql.conf" <<CONFIG
listen_addresses = '127.0.0.1'
unix_socket_directories = '$base/socket'
archive_mode = on
archive_command = 'pgbackrest --config=$PGBACKREST_CONFIG --stanza=chit archive-push %p'
CONFIG
pg_ctl -D "$PGDATA" -l log/source -w start
admin -d postgres -f ../bootstrap.sql >/dev/null
refuse 'Expected a fresh PostgreSQL 16' admin -d postgres -f ../bootstrap.sql
migrator_pw=$(openssl rand -hex 24)
api_pw=$(openssl rand -hex 24)
# psql password prompts read stdin in this non-TTY rehearsal.
printf '%s\n%s\n' "$migrator_pw" "$migrator_pw" | admin -d chit -c '\password chit_migrator'
printf '%s\n%s\n' "$api_pw" "$api_pw" | admin -d chit -c '\password chit_api'
dsn="host=localhost dbname=chit sslmode=verify-full sslrootcert=$base/tls/ca.crt"
PGPASSWORD=$migrator_pw goose -dir /work/migrations postgres "$dsn user=chit_migrator" up
PGPASSWORD=$migrator_pw sql "$dsn user=chit_migrator" -f ../restrict-goose.sql
[[ $(admin -d chit -c 'SELECT count(*) FROM goose_db_version WHERE is_applied AND version_id > 0') == 48 ]]
api() { PGPASSWORD=$api_pw sql "$dsn user=chit_api ${2:-}" -c "$1"; }
[[ $(api 'SELECT ssl FROM pg_stat_ssl WHERE pid=pg_backend_pid()') == t ]]
refuse 'certificate verify failed' api 'SELECT 1' "sslrootcert=$base/tls/wrong-ca.crt"
refuse 'does not match host name' api 'SELECT 1' 'host=wrong.invalid hostaddr=127.0.0.1'
refuse 'pg_hba.conf rejects.*no encryption' api 'SELECT 1' 'sslmode=disable'
api "INSERT INTO app_metadata(key,value) VALUES ('restore_probe','new'),('delete_probe','tmp')"
api "UPDATE app_metadata SET value='saved' WHERE key='restore_probe'"
api "DELETE FROM app_metadata WHERE key='delete_probe'"
probe() {
    [[ $(api "SELECT value FROM app_metadata WHERE key='restore_probe'") == saved ]]
    [[ $(api "SELECT count(*) FROM app_metadata WHERE key='delete_probe'") == 0 ]]
    refuse 'permission denied for schema public' api 'CREATE TABLE public.forbidden(id int)'
    refuse 'permission denied for table goose_db_version' api 'SELECT * FROM goose_db_version'
    refuse 'permission denied for table goose_db_version' api 'DELETE FROM goose_db_version WHERE false'
    refuse 'permission denied for sequence goose_db_version_id_seq' api "SELECT nextval('goose_db_version_id_seq')"
    refuse 'permission denied for sequence goose_db_version_id_seq' api 'SELECT * FROM goose_db_version_id_seq'
}
probe
echo 'PASS bootstrap, 48 Goose migrations, API DML, DDL/history denials and TLS checks'
br stanza-create
br check
br --start-fast --type=full backup
br info
pg_ctl -D "$PGDATA" -m fast -w stop
mkdir wrong-key restored
# The same metadata can fail parsing or decryption with an incorrect passphrase.
refuse '\[(Crypto|Format)Error\] unable to load info file.*backup.info' env PGBACKREST_REPO1_CIPHER_PASS="$(openssl rand -hex 32)" \
    pgbackrest --stanza=chit --pg1-path="$base/wrong-key" restore
br --pg1-path="$base/restored" --type=immediate --target-action=promote --archive-mode=off restore
pg_ctl -D "$base/restored" -l log/restored -w start
for _ in {1..60}; do
    if [[ $(admin -d chit -c 'SELECT pg_is_in_recovery()') == f ]]; then break; fi
    sleep 1
done
[[ $(admin -d chit -c "SELECT current_setting('data_directory'),pg_is_in_recovery(),current_setting('archive_mode')") == "$base/restored|f|off" ]]
probe
pg_ctl -D "$base/restored" -m fast -w stop
echo "PASS $mode encrypted full backup, wrong-key denial, isolated physical restore, row and grants"
