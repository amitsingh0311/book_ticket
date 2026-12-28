#!/bin/sh
set -eu
umask 077
: "${PGHOST:?}" "${PGUSER:?}" "${PGDATABASE:?}"
dir=${BACKUP_DIR:-/backups}
mkdir -p "$dir"
while :; do
    stamp=$(date -u +%Y%m%dT%H%M%SZ)
    file="$dir/tonight-$stamp.dump"
    trap 'rm -f "$file.partial"' EXIT
    pg_dump --format=custom --no-owner --no-privileges --file="$file.partial"
    pg_restore --list "$file.partial" >/dev/null
    mv "$file.partial" "$file"
    echo "Backup completed $stamp"
    find "$dir" -type f -name 'tonight-????????T??????Z.dump' -mtime +13 -exec rm -f '{}' ';'
    [ "${CONTINUOUS:-0}" = 1 ] || exit 0
    sleep 86400
done
