#!/usr/bin/env bash
# Local SQL and logical restore rehearsal. No host ports or external DB access.
set -euo pipefail
repo=${1:?Pass the Chit source checkout}
rev=$(git -C "$repo" rev-parse --verify "${2:-HEAD}^{commit}")
dir=$(mktemp -d)
db=''
cleanup() {
  if [[ -n $db ]]; then docker rm -f "$db" >/dev/null; fi
  rm -rf "$dir"
}
trap cleanup EXIT
git -C "$repo" archive "$rev" apps/api/migrations | tar -x -C "$dir"
db=$(docker run --pull=never --network none -d --rm --tmpfs /var/lib/postgresql/data -e POSTGRES_HOST_AUTH_METHOD=trust postgres:16-alpine)
for _ in {1..60}; do
  if docker exec "$db" pg_isready -h 127.0.0.1 -U postgres -q; then break; fi
  sleep 1
done
sql() { docker exec -i "$db" psql -qXAt -v ON_ERROR_STOP=1 "$@"; }
sql -U postgres < "$(dirname "$0")/bootstrap.sql"
if sql -U postgres < "$(dirname "$0")/bootstrap.sql" 2>/dev/null; then exit 1; fi
# Only use this shortcut for Chit's transactional SQL Up sections, not production migrations.
count=0
for f in "$dir"/apps/api/migrations/*.sql; do
  grep -qx -- '-- +goose Up' "$f"
  grep -qx -- '-- +goose Down' "$f"
  if grep '^-- +goose ' "$f" | grep -Ev '^-- \+goose (Up|Down|StatementBegin|StatementEnd)$'; then exit 1; fi
  sed '/^-- +goose Down/,$d' "$f" | sql -U chit_migrator -d chit -1 -f - >/dev/null
  ((++count))
done
echo "Applied $count SQL Up sections from $rev"
api() { sql -U chit_api -d "$1" -c "$2"; }
api chit "INSERT INTO app_metadata(key,value) VALUES ('restore_probe','ok')"
if api chit 'CREATE TABLE public.forbidden(id int)' 2>/dev/null; then exit 1; fi
docker exec "$db" createdb -U postgres -T template0 restored
docker exec "$db" pg_dump -U postgres -Fc chit | docker exec -i "$db" pg_restore -U postgres --exit-on-error -d restored
for database in chit restored; do
  [[ $(api "$database" "SELECT value FROM app_metadata WHERE key='restore_probe'") == ok ]]
  [[ $(api "$database" "SELECT value FROM app_metadata WHERE key='schema'") == initialized ]]
done
echo "Runtime grants, DDL denial, bootstrap rerun rejection and local logical restore passed"
