#!/bin/sh
# Replaces ALL current data with a backup. Usage: scripts/restore.sh backups/receptionist-....tar.gz
set -eu
cd "$(dirname "$0")/.."
compose="${COMPOSE:-docker-compose}"
file="${1:?Usage: scripts/restore.sh backup.tar.gz}"
[ -f "$file" ] || { echo "$file not found" >&2; exit 1; }
if [ "${CONFIRM:-}" != "restore" ]; then
  printf 'This deletes all current data and replaces it with %s.\nType "restore" to continue: ' "$file"
  read -r answer
  [ "$answer" = "restore" ] || { echo "Stopped. Nothing changed."; exit 1; }
fi
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
tar -C "$work" -xzf "$file" database.dump storage.tar
$compose exec -T db pg_restore --list <"$work/database.dump" >/dev/null
$compose stop worker web
$compose exec -T api sh -c 'find /data/storage -mindepth 1 -delete && tar -C /data/storage -xf -' <"$work/storage.tar"
$compose stop api
$compose exec -T db psql -q -U receptionist -d postgres \
  -c 'DROP DATABASE IF EXISTS receptionist WITH (FORCE)' -c 'CREATE DATABASE receptionist'
$compose exec -T db pg_restore -U receptionist -d receptionist --exit-on-error <"$work/database.dump"
$compose exec -T redis redis-cli FLUSHDB >/dev/null
$compose up -d
echo "Restored $file"
