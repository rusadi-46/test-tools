#!/usr/bin/env bash
# Hapus hasil run uji beban dan bukti UAT yang lebih tua dari RETENTION_DAYS.
# Default DRY-RUN (hanya menampilkan); tambahkan --apply untuk benar-benar menghapus.
#   deploy/prune-old-data.sh [--apply]
# Env: APP_DIR (default /opt/testforge/app), RETENTION_DAYS (default 30).
# Tidak menyentuh: data/ (database, profil koneksi, upload) dan storage/baselines/ (baseline visual).
# Catatan: menghapus storage/projects/*/executions/<id> membuat screenshot/laporan execution itu tidak bisa dibuka lagi
# dari UI, sedangkan barisnya di database tetap ada. Pilih RETENTION_DAYS sesuai kebutuhan audit.
set -euo pipefail

APP_DIR="${APP_DIR:-/opt/testforge/app}"
DAYS="${RETENTION_DAYS:-30}"
APPLY=0
[[ "${1:-}" == "--apply" ]] && APPLY=1
[[ "$DAYS" =~ ^[0-9]+$ ]] || { echo "RETENTION_DAYS harus angka" >&2; exit 2; }
[[ -d "$APP_DIR/runs" ]] || { echo "folder tidak ditemukan: $APP_DIR/runs" >&2; exit 2; }

targets=()
# runs/<12 hex>: lewati run yang masih berjalan (meta.json diubah terus selama run, jadi mtime-nya baru)
while IFS= read -r -d '' d; do targets+=("$d"); done < <(
  find "$APP_DIR/runs" -mindepth 1 -maxdepth 1 -type d -regextype posix-extended -regex '.*/[0-9a-f]{12}' -mtime +"$DAYS" -print0)
if [[ -d "$APP_DIR/storage/projects" ]]; then
  while IFS= read -r -d '' d; do targets+=("$d"); done < <(
    find "$APP_DIR/storage/projects" -mindepth 3 -maxdepth 3 -type d -path '*/executions/*' -mtime +"$DAYS" -print0)
fi

echo "${#targets[@]} folder lebih tua dari ${DAYS} hari"
for d in "${targets[@]}"; do
  if (( APPLY )); then rm -rf -- "$d" && echo "dihapus: $d"; else echo "[dry-run] $d"; fi
done
(( APPLY )) || echo "Dry-run. Jalankan ulang dengan --apply untuk menghapus."
