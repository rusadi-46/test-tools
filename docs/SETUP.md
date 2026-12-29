# Setup dan deploy TestForge

Tiga cara menjalankan TestForge: **lokal** (pengembangan atau dipakai sendiri), **VPS** (service internal tim), dan **Docker**. Cara kerja sistem ada di [FLOW-SYSTEM.md](FLOW-SYSTEM.md); detail konfigurasi Nginx + HTTPS ada di [DEPLOY.md](DEPLOY.md).

> TestForge bisa mengirim beban besar ke host mana pun, menyimpan kredensial DB/Redis, dan mengendalikan browser. Pasang sebagai alat internal: akses hanya lewat VPN/IP kantor, isi `STRESS_API_TOKEN`, dan uji hanya sistem yang berizin.

## Pilih cara

| | Lokal | VPS (systemd) | Docker |
|---|---|---|---|
| Cocok untuk | Dipakai sendiri, development | Dipakai tim, jalan terus | Mudah dipindah, lingkungan seragam |
| Browser UAT | Google Chrome (atau Chromium) | Chrome atau Chromium | Chromium di dalam image |
| Recorder UAT | Ya (butuh layar) | Tidak (tanpa layar) | Tidak |
| Upaya | Rendah | Sedang | Rendah |

Kebutuhan umum: **Python 3.11+** (Locust mensyaratkan ini; dikembangkan dengan 3.14), akses jaringan dari mesin penguji ke target yang diuji.

---

## 1. Lokal

### 1.1 Instal

```bash
git clone <url-repo> testforge && cd testforge
python3 -m venv env
env/bin/pip install -r requirements.txt           # tambah: -r requirements-db.txt bila target MySQL
```

Browser untuk UAT, pilih salah satu:

```bash
# a) Google Chrome sudah terpasang di komputer -> tidak perlu apa-apa (channel default "chrome").
# b) tanpa Chrome: unduh Chromium bawaan Playwright
env/bin/playwright install chromium
export UAT_BROWSER_CHANNEL=          # kosong = pakai Chromium bawaan Playwright
```

Bila channel `chrome` tidak bisa dibuka, runner otomatis jatuh ke Chromium (dicatat di log); jadi langkah (b) cukup tanpa mengubah env asalkan Chromium sudah diunduh.

### 1.2 Jalankan

```bash
env/bin/python -m stresstest serve              # http://127.0.0.1:8000
env/bin/python -m stresstest serve --port 9000  # port lain
```

Server hanya listen di `127.0.0.1`. Isi token bila perlu: `STRESS_API_TOKEN=rahasia env/bin/python -m stresstest serve` (UI akan meminta token).

Data yang dibuat di folder project (diabaikan git): `data/`, `runs/`, `storage/`.

### 1.3 Cek berhasil

```bash
curl -s http://127.0.0.1:8000/api/system | head -c 200     # tambahkan -H "X-API-Token: ..." bila token diisi
env/bin/python -m pytest tests -q                           # seluruh tes (tes UAT menjalankan browser sungguhan, ±4 menit)
```

Buka `http://127.0.0.1:8000`, lalu menu **UAT Otomasi → Ringkasan UAT** dan **Panduan**.

### 1.4 UAT lewat CLI (tanpa UI)

```bash
env/bin/python -m uat import FILE.xlsx --commit --project "Nama Project"
env/bin/python -m uat run <suite_id> --headed         # --case, --screenshots, --timeout tersedia
```

### 1.5 Rahasia untuk step UAT

Step UAT merujuk rahasia lewat `${env:UAT_NAMA}` (hanya variabel berawalan `UAT_`). Set di environment proses server, mis. `UAT_PASSWORD=... env/bin/python -m stresstest serve`.

---

## 2. VPS (Ubuntu 24.04 / Debian 12 + systemd)

Pemasangan inti (user khusus, virtualenv, file env, service systemd, Nginx + HTTPS, firewall, backup, update) dijelaskan lengkap di **[DEPLOY.md](DEPLOY.md)**. Bagian ini hanya menambah yang spesifik untuk **UAT**.

### 2.1 Ringkasan urutan

1. Ikuti [DEPLOY.md](DEPLOY.md) langkah 2–9 (paket sistem, kode di `/opt/testforge/app`, venv, `/etc/testforge/testforge.env`, service, Nginx, firewall).
2. Pasang browser untuk UAT (2.2).
3. Tambahkan variabel UAT ke file env (2.3), beri akses tulis folder data (2.4), restart service.
4. Verifikasi (2.5).

### 2.2 Browser untuk UAT di server tanpa layar

Server tidak punya Chrome; pakai Chromium bawaan Playwright. Pustaka sistemnya dipasang dengan satu perintah (butuh sudo):

```bash
cd /opt/testforge/app
sudo env/bin/playwright install-deps chromium                      # pustaka sistem (libnss3, dll.)
sudo -u testforge PLAYWRIGHT_BROWSERS_PATH=/opt/testforge/pw-browsers env/bin/playwright install chromium
```

Lalu di `/etc/testforge/testforge.env`:

```ini
PLAYWRIGHT_BROWSERS_PATH=/opt/testforge/pw-browsers
UAT_BROWSER_CHANNEL=
```

`UAT_BROWSER_CHANNEL=` yang dikosongkan membuat runner memakai Chromium. Jangan lupa `Pillow` ikut terpasang lewat `requirements.txt` (dipakai visual regression).

### 2.3 Variabel UAT di `/etc/testforge/testforge.env`

```ini
# rahasia yang dirujuk step UAT sebagai ${env:UAT_PASSWORD}
UAT_PASSWORD=...
# opsional
# UAT_UPLOAD_DIR=/opt/testforge/data/uat_files
# UAT_DB_URL=sqlite:////opt/testforge/data/uat.db
```

### 2.4 Izin folder

Service di [DEPLOY.md](DEPLOY.md) memakai `ProtectSystem=full` dan `ReadWritePaths=/opt/testforge`. Folder tulis UAT berada di bawah `/opt/testforge/app` (`data/`, `storage/`, `runs/`) sehingga sudah tercakup. Pastikan dimiliki user `testforge`:

```bash
sudo -u testforge mkdir -p /opt/testforge/app/{data,storage,runs}
sudo chown -R testforge:testforge /opt/testforge
sudo systemctl restart testforge
```

Bila `ProtectSystem` terlalu ketat untuk Chromium di server Anda dan browser gagal start, periksa `journalctl -u testforge -n 100` sebelum melonggarkan pengaturan apa pun.

### 2.5 Verifikasi

```bash
sudo -u testforge /opt/testforge/app/env/bin/python -m uat --help
curl -s -H "X-Api-Token: $TOKEN" http://127.0.0.1:8000/api/uat/overview
```

Dari browser: **Impor UAT Script** → unggah Excel → **Test Suites** → jalankan satu case dan pastikan screenshot muncul di **Live Execution**.

### 2.6 Backup tambahan

Selain yang ada di [DEPLOY.md](DEPLOY.md): `/opt/testforge/app/data/uat.db` (SQLite mode WAL: backup dengan `deploy/backup-db.sh`, bukan `cp`; jadwal harian dan pembersihan data lama: [DEPLOY.md](DEPLOY.md) bagian 13.4), `/opt/testforge/app/data/uat_files/`, dan `/opt/testforge/app/storage/baselines/` (baseline visual). `storage/projects/` berisi bukti dan boleh dibersihkan berkala.

### 2.7 Batasan di VPS

- **Recorder tidak bisa dipakai** (butuh layar). Rekam di komputer lokal; atau susun step lewat editor.
- Satu proses uvicorn saja, satu execution UAT aktif sekaligus.

---

## 3. Docker

File yang disediakan di root repo: `Dockerfile`, `docker-compose.yml`, `.dockerignore`, `.env.example`.

### 3.1 Jalankan dengan Compose

```bash
cp .env.example .env
# isi STRESS_API_TOKEN (wajib), mis.:  openssl rand -hex 32
docker compose up -d --build
docker compose logs -f testforge
```

Buka `http://127.0.0.1:8000` dan isi token saat diminta. Port hanya dipublikasikan ke `127.0.0.1`; untuk akses tim, pasang Nginx + HTTPS di host seperti pada [DEPLOY.md](DEPLOY.md) bagian 8 (`proxy_pass http://127.0.0.1:8000`).

### 3.2 Yang ada di image

| Hal | Nilai |
|---|---|
| Basis | `python:3.12-slim-bookworm` |
| Browser UAT | Chromium bawaan Playwright, `UAT_BROWSER_CHANNEL` kosong |
| User | `testforge` (non-root, uid 10001) |
| Perintah | `python -m stresstest serve --host 0.0.0.0 --port 8000` |
| Volume | `testforge-data` → `/app/data`, `testforge-runs` → `/app/runs`, `testforge-storage` → `/app/storage` |
| `shm_size` | 1 GB (Chromium crash dengan `/dev/shm` default 64 MB) |
| `init` | `true` (membersihkan subproses Locust dan Chromium) |
| Batas resource | `mem_limit` 4 GB (ubah: `TESTFORGE_MEM_LIMIT` di `.env`), `pids_limit` 2048; CPU tidak dibatasi agar hasil uji valid |
| Log | `json-file` dirotasi 10 MB × 3 file |

### 3.3 Operasi sehari-hari

```bash
docker compose ps
docker compose restart testforge              # setelah mengubah .env
docker compose up -d --build                  # update versi: tarik kode, bangun ulang
docker compose down                           # berhenti; volume (data) tetap
docker compose down -v                        # HATI-HATI: menghapus semua volume = semua data
```

Pemeliharaan (script di `/app/deploy`; panduan: [DEPLOY.md](DEPLOY.md) bagian 13.4):

```bash
# APP_DIR wajib diberikan: default script adalah /opt/testforge/app (layout VPS), bukan /app
docker compose exec -e APP_DIR=/app testforge /app/deploy/prune-old-data.sh              # dry-run; tambah --apply untuk menghapus
docker compose exec -e APP_DIR=/app testforge /app/deploy/backup-db.sh /app/data/backup  # backup konsisten database UAT (mode WAL)
```

Jadwalkan lewat cron host bila perlu, mis. `30 3 * * * cd /path/testforge && docker compose exec -T -e APP_DIR=/app testforge /app/deploy/prune-old-data.sh --apply`.

Backup volume:

```bash
docker run --rm -v testforge_testforge-data:/d -v "$PWD":/b alpine tar czf /b/testforge-data.tgz -C /d .
```

(Nama volume diawali nama folder project; cek dengan `docker volume ls`.)

### 3.4 Rahasia dan scenario

- Rahasia scenario (`${NAMA}`) dan UAT (`UAT_*`) ditaruh di `.env`, lalu `docker compose up -d` agar dimuat ulang. `.env` sudah ada di `.gitignore`.
- Scenario dan locustfile ikut di-copy ke image saat build. Untuk mengubahnya tanpa build ulang, mount folder dari host dengan menambahkan di `volumes:` compose, mis. `./scenarios:/app/scenarios`.
- Tombol **Update file** (locustfile) di Docker butuh dua mount: `./locustfiles:/app/locustfiles` (bisa ditulis uid 10001) dan folder sumber, mis. `/path/ke/locust:/sumber:ro`, lalu isi path `/sumber/locustfile.py` di `locustfiles/sources.json`. Tanpa itu, jalankan update di host lalu build ulang image.
- Upload UAT: taruh file di volume data pada `/app/data/uat_files` (mis. `docker compose cp berkas.pdf testforge:/app/data/uat_files/`).

### 3.5 Batasan di Docker

- **Recorder tidak tersedia** (tidak ada layar di container).
- Chrome resmi tidak ada di image; UAT memakai Chromium bawaan Playwright, jadi hasil rendering bisa sedikit berbeda dari Chrome desktop. Baseline visual sebaiknya dibuat di lingkungan yang sama dengan tempat run berikutnya.
- Container butuh jaringan ke target. Target yang hanya ada di `localhost` host tidak terjangkau dari container: pakai IP/hostname host, atau `network_mode: host` (Linux) bila memang perlu.

---

## 4. Variabel environment

| Variabel | Fungsi | Default |
|---|---|---|
| `STRESS_API_TOKEN` | Token API (header `X-API-Token`) | kosong = terbuka; **wajib** di VPS/Docker |
| `STRESS_DATA_DIR` | Lokasi profil koneksi | `<app>/data` |
| `UAT_DB_URL` | Database UAT | SQLite `<app>/data/uat.db` |
| `UAT_UPLOAD_DIR` | Folder file upload UAT | `<app>/data/uat_files` |
| `UAT_SQLITE_WAL` | `0` mematikan mode WAL SQLite (untuk `data/` di NFS/SMB) | `1` |
| `TESTFORGE_MEM_LIMIT` | Batas memori container (compose) | `4g` |
| `UAT_BROWSER_CHANNEL` | `chrome` atau kosong (Chromium) | `chrome` |
| `PLAYWRIGHT_BROWSERS_PATH` | Lokasi unduhan browser Playwright | bawaan Playwright |
| `UAT_*` | Rahasia step (`${env:UAT_...}`) | — |

## 5. Masalah umum

| Gejala | Solusi |
|---|---|
| `Executable doesn't exist ... chromium` | Browser belum diunduh: `playwright install chromium` (pakai `PLAYWRIGHT_BROWSERS_PATH` yang sama dengan service). |
| `error while loading shared libraries` saat browser start | Pustaka sistem kurang: `sudo playwright install-deps chromium`. |
| Halaman Chromium crash di Docker | `shm_size` terlalu kecil; pastikan `shm_size: "1gb"` di compose. |
| Recorder gagal membuka browser | Tidak ada layar (VPS/Docker). Rekam secara lokal. |
| UI tanpa gaya/ikon | Browser pengguna tidak bisa mengakses CDN. |
| API 401 | Token di UI tidak sama dengan `STRESS_API_TOKEN`. |
| Compose berhenti dengan pesan `isi STRESS_API_TOKEN` | `.env` belum dibuat atau token kosong. |
| Run uji beban ditolak: env belum di-set | Tambahkan variabel ke `.env` / file env service lalu restart. |
