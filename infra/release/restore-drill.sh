#!/bin/sh
# A new database is required. Never replace or clean an existing database.
set -eu
: "${PGHOST:?}" "${PGUSER:?}" "${1:?Provide a custom-format backup}"
db="tonight_drill_$(date -u +%Y%m%d%H%M%S)_$$"
createdb "$db"
trap 'dropdb "$db"' EXIT
pg_restore --single-transaction --no-owner --no-privileges --dbname="$db" "$1"
psql -X -v ON_ERROR_STOP=1 -d "$db" -c 'SELECT version_num FROM alembic_version' \
    -c 'SELECT count(*) AS venues FROM venues' -c 'SELECT count(*) AS bookings FROM bookings' -c 'SELECT count(*) AS payments FROM payments'
echo "Restore drill succeeded"
