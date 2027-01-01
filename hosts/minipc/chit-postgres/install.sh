#!/bin/bash -p
set -euo pipefail

die() { echo "Refused: $*" >&2; exit 1; }
(( $# == 0 )) || die 'arguments'
exec 3< "/proc/$$/environ"
if IFS= read -r -d '' entry <&3; then die 'use sudo env -i'; fi
exec 3<&-
export PATH=/usr/sbin:/usr/bin:/sbin:/bin HOME=/root LC_ALL=C
export DEBIAN_FRONTEND=noninteractive NEEDRESTART_SUSPEND=1
cd /
(( EUID == 0 )) || die 'requires sudo'
[[ $(hostname) == nika ]] || die 'hostname'
source /etc/os-release
[[ $ID == ubuntu && $VERSION_ID == 24.04 ]] || die 'OS'

common=(libjson-perl postgresql-client-common ssl-cert postgresql-common)
server=(libllvm17t64 libpq5 postgresql-client-16 postgresql-16)
version=16.16-0ubuntu0.24.04.1
apt=(apt-get --no-install-recommends --no-remove)
state=/var/lib/chit-pg16-install
conf=/etc/postgresql-common/createcluster.conf

absent() { [[ ! -e $1 && ! -L $1 ]] || die "existing $1"; }
fresh() {
    local dir entries listeners sockets processes
    for dir in /etc/postgresql /var/lib/postgresql; do
        [[ ! -L $dir ]] || die "$dir symlink"
        if [[ -e $dir ]]; then
            entries=$(find "$dir" -mindepth 1 -print -quit)
            [[ -z $entries ]] || die "$dir contains data"
        fi
    done
    listeners=$(ss -H -ltn 'sport = :5432')
    sockets=$(ss -H -lx)
    processes=$(ps -eo comm=)
    [[ -z $listeners && $sockets != *'.s.PGSQL.5432'* ]] || die 'listener'
    [[ ! $processes =~ (^|[[:space:]])(postgres|postmaster)($|[[:space:]]) ]] || die 'server process'
    for dir in /run/postgresql /tmp; do
        absent "$dir/.s.PGSQL.5432"
        absent "$dir/.s.PGSQL.5432.lock"
    done
}

# Compare the whole simulated transaction with the measured fresh-host package set.
plan() {
    local output expected actual
    output=$("${apt[@]}" -s install "$@")
    if grep -Eq '^Inst [^ ]+ \[' <<< "$output"; then die 'existing package replacement'; fi
    expected=$(printf '%s\n' "${@%%=*}" | sort)
    actual=$(awk '$1=="Inst" {print $2}' <<< "$output" | sort)
    [[ $expected == "$actual" && $output != *'Remv '* ]] || die 'APT plan'
    grep -Eq "^0 upgraded, $# newly installed, 0 to remove" <<< "$output" || die 'APT summary'
}
absent "$state"
absent /etc/postgresql-common
if getent passwd postgres >/dev/null || getent group postgres >/dev/null; then die 'existing postgres identity'; fi
audit=$(dpkg --audit)
[[ -z $audit ]] || die 'dpkg pending'
packages=$(dpkg-query -W -f='${binary:Package}\n')
if grep -Eq '^postgresql(-|:|$)' <<< "$packages"; then die 'existing PostgreSQL package'; fi
fresh
server[2]+="=$version"
server[3]+="=$version"
plan "${common[@]}" "${server[@]}"
plan "${common[@]}"
umask 077
mkdir -m 700 "$state" # Permanent receipt, including interrupted installations.

# Recheck the .deb set under APT's lock immediately before unpack.
cat > "$state/check-debs" <<'CHECK'
#!/bin/bash -p
set -eu
names=()
while IFS= read -r deb; do
    name=$(dpkg-deb -f "$deb" Package)
    status=$(dpkg-query -W -f='${db:Status-Status}' "$name" 2>/dev/null) || status=unknown
    [[ $status == unknown || $status == not-installed ]] || exit 1
    names+=("$name")
done
printf '%s\n' "${names[@]}" | sort | cmp - /var/lib/chit-pg16-install/expected
CHECK
chmod 700 "$state/check-debs"
install_stage() {
    printf '%s\n' "${@%%=*}" | sort > "$state/expected"
    "${apt[@]}" -y -o "DPkg::Pre-Install-Pkgs::=$state/check-debs" install "$@"
}
umask 022
install_stage "${common[@]}"
[[ -f $conf && ! -L $conf ]] || die 'missing regular createcluster.conf'
fresh
plan "${server[@]}"
cp -a "$conf" "$state/original.conf"
restore() {
    cp -a "$state/original.conf" "$conf.chit-restore" && mv -T "$conf.chit-restore" "$conf"
}
absent "$conf.chit-restore"
trap 'rc=$?; restore || exit 1; exit "$rc"' EXIT
trap 'exit 1' HUP INT TERM
printf 'create_main_cluster = false\n' > "$conf"
install_stage "${server[@]}"
fresh
clusters=$(pg_lsclusters -h)
[[ -z $clusters ]] || die 'registered cluster'
pg_createcluster --port=5432 --start-conf=manual 16 chit -- \
    --auth-local=peer --auth-host=scram-sha-256 --data-checksums --encoding=UTF8
append_loopback() {
    [[ -f $1 && ! -L $1 ]] || die 'missing regular cluster configuration'
    printf "%s\n" "" "listen_addresses = '127.0.0.1'" >> "$1"
}
append_loopback /etc/postgresql/16/chit/postgresql.conf
restore
trap - EXIT HUP INT TERM
pg_ctlcluster 16 chit start
result=$(runuser -u postgres -- /usr/lib/postgresql/16/bin/psql -XAtw \
    -h /var/run/postgresql -p 5432 -d postgres -c \
    "SELECT current_setting('data_directory'), current_setting('listen_addresses'), current_setting('server_version_num')::int / 10000")
[[ $result == '/var/lib/postgresql/16/chit|127.0.0.1|16' ]] || die 'runtime settings'
listeners=$(ss -H -ltn 'sport = :5432')
[[ $(awk '{print $4}' <<< "$listeners") == 127.0.0.1:5432 ]] || die 'runtime listener'
echo '16/chit started on 127.0.0.1:5432 (manual)'
