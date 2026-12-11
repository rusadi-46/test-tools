#!/usr/bin/env bash
# Backup konsisten database UAT (SQLite mode WAL). JANGAN menyalin uat.db dengan cp saat server jalan:
# data yang baru ditulis masih ada di uat.db-wal sehingga salinan bisa tidak lengkap.
#   deploy/backup-db.sh [folder-tujuan]
# Env: APP_DIR (default /opt/testforge/app), KEEP (jumlah backup disimpan, default 14).
set -euo pipefail

APP_DIR="${APP_DIR:-/opt/testforge/app}"
DEST="${1:-/opt/testforge/backup}"
KEEP="${KEEP:-14}"
DB="$APP_DIR/data/uat.db"
[[ -f "$DB" ]] || { echo "database tidak ditemukan: $DB" >&2; exit 2; }
command -v sqlite3 >/dev/null || { echo "pasang dulu: sudo apt install sqlite3" >&2; exit 2; }

mkdir -p "$DEST"
out="$DEST/uat-$(date +%Y%m%d-%H%M%S).db"
sqlite3 "$DB" ".backup '$out'"
gzip -f "$out"
echo "backup: $out.gz"
ls -1t "$DEST"/uat-*.db.gz | tail -n +"$((KEEP + 1))" | xargs -r rm -f --
