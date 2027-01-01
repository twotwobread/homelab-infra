#!/bin/bash -p
set -euo pipefail
umask 077
[[ $# == 5 && $EUID == 0 ]]
exec 3< "/proc/$$/environ"
if IFS= read -r -d '' entry <&3; then exit 1; fi
exec 3<&-
export PATH=/usr/sbin:/usr/bin:/sbin:/bin HOME=/root LC_ALL=C
[[ ! -t 0 ]]
IFS= read -r migrator
IFS= read -r api
if IFS= read -r extra || [[ -n $extra ]]; then exit 1; fi
exec </dev/null
here=$(cd "$(dirname "$0")" && pwd)
source "$here/commission-common.sh"
ca=$(realpath "$1"); cert=$(realpath "$2"); key=$(realpath "$3")
goose=$(realpath "$4"); archive=$(realpath "$5")
source /etc/os-release
[[ $ID == ubuntu && $VERSION_ID == 24.04 && $(hostname) == nika ]]
conf=/etc/postgresql/16/chit
state=/var/backups/chit-commission
tls=$conf/commission-tls
client_ca=$tls/ca.pem
[[ ! -e $state && ! -L $state && ! -e $tls && ! -L $tls ]]
[[ $(pg_lsclusters -h | awk '{print $1,$2,$3,$4,$5,$6}') == '16 chit 5432 online postgres /var/lib/postgresql/16/chit' ]]
listener() { ss -H -ltn 'sport = :5432' | awk '{print $4}'; }
[[ $(listener) == 127.0.0.1:5432 ]]
[[ $(getent ahosts chit-db.internal | awk '{print $1}' | sort -u) == 127.0.0.1 ]]
admin() { local db=$1; shift; runuser -u postgres -- setsid --wait psql -XAtqw -v ON_ERROR_STOP=1 -h /var/run/postgresql -p 5432 -d "$db" "$@"; }
[[ $(admin postgres -c "SELECT current_setting('data_directory'),current_setting('config_file'),current_setting('hba_file'),current_setting('listen_addresses'),current_setting('server_version_num')::int/10000,current_setting('password_encryption')") == "/var/lib/postgresql/16/chit|$conf/postgresql.conf|$conf/pg_hba.conf|127.0.0.1|16|scram-sha-256" ]]
[[ $(admin postgres -c "SELECT count(*) FROM pg_stat_activity WHERE backend_type='client backend' AND pid<>pg_backend_pid()") == 0 ]]
[[ $(admin postgres -c "SHOW log_statement") == none ]]
empty_cluster
check_inputs
check_tls
mkdir -m 700 "$state"
migrations=$state/apps/api/migrations
extract_migrations "$archive" "$state"
cp -p "$conf"/{postgresql.conf,pg_hba.conf} "$state/"
reload_config() { pg_ctlcluster 16 chit reload; }
trap restore EXIT
trap 'exit 1' HUP INT TERM
install -d -m 750 -g postgres "$tls"
install -m 644 "$ca" "$client_ca"
install -m 644 "$cert" "$tls/server.pem"
install -m 640 -g postgres "$key" "$tls/server.key"
printf "\nssl = on\nssl_cert_file = '%s/server.pem'\nssl_key_file = '%s/server.key'\n" "$tls" "$tls" >> "$conf/postgresql.conf"
sed 's/API_SOURCE_CIDR/127.0.0.1\/32/' "$here/pg_hba.conf.example" > "$conf/pg_hba.conf"
[[ $(admin postgres -c 'SELECT count(*) FROM pg_hba_file_rules WHERE error IS NOT NULL') == 0 ]]
[[ $(admin postgres -c 'SELECT count(*) FROM pg_file_settings WHERE error IS NOT NULL') == 0 ]]
reload_config
for _ in {1..20}; do
    [[ $(admin postgres -c 'SHOW ssl_cert_file') != "$tls/server.pem" ]] || break
    sleep 0.25
done
[[ $(admin postgres -c "SHOW ssl_cert_file") == "$tls/server.pem" && $(listener) == 127.0.0.1:5432 ]]
schema
