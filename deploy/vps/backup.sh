#!/bin/bash
# Run via indexleaf-backup.service as the PostgreSQL system user.
set -euo pipefail
umask 077
cd /var/backups/indexleaf
tmp=$(mktemp .incomplete-XXXXXXXX)
trap 'rm -f -- "$tmp"' EXIT
pg_dump --format=custom --no-owner --no-privileges --file="$tmp" indexleaf
# A readable table of contents catches truncation of the header. Also test a real restore.
pg_restore --list "$tmp" >/dev/null
name="indexleaf-$(date -u +%Y%m%dT%H%M%S%NZ).dump"
mv -- "$tmp" "$name"
echo "Created $name"
# A failed dump never removes previous copies.
find . -maxdepth 1 -type f -name 'indexleaf-*.dump' -mtime +6 -delete
