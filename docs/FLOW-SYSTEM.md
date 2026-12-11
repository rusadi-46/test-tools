# Flow sistem TestForge

Dokumen ini menjelaskan bagaimana TestForge bekerja: komponen, alur data, dan siklus hidup setiap fitur. Untuk cara memasang dan menjalankan, lihat [SETUP.md](SETUP.md).

TestForge punya dua fitur besar yang berbagi satu server web:

| Fitur | Tujuan | Kode |
|---|---|---|
| **Uji beban** | Menembak endpoint dengan banyak user virtual (Locust), lalu memverifikasi DB/Redis | `stresstest/` |
| **UAT otomasi** | Mengubah Excel UAT Script atau rekaman browser menjadi test otomatis Playwright dengan bukti dan laporan | `uat/` |

## 1. Arsitektur

```
Browser pengguna
   │  HTTP (polling, tanpa WebSocket)      header X-API-Token
   ▼
FastAPI  stresstest/app.py            ── satu proses uvicorn (status run ada di memori)
   │  ├─ /api/...      uji beban  ──► RunManager ──► subproses Locust (1..N proses) ──► target API
   │  │                                      └──────► cek DB / Redis (read-only)
   │  ├─ /api/uat/...  UAT        ──► LiveManager ──► thread worker ──► Playwright ──► Chrome/Chromium ──► aplikasi yang diuji
   │  └─ /static/...   UI (HTML + JS statis, desain Vuexy, tanpa build step)
   ▼
Penyimpanan lokal
   runs/<run_id>/                          hasil uji beban (CSV, log, laporan, scenario.json)
   data/connections.json                   profil koneksi DB/Redis
   data/uat.db  (SQLite, UAT_DB_URL)       project, suite, case, step, execution, hasil
   data/uat_files/                         file yang boleh di-upload oleh aksi upload_file
   storage/projects/<p>/executions/<e>/    bukti UAT: screenshots, logs, reports
   storage/baselines/<project>/<nama>.png  baseline visual regression
```

Keputusan desain yang memengaruhi operasi:

- **Satu proses server.** Run aktif disimpan di memori, jadi jangan memakai `--workers` atau beberapa replika.
- **Polling HTTP.** UI menanyakan status tiap ±1 detik; tidak ada WebSocket sehingga Nginx cukup reverse proxy biasa.
- **Satu eksekusi aktif per fitur.** Memulai lagi saat sibuk dijawab `409`.
- **Semua endpoint `/api` dilindungi token** bila `STRESS_API_TOKEN` diisi.

## 2. Alur uji beban

```mermaid
flowchart LR
  A[Scenario YAML/JSON<br/>atau 1 endpoint / locustfile] --> B[Validasi + ganti ${ENV}]
  B --> C[Cek DB/Redis AWAL]
  C --> D[Locust: users, spawn rate, durasi]
  D --> E[Statistik live<br/>polling UI]
  D --> F[Cek DB/Redis AKHIR + Watch Redis]
  F --> G[Evaluasi SLO + kesimpulan]
  G --> H[runs/&lt;id&gt;: CSV, laporan, meta]
```

1. Pengguna memilih sumber uji di **Uji Beban** (1 endpoint, scenario, atau locustfile) dan menekan **Mulai**.
2. Server memvalidasi scenario dan menolak run bila ada `${NAMA}` yang belum di-set di environment proses.
3. `RunManager` menyiapkan folder `runs/<id>/`, menjalankan cek DB/Redis awal, lalu memulai Locust sebagai subproses (otomatis 1 proses per 100 user, maksimal jumlah core).
4. Locust menulis statistik ke file live; UI membacanya lewat polling dan menggambar tabel serta grafik. Polling berhenti saat tab tersembunyi dan hanya meminta titik deret waktu baru (`series_since`); respons API di-gzip.
5. Setelah selesai: cek akhir, evaluasi ambang SLO (p95, persentase gagal, hasil cek DB/Redis), lalu kesimpulan lolos / perlu ditinjau / tidak lolos. Hasil tersimpan di **Riwayat**.

## 3. Alur UAT otomasi

Siklus kerja pengguna (sama dengan halaman **Ringkasan UAT**):

```mermaid
flowchart LR
  I[1. Impor Excel<br/>atau rekam Recorder] --> S[2. Lengkapi step<br/>di Test Suites]
  S --> R[3. Jalankan<br/>Live Execution]
  R --> L[4. Laporan<br/>+ evidence]
  L -->|gagal| S
```

### 3.1 Impor Excel

`uat/importer.py` membaca workbook per sheet:

1. Mendeteksi baris header lewat alias kolom (ID, Nama, Aksi, Target, Nilai, Deskripsi, Hasil diharapkan, dst.). Sel merge diisi turun; baris banner merge dilewati.
2. Menentukan jenis sheet: **terstruktur** (ada kolom Aksi/Target/Nilai), **manual** (Deskripsi + Hasil diharapkan, tanpa aksi), atau **tidak dikenali** (dilaporkan, tidak dibuang).
3. Pratinjau menampilkan hasil dan memungkinkan koreksi mapping kolom. Komit menyimpan ke SQLite sebagai project → suite → case → step.

Sel dibaca sebagai teks (anti formula injection). Upload dibatasi ke `UAT_UPLOAD_DIR`.

### 3.2 Lengkapi step dan Recorder

- **Editor step** (Test Suites): pilih aksi, isi target dan nilai, urutkan, duplikat, simpan. Validasi memeriksa field wajib tiap aksi sebelum simpan. Case manual tanpa aksi berstatus SKIPPED saat dijalankan.
- **Recorder**: membuka Chrome (headed) di komputer server, merekam klik, isian, pilihan, centang, Enter, dan navigasi menjadi step dengan locator accessible lebih dulu (`testid` > `role` > `label` > `placeholder` > `teks` > CSS > XPath). Field password tidak direkam; diganti `${env:UAT_PASSWORD}`.
- **Flow**: urutan step (mis. Login) bisa disimpan lalu disisipkan ke case lain (disalin, bukan referensi).

### 3.3 Eksekusi

```mermaid
sequenceDiagram
  participant UI as Browser (UI)
  participant API as FastAPI /api/uat
  participant LM as LiveManager
  participant W as Thread worker
  participant PW as Playwright + Chrome
  participant DB as SQLite + storage/
  UI->>API: POST /executions {suite, case_ids}
  API->>LM: start() (409 bila sudah ada yang aktif)
  LM->>W: thread baru
  W->>PW: launch browser, 1 context per case
  loop tiap step
    W->>W: Control: pause/stop dicek sebelum step
    W->>PW: jalankan aksi dari REGISTRY
    PW-->>W: lulus / error / catatan
    W->>LM: push event (step_end + screenshot)
    W->>DB: bukti ke storage/
  end
  W->>DB: hasil case + step (snapshot)
  UI->>API: GET /executions/{id}/live?since=seq (tiap ±1 dtk)
  API-->>UI: event baru sejak seq
```

Aturan perilaku:

- Event bernomor urut (`seq`); UI hanya meminta event setelah seq terakhir yang diterimanya.
- **Pause/Stop** berlaku sebelum step berikutnya; step yang sedang berjalan diselesaikan dulu.
- Step gagal → screenshot otomatis, sisa step case itu **SKIPPED**, lalu lanjut ke case berikutnya.
- Hasil menyimpan salinan kode, nama, target, dan nilai step, jadi laporan lama tidak berubah walau script diedit.
- **Pass rate** = Passed ÷ (Passed + Failed); Skipped dan Cancelled tidak dihitung.

### 3.4 Visual regression

Aksi `cek_screenshot` (nilai `nama[,toleransi%]`):

```
baseline ada? ── tidak ─► simpan baseline, step lulus (catatan: "baseline dibuat")
      │ ya
      ▼
bandingkan piksel (Pillow) ── selisih ≤ toleransi ─► lulus
      │ lebih besar / ukuran beda
      ▼
simpan actual + diff sebagai evidence ─► step gagal
      │
      └─ pengguna menilai: perubahan disengaja → approve-baseline (actual menggantikan baseline)
```

### 3.5 Laporan

`uat/report.py` menyusun laporan dari hasil tersimpan: HTML (self-contained), PDF (dicetak lewat Chrome dengan jaringan diblokir), Excel, dan JSON. Dua execution dapat dibandingkan. Akses file bukti dikunci terhadap path traversal.

## 4. Data dan lokasi file

| Data | Lokasi | Catatan |
|---|---|---|
| Hasil uji beban | `runs/<id>/` | Dihapus dari menu Riwayat |
| Profil koneksi DB/Redis | `$STRESS_DATA_DIR/connections.json` | Izin 600; lebih aman memakai Env password |
| Database UAT | `data/uat.db` (`UAT_DB_URL`) | SQLite; tabel `uat_*` |
| File upload UAT | `data/uat_files/` (`UAT_UPLOAD_DIR`) | Satu-satunya lokasi yang boleh dipakai `upload_file` |
| Bukti UAT | `storage/projects/<project>/executions/<exec>/` | `screenshots/`, `logs/`, `reports/` |
| Baseline visual | `storage/baselines/<project>/` | |

Backup yang penting: `data/`, `storage/baselines/`, dan `runs/` bila hasil lama perlu disimpan.

## 5. Konfigurasi (environment)

| Variabel | Fungsi | Default |
|---|---|---|
| `STRESS_API_TOKEN` | Token API; bila kosong API terbuka | kosong |
| `STRESS_DATA_DIR` | Lokasi `connections.json` dan data watch | `<app>/data` |
| `UAT_DB_URL` | Database UAT (URL SQLAlchemy) | SQLite di `<app>/data/uat.db` |
| `UAT_UPLOAD_DIR` | Folder file untuk aksi `upload_file` | `<app>/data/uat_files` |
| `UAT_BROWSER_CHANNEL` | Channel Playwright (`chrome`); kosong = Chromium bawaan | `chrome` |
| `UAT_*` lain | Rahasia untuk step, dirujuk `${env:UAT_NAMA}` | — |
| `${NAMA}` | Env yang dirujuk scenario uji beban | — |

## 6. Batas dan asumsi

- Recorder membutuhkan layar (headed); tidak tersedia di server tanpa display atau di Docker bawaan.
- Satu eksekusi UAT dan satu run uji beban aktif pada satu waktu.
- Belum ada login per pengguna atau audit log; token API adalah rahasia bersama.
- UI memuat Bootstrap, ikon, Chart.js, dan font dari CDN, jadi browser pengguna perlu akses internet.
