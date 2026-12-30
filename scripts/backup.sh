#!/bin/sh
# Backs up the database and uploaded files. Usage: scripts/backup.sh [folder]
# Keeps the newest BACKUP_KEEP backups (default 14).
set -eu
cd "$(dirname "$0")/.."
compose="${COMPOSE:-docker-compose}"
folder="${1:-backups}"
keep="${BACKUP_KEEP:-14}"
umask 077
mkdir -p "$folder"
name="receptionist-$(date +%Y%m%d-%H%M%S)"
work="$folder/.$name"
mkdir "$work"
trap 'rm -rf "$work"' EXIT
$compose exec -T db pg_dump -U receptionist -Fc receptionist >"$work/database.dump"
$compose exec -T api tar -C /data/storage -cf - . >"$work/storage.tar"
# A dump that cannot be listed cannot be restored, so stop here if it is damaged.
$compose exec -T db pg_restore --list <"$work/database.dump" >/dev/null
tar -C "$work" -czf "$folder/$name.tar.gz" database.dump storage.tar
echo "Saved $folder/$name.tar.gz"
echo "Keep your .env file (ENCRYPTION_KEY) somewhere safe too; it is not in this backup."
ls -1t "$folder"/receptionist-*.tar.gz | tail -n +"$((keep + 1))" | while read -r old; do
  rm -- "$old"
  echo "Removed old $old"
done
