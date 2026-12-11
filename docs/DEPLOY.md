# Deploy TestForge ke VPS

> Ringkasan tiga cara menjalankan (lokal, VPS, Docker) dan langkah tambahan untuk **UAT otomasi** (browser, folder data) ada di [SETUP.md](SETUP.md). Cara kerja sistem: [FLOW-SYSTEM.md](FLOW-SYSTEM.md).

Panduan memasang TestForge (konsol uji beban + verifikasi DB/Redis) di VPS Linux (Ubuntu/Debian) sebagai service internal: berjalan di belakang Nginx dengan HTTPS, dilindungi token API, dan tidak terbuka ke publik.

> TestForge bisa mengirim beban besar ke host mana pun dan menyimpan kredensial DB/Redis. Perlakukan seperti alat internal berisiko tinggi: akses hanya lewat VPN/IP kantor, dan hanya uji sistem yang berizin.

## 1. Gambaran

```
Browser (VPN / IP kantor)
   │ HTTPS 443
   ▼
Nginx  ── TLS, batas IP, (opsional) basic auth
   │ http://127.0.0.1:8000
   ▼
TestForge (uvicorn, 1 proses, systemd)  ──►  Locust (subproses, bisa multi-proses)  ──►  target API
   │                                       └►  DB / Redis target (cek read-only)
   └─ data/  (profil koneksi)   runs/  (hasil run)
```

Hal penting dari desain aplikasi:

| Fakta | Akibat untuk deploy |
|---|---|
| Status run aktif disimpan di memori proses server | Jalankan **1 proses** uvicorn saja. Jangan pakai `--workers`, gunicorn multi-worker, atau beberapa replika. |
| `serve` default listen di `127.0.0.1:8000` | Biarkan begitu; yang terbuka ke luar hanya Nginx. |
| Token API dari env `STRESS_API_TOKEN`, dikirim UI lewat header `X-Api-Token` | Wajib diisi di VPS. UI otomatis menampilkan kolom token saat server membalas 401. |
| UI memakai polling HTTP biasa (tanpa websocket) | Konfigurasi Nginx cukup reverse proxy standar. |
| Bootstrap, Tabler Icons, Chart.js, dan font dimuat dari CDN | **Browser** pengguna butuh akses internet ke `cdn.jsdelivr.net` dan `fonts.googleapis.com`. VPS-nya sendiri tidak. |
| `${ENV}` di scenario dibaca dari environment proses server | Env scenario (mis. `QUOTA_KEY`, `NIK_PREFIX_VALID`) diset di file env service, lalu restart. |
| Profil koneksi disimpan di `$STRESS_DATA_DIR/connections.json` (izin 600); hasil run di `<folder aplikasi>/runs/` | Dua folder ini yang perlu di-backup dan tidak boleh ikut ditimpa saat update. |

## 2. Kebutuhan VPS

- Ubuntu 24.04 atau Debian 12 (disarankan), akses sudo.
- **Python 3.11 atau lebih baru**: Locust versi yang dipakai mensyaratkan `>=3.11`. Ubuntu 24.04 membawa 3.12 dan Debian 12 membawa 3.11. Ubuntu 22.04 hanya membawa 3.10, jadi pasang Python baru dulu (mis. dari PPA deadsnakes: `sudo add-apt-repository ppa:deadsnakes/ppa && sudo apt install python3.12 python3.12-venv python3.12-dev`, lalu pakai `python3.12` di langkah 5). Aplikasi ini dikembangkan dan dites dengan **Python 3.14**.
- CPU: generator beban memakan CPU. Patokan dari benchmark lokal: 1 core ≈ 3.000 req/dtk dengan client `fast` (FastHttpUser). Mode otomatis memakai 1 proses Locust per 100 user, maksimal sejumlah core.
- RAM: 2 GB cukup untuk ratusan user; tambah bila ribuan user.
- Jaringan: VPS harus bisa menjangkau host target, DB, dan Redis yang diuji (cek DNS, VPN, atau proxy yang dipakai scenario).

## 3. Siapkan server

```bash
sudo apt update
sudo apt install -y python3 python3-venv python3-dev build-essential nginx rsync
# opsional: redis-tools / postgresql-client / mysql-client untuk cek koneksi manual

# user khusus tanpa login shell
sudo useradd --system --create-home --home-dir /opt/testforge --shell /usr/sbin/nologin testforge
```

## 4. Salin kode

Folder project belum memakai git, jadi salin dari mesin lokal dengan `rsync`. **Jangan** ikut menyalin `env/`, `runs/`, dan `data/` (berisi password lokal):

```bash
# dijalankan di mesin lokal, dari folder project
rsync -av --delete \
  --exclude env/ --exclude runs/ --exclude data/ --exclude storage/ \
  --exclude __pycache__/ --exclude .pytest_cache/ --exclude 'demo/*.db' \
  ./ user@VPS:/tmp/testforge-src/

# di VPS
sudo rsync -a --delete --exclude env/ --exclude runs/ --exclude data/ --exclude storage/ /tmp/testforge-src/ /opt/testforge/app/
sudo chown -R testforge:testforge /opt/testforge
```

Struktur di VPS:

```
/opt/testforge/
  app/        kode (stresstest/, static/, scenarios/, locustfiles/, requirements*.txt)
  app/runs/   hasil run (dibuat otomatis)
  data/       profil koneksi (STRESS_DATA_DIR)
```

## 5. Virtualenv dan dependensi

```bash
cd /opt/testforge/app
sudo -u testforge python3 -m venv env      # Ubuntu 22.04: python3.12 -m venv env
sudo -u testforge env/bin/pip install --upgrade pip
sudo -u testforge env/bin/pip install -r requirements.txt
# driver DB tambahan (MySQL via pymysql), bila target memakai MySQL:
sudo -u testforge env/bin/pip install -r requirements-db.txt
sudo -u testforge mkdir -p /opt/testforge/data
sudo chmod 700 /opt/testforge/data
```

Cek cepat:

```bash
sudo -u testforge env/bin/python -m stresstest --help
```

## 6. File environment

Simpan semua rahasia di satu file yang hanya bisa dibaca root, lalu dimuat systemd:

```bash
sudo mkdir -p /etc/testforge
sudo install -m 600 -o root -g root /dev/null /etc/testforge/testforge.env
sudo nano /etc/testforge/testforge.env
```

Isi (contoh, ganti nilainya):

```ini
# wajib: token API untuk UI dan API (buat acak, mis. `openssl rand -hex 32`)
STRESS_API_TOKEN=ganti-dengan-token-acak-panjang

# lokasi profil koneksi DB/Redis
STRESS_DATA_DIR=/opt/testforge/data

# env yang dirujuk scenario lewat ${NAMA}, contoh untuk scenario overquota:
# QUOTA_KEY=prefix_product_quota_20261208_1001_pwa
# NIK_PREFIX_VALID=3275
# password DB bila profil koneksi memakai "Env password":
# DB_TICKET_PASSWORD=...
```

Catatan:
- Run ditolak sebelum mulai bila scenario memakai `${NAMA}` yang belum di-set, dengan pesan nama env-nya.
- Setiap mengubah file ini, **restart service** (langkah 7) karena env dibaca saat proses mulai.
- Untuk profil koneksi, lebih aman mengisi **Env password** (nama env) daripada menyimpan password di `connections.json`.

## 7. Service systemd

`/etc/systemd/system/testforge.service`:

```ini
[Unit]
Description=TestForge (uji beban & verifikasi internal)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=testforge
Group=testforge
WorkingDirectory=/opt/testforge/app
EnvironmentFile=/etc/testforge/testforge.env
# 1 proses saja: status run disimpan di memori
ExecStart=/opt/testforge/app/env/bin/python -m stresstest serve --host 127.0.0.1 --port 8000
Restart=on-failure
RestartSec=5
# Locust butuh banyak file descriptor untuk ribuan koneksi
LimitNOFILE=65535
# subproses Locust ikut dihentikan saat service stop/restart
KillMode=control-group
TimeoutStopSec=30

# batas resource (lihat bagian 13): service lepas kendali tidak boleh mematikan SSH/Nginx
MemoryHigh=3G
MemoryMax=3500M
TasksMax=2048

# pengerasan dasar
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=full
ProtectHome=true
ReadWritePaths=/opt/testforge

[Install]
WantedBy=multi-user.target
```

Salinan siap pakai ada di `deploy/testforge.service`; sesuaikan `MemoryHigh`/`MemoryMax` dengan RAM VPS (patokan ~70% dan ~85%).

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now testforge
sudo systemctl status testforge
journalctl -u testforge -f          # log server
```

> Restart service saat ada run berjalan akan menghentikan run itu. Cek dulu di UI (badge status di navbar) sebelum restart.

## 8. Nginx + HTTPS

`/etc/nginx/sites-available/testforge`:

```nginx
server {
    listen 80;
    server_name testforge.internal.example.com;
    return 301 https://$host$request_uri;
}

server {
    listen 443 ssl http2;
    server_name testforge.internal.example.com;

    ssl_certificate     /etc/letsencrypt/live/testforge.internal.example.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/testforge.internal.example.com/privkey.pem;

    # hanya jaringan kantor / VPN (sesuaikan)
    allow 10.0.0.0/8;
    allow 203.0.113.10;      # contoh IP kantor
    deny all;

    # opsional: lapisan login kedua di depan token API
    # auth_basic "TestForge";
    # auth_basic_user_file /etc/nginx/testforge.htpasswd;

    client_max_body_size 5m;          # scenario YAML/JSON dikirim sebagai body
    add_header X-Frame-Options DENY always;
    add_header X-Content-Type-Options nosniff always;
    add_header Referrer-Policy no-referrer always;

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_http_version 1.1;
        proxy_set_header Connection "";      # pakai ulang koneksi ke upstream; UI polling tiap 1,5 dtk
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        # unduhan CSV/laporan run besar dan cek DB bisa beberapa detik
        proxy_read_timeout 120s;
    }

    # aset UI bervers (?v=): aman di-cache lama di browser
    location /static/ {
        proxy_pass http://127.0.0.1:8000;
        proxy_http_version 1.1;
        proxy_set_header Connection "";
        proxy_set_header Host $host;
        expires 7d;
        add_header Cache-Control "public" always;
        add_header X-Content-Type-Options nosniff always;
    }
}
```

Konfigurasi lengkap ada di `deploy/nginx-testforge.conf`. **Jangan** menambahkan `gzip on` untuk `/api`: aplikasi sudah meng-gzip JSON/CSV sendiri (`GZipMiddleware`, level 5, melewati gambar bukti UAT), jadi kompresi ganda hanya memakan CPU.

```bash
sudo ln -s /etc/nginx/sites-available/testforge /etc/nginx/sites-enabled/
sudo nginx -t && sudo systemctl reload nginx
```

Sertifikat:
- Domain publik: `sudo apt install certbot python3-certbot-nginx && sudo certbot --nginx -d testforge.internal.example.com`.
- Domain internal tanpa DNS publik: pakai sertifikat dari CA internal kantor, atau akses hanya lewat VPN dengan sertifikat self-signed yang dipercaya perangkat tim.

Untuk basic auth opsional: `sudo apt install apache2-utils && sudo htpasswd -c /etc/nginx/testforge.htpasswd namauser`.

## 9. Firewall

```bash
sudo ufw allow OpenSSH
sudo ufw allow 443/tcp
sudo ufw allow 80/tcp        # hanya untuk redirect/certbot; boleh ditutup bila tidak perlu
sudo ufw enable
sudo ufw status
```

Port 8000 **tidak** dibuka; uvicorn hanya listen di `127.0.0.1`.

## 10. Verifikasi setelah deploy

```bash
# server hidup dan token bekerja (dari VPS)
curl -s -H "X-Api-Token: $TOKEN" http://127.0.0.1:8000/api/system
# tanpa token harus 401
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8000/api/system
```

Lalu dari browser:
1. Buka `https://testforge.internal.example.com`, isi token API saat diminta.
2. Menu **Koneksi DB & Redis**: buat profil yang dirujuk scenario (mis. `redis_ticket`, `db_ticket`), klik **Tes**.
3. Halaman **Uji Beban**: pastikan tidak ada peringatan "Profil koneksi belum siap".
4. Jalankan preset **Smoke** ke target staging, cek tab Statistik, Verifikasi, Query DB, dan **Mesin Penguji** (CPU VPS).

## 11. Update versi

```bash
# lokal -> VPS, sama seperti langkah 4 (runs/ dan data/ tidak disentuh)
rsync -av --delete --exclude env/ --exclude runs/ --exclude data/ --exclude storage/ \
  --exclude __pycache__/ --exclude .pytest_cache/ --exclude 'demo/*.db' ./ user@VPS:/tmp/testforge-src/
# di VPS
sudo rsync -a --delete --exclude env/ --exclude runs/ --exclude data/ --exclude storage/ /tmp/testforge-src/ /opt/testforge/app/
sudo chown -R testforge:testforge /opt/testforge
sudo -u testforge /opt/testforge/app/env/bin/pip install -r /opt/testforge/app/requirements.txt
sudo systemctl restart testforge     # pastikan tidak ada run berjalan
# bila deploy/*.service atau deploy/*.timer berubah: salin ulang ke /etc/systemd/system/ lalu sudo systemctl daemon-reload
```

Pengguna cukup memuat ulang halaman; `index.html` dikirim dengan `Cache-Control: no-cache` dan aset CSS/JS diberi versi, jadi tampilan baru langsung terpakai.

Rollback: simpan salinan `app/` sebelum update (mis. `sudo cp -a /opt/testforge/app /opt/testforge/app.prev`), lalu kembalikan dan restart bila versi baru bermasalah.

## 12. Backup

| Path | Isi | Catatan |
|---|---|---|
| `/opt/testforge/data/connections.json` | Profil koneksi (bisa berisi password) | Enkripsi backup-nya; atau pakai Env password agar file ini tanpa rahasia. |
| `/etc/testforge/testforge.env` | Token API dan env scenario | Rahasia. |
| `/opt/testforge/app/scenarios/`, `locustfiles/` | Scenario dan locustfile | Lebih baik disimpan juga di repository. |
| `/opt/testforge/app/runs/` | Hasil run (CSV, log, laporan) | Bisa besar; hapus run lama dari menu **Riwayat** atau otomatis lewat bagian 13. |
| `/opt/testforge/app/data/uat.db` | Database UAT (SQLite mode WAL) | **Jangan `cp` saat server jalan** (data terbaru ada di `uat.db-wal`). Pakai `deploy/backup-db.sh` (`sqlite3 .backup`). |

## 13. Kapasitas, tuning, dan pemeliharaan

### 13.1 Kapasitas generator beban

- Mode **Otomatis** di langkah 2 memakai 1 proses Locust per 100 user, maksimal jumlah core VPS. Bila tab **Mesin Penguji** menunjukkan CPU > 85%, angka latensi mencerminkan VPS yang kewalahan, bukan target: naikkan core VPS atau kurangi user.
- Locustfile kustom default 1 proses (hitungan di variabel modul tidak terbagi antar proses).
- `LimitNOFILE=65535` di service sudah cukup untuk ribuan koneksi; tanpa ini Locust memperingatkan batas file descriptor.
- Bandwidth VPS ikut membatasi throughput; pantau kolom jaringan di tab Mesin Penguji.

### 13.2 Hemat resource server (sudah bawaan aplikasi)

| Area | Perilaku |
|---|---|
| Respons API | Di-gzip (JSON/CSV/JS/CSS ≥ 1 KB, level 5). Gambar bukti UAT tidak dikompres ulang. |
| Polling UI | Berhenti saat tab browser tersembunyi (Uji Beban, Live Execution, Recorder) dan langsung menyegarkan saat tab dibuka lagi. |
| Deret waktu run | UI meminta hanya titik baru (`GET /api/runs/{id}?series_since=<t>`), payload tidak membesar seiring durasi run. |
| `live.json` | Tiap titik deret waktu di-encode sekali; snapshot per detik tidak meng-encode ulang seluruh riwayat (penting di run panjang, karena berjalan di proses Locust yang sama dengan generator beban). |
| `resources.json` | Ditulis tiap 5 detik (sampling tetap tiap 1 detik). |
| Database UAT | SQLite memakai `journal_mode=WAL` + `synchronous=NORMAL`; query jumlah case/riwayat execution dihitung di database tanpa N+1. Matikan WAL dengan `UAT_SQLITE_WAL=0` bila `data/` berada di NFS/SMB. Postgres/MySQL (`UAT_DB_URL`) tidak terpengaruh. |

### 13.3 Batas resource service

`deploy/testforge.service` menyetel `MemoryHigh`/`MemoryMax`/`TasksMax`. CPU **sengaja tidak dibatasi** (`CPUQuota`): generator yang di-throttle membuat latensi hasil uji tidak valid. Bila VPS dibagi dengan layanan lain, turunkan prioritas dengan `CPUWeight=50` saja. Cek pemakaian: `systemctl status testforge` (baris Memory/Tasks) atau `systemd-cgtop`.

Batasi juga log service agar journal tidak memenuhi disk: di `/etc/systemd/journald.conf` isi `SystemMaxUse=500M`, lalu `sudo systemctl restart systemd-journald`.

### 13.4 Backup dan pembersihan terjadwal

`runs/` dan `storage/projects/` tumbuh terus tanpa batas. Tiga script di folder `deploy/`:

| Script | Fungsi |
|---|---|
| `backup-db.sh [folder]` | Backup konsisten `data/uat.db` (`sqlite3 .backup`, di-gzip, menyimpan `KEEP`=14 terakhir). Butuh `sudo apt install sqlite3`. |
| `prune-old-data.sh [--apply]` | Menghapus `runs/<id>` dan `storage/projects/*/executions/<id>` yang lebih tua dari `RETENTION_DAYS` (default 30). **Default dry-run.** Tidak menyentuh `data/` maupun `storage/baselines/`. |
| `testforge-maintenance.{service,timer}` | Menjalankan keduanya tiap hari 03:30. |

```bash
sudo apt install -y sqlite3
sudo install -m 755 -o testforge -g testforge -d /opt/testforge/backup
sudo cp /opt/testforge/app/deploy/testforge-maintenance.{service,timer} /etc/systemd/system/
sudo systemctl daemon-reload
sudo -u testforge /opt/testforge/app/deploy/prune-old-data.sh        # cek dulu apa yang akan dihapus (dry-run)
sudo systemctl enable --now testforge-maintenance.timer
systemctl list-timers testforge-maintenance.timer
```

> Menghapus folder bukti UAT membuat screenshot/laporan execution itu tidak bisa dibuka dari UI, sementara barisnya di database tetap ada. Pilih `RETENTION_DAYS` (ubah di `Environment=` pada `testforge-maintenance.service`) sesuai kebutuhan audit. Folder yang dihapus memakai waktu modifikasi, jadi run yang sedang berjalan tidak ikut terhapus.

### 13.5 Memantau

```bash
curl -s -H "X-Api-Token: $TOKEN" -H "Accept-Encoding: gzip" -o /dev/null -w "%{size_download} byte, %{time_total}s\n" --compressed \
  "http://127.0.0.1:8000/api/runs/<id>"     # ukuran respons polling; harus kecil dan stabil
du -sh /opt/testforge/app/{runs,storage} /opt/testforge/app/data
```

## 14. Keamanan (wajib dibaca sebelum dipakai untuk pentest internal)

- Jangan pernah membuka TestForge ke internet tanpa batas IP/VPN. Token API adalah satu rahasia bersama, bukan akun per orang.
- Pakai **user DB read-only** dan Redis user dengan ACL baca saja untuk profil koneksi; pembatasan query di aplikasi hanya lapisan tambahan.
- Simpan bukti izin pengujian (scope, waktu, PIC) untuk setiap target. Uji beban dan pentest hanya ke sistem yang disetujui.
- Belum ada daftar host target yang diizinkan (allowlist) maupun audit log per pengguna. Sebelum dipakai untuk pentest internal, tambahkan keduanya dan login per pengguna (mis. lewat SSO di Nginx/oauth2-proxy).
- Rotasi `STRESS_API_TOKEN` bila ada anggota tim yang keluar: ubah di `/etc/testforge/testforge.env`, restart service, bagikan token baru.

## 15. Masalah umum

| Gejala | Penyebab / solusi |
|---|---|
| UI tampil tanpa gaya / ikon | Browser tidak bisa mengakses CDN (`cdn.jsdelivr.net`, `fonts.googleapis.com`); izinkan di proxy kantor. |
| Semua request API 401 | Token belum diisi/salah di UI, atau `STRESS_API_TOKEN` berubah tanpa memperbarui token di browser. |
| `502 Bad Gateway` dari Nginx | Service mati: `systemctl status testforge`, `journalctl -u testforge -n 100`. |
| Run ditolak: env belum di-set | Tambahkan env di `/etc/testforge/testforge.env`, lalu `systemctl restart testforge`. |
| Cek error `koneksi '...' tidak ditemukan` | Profil dengan nama persis itu belum dibuat di menu Koneksi DB & Redis (halaman Uji Beban menampilkan peringatan + tombol **Buat sekarang**). |
| `NameResolutionError` / timeout ke target | VPS tidak bisa menjangkau host target: cek DNS, VPN, atau pakai rute proxy di scenario. |
| Service di-kill dengan `oom-kill` / `MemoryMax` | Naikkan `MemoryMax` atau kurangi user/proses; periksa `journalctl -u testforge -n 50`. Chromium UAT ikut dihitung dalam batas ini. |
| Locust memperingatkan "open files limit" | Pastikan `LimitNOFILE` di service, lalu `daemon-reload` dan restart. |
