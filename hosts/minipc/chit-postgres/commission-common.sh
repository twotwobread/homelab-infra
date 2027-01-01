# Sourced by commission.sh and the isolated drill.
check_inputs() {
    [[ $migrator =~ ^[[:xdigit:]]{64}$ && $api =~ ^[[:xdigit:]]{64}$ && $api != "$migrator" ]] || return 1
    [[ $(sha256sum < "$goose" | cut -d' ' -f1) == 8b3eee9845cd87d827ba1abddb85235fb3684f9fb1666426f647ddd12fd29efe ]]
}
extract_migrations() {
    local archive=$1 dest=$2
    [[ $(sha256sum < "$archive" | cut -d' ' -f1) == 13df4e23ae5b4e2fe11546f554ea1795eb1494de8c1aa785351c8e2b629dd142 ]] || return 1
    tar -xf "$archive" -C "$dest"
}
check_tls() {
    openssl x509 -in "$ca" -noout -ext basicConstraints | grep -q 'CA:TRUE' || return 1
    [[ $(openssl x509 -in "$cert" -noout -subject -nameopt RFC2253) != "subject=$(openssl x509 -in "$cert" -noout -issuer -nameopt RFC2253 | cut -d= -f2-)" ]] || return 1
    openssl verify -CAfile "$ca" -no-CApath -no-CAstore -purpose sslserver -verify_hostname chit-db.internal "$cert" || return 1
    openssl x509 -in "$cert" -noout -ext subjectAltName | tr ',' '\n' | grep -Eq '^[[:space:]]*DNS:chit-db\.internal[[:space:]]*$' || return 1
    openssl x509 -in "$cert" -pubkey -noout | cmp - <(openssl pkey -passin pass: -in "$key" -pubout)
}
empty_cluster() {
    local db
    [[ $(admin postgres -c "SELECT string_agg(datname,',' ORDER BY datname) FROM pg_database") == postgres,template0,template1 ]] || return 1
    for db in postgres template1; do
        admin "$db" <<'SQL' || return 1
DO $$
DECLARE rel regclass; found_user boolean;
BEGIN
  FOR rel IN SELECT c.oid::regclass FROM pg_class c JOIN pg_attribute a ON a.attrelid=c.oid
    WHERE c.relnamespace='pg_catalog'::regnamespace AND c.relkind='r' AND a.attname='oid'
  LOOP
    EXECUTE format('SELECT EXISTS (SELECT FROM %s WHERE oid >= 16384)',rel) INTO found_user;
    IF found_user THEN RAISE EXCEPTION 'Existing objects in %', rel; END IF;
  END LOOP;
END $$;
SQL
    done
}
restore() {
    local rc=$?
    if ((rc)); then
        cp -p "$state"/{postgresql.conf,pg_hba.conf} "$conf/"
        reload_config
        echo "Configuration restored. Inspect database and $state before further action." >&2
    fi
}
schema() {
    local role secret dsn stmt result
    admin postgres -f "$here/bootstrap.sql"
    for role in chit_migrator chit_api; do
        secret=$api
        [[ $role != chit_migrator ]] || secret=$migrator
        printf '%s\n%s\n' "$secret" "$secret" | admin chit -c "\password $role" 2>/dev/null
    done
    dsn="host=chit-db.internal port=5432 dbname=chit sslmode=verify-full sslrootcert=$client_ca"
    PGPASSWORD=$migrator "$goose" -dir "$migrations" postgres "$dsn user=chit_migrator" up
    PGPASSWORD=$migrator psql -Xqw -v ON_ERROR_STOP=1 "$dsn user=chit_migrator" -f "$here/restrict-goose.sql"
    [[ $(admin chit -c 'SELECT array_agg(version_id ORDER BY version_id) = ARRAY(SELECT generate_series(1,48)::bigint) FROM goose_db_version WHERE is_applied AND version_id>0') == t ]]
    for stmt in 'SELECT * FROM goose_db_version' 'DELETE FROM goose_db_version WHERE false' \
        "SELECT nextval('goose_db_version_id_seq')" 'CREATE TABLE public.commission_probe(id int)'; do
        if result=$(PGPASSWORD=$api psql -Xqw -v VERBOSITY=verbose "$dsn user=chit_api" -c "$stmt" 2>&1); then return 1; fi
        [[ $result == *'42501:'* ]]
    done
    echo 'PASS 48 migrations and API history, sequence and DDL denials'
}
