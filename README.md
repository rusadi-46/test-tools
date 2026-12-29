# TestForge

Konsol pengujian internal: uji beban dan verifikasi data (DB/Redis), disiapkan untuk kebutuhan pentest internal ke depan. Nama package dan perintah CLI tetap `stresstest` (`python -m stresstest ...`).

Dokumentasi: [docs/SETUP.md](docs/SETUP.md) (lokal, VPS, Docker), [docs/DEPLOY.md](docs/DEPLOY.md) (VPS: systemd + Nginx + HTTPS), [docs/FLOW-SYSTEM.md](docs/FLOW-SYSTEM.md) (cara kerja sistem). Docker: `cp .env.example .env && docker compose up -d --build`.

Aplikasi stress test berbasis [Locust](https://docs.locust.io) dengan UI web bergaya Vuexy. Seluruh perilaku test dibaca dari satu file scenario (YAML/JSON), jadi endpoint, payload, dan proxy bisa diubah tanpa menyentuh kode.

- **Endpoint dinamis**: tambah/ubah/nonaktifkan endpoint, bobot, header, query, body, dan validasi respons lewat scenario.
- **Proxy / tanpa proxy / campuran**: `none`, `proxy`, atau `mixed` (sebagian user lewat proxy). Hasil mixed dipisah per rute (`nama [direct]` vs `nama [proxy]`) dalam satu run, jadi perbandingannya adil.
- **Kombinasi payload**: `items` (daftar data), atau `combine` (semua kombinasi dari beberapa variabel), berurutan atau acak. Template `{{var}}`, plus `{{uuid}}`, `{{email}}`, `{{seq}}`, `{{now}}`, `{{now_ms}}`, `{{today}}`, `{{today_compact}}` (YYYYMMDD), `{{rand_int:1:100}}`, `{{rand_str:12}}`.
- **Cek langsung ke DB dan Redis** sebelum dan sesudah test, dengan evaluasi otomatis (mis. jumlah order baru di DB harus sama dengan jumlah respons 201).

## Menu UI

| Menu | Fungsi |
|---|---|
| Uji Beban | Sumber uji: **1 endpoint** (uji cepat, bisa tempel cURL), **Scenario**, atau **Locustfile**. Preset Smoke/Load/Stress/Soak atau atur users/spawn rate/durasi/rute proxy; progres run dan kesimpulan otomatis (lolos / perlu ditinjau / tidak lolos). Tab hasil mengikuti UI Locust: Statistik (per endpoint + total), Grafik (total, dan per endpoint: Req/s, p95, Gagal/s dalam satu grafik bergaris per endpoint atau satu endpoint saja), Kegagalan, Exceptions, Rasio, Log, Unduh (CSV + laporan), ditambah Tahap & Kuota, Verifikasi SLO/DB/Redis, dan Mesin Penguji |
| Scenario (Form / YAML) | Edit scenario lewat form (host, header, proxy + tes proxy, endpoint, payload, SLO, cek, Watch Redis, Query DB awal & akhir run) atau sebagai teks YAML; keduanya sinkron (lihat [Form dan YAML](#form-dan-yaml)). Ada baris "lompat ke bagian" |
| Koneksi DB & Redis | Profil koneksi bernama (host, port, user, password atau env), tombol tes koneksi |
| Watch Redis | Pantau key Redis tanpa uji beban (uji manual, callback). Satu pemantau aktif, berhenti otomatis 5 menit–8 jam |
| Panduan | Panduan penggunaan di dalam aplikasi: alur kerja, membaca hasil, masalah umum |
| Cek & Query | Jalankan cek scenario sekarang, atau query/perintah baca ad hoc lewat profil koneksi |
| Riwayat | Run sebelumnya + unduh CSV |

Setiap halaman punya URL sendiri (`#run`, `#scenario-form`, `#scenario-yaml`, `#history`, `#connections`, `#watch`, `#checks`, `#guide`).

## UAT Otomasi (Excel → Playwright)

Fitur terpisah dari uji beban, ada di package `uat/` dan menu **UAT Otomasi**. Memakai Playwright + Google Chrome (`UAT_BROWSER_CHANNEL`, default `chrome`; jatuh ke Chromium bila tidak ada). Instal: `pip install -r requirements.txt` lalu `playwright install chromium` bila Chrome tidak terpasang.

| Menu | Fungsi |
|---|---|
| Ringkasan UAT | Alur kerja 4 langkah dengan langkah berikutnya disorot, statistik case siap vs belum, dan eksekusi terakhir |
| Impor UAT Script | Unggah `.xlsx`. Format dikenali per sheet: kolom **Aksi/Target/Nilai** dikelompokkan per ID UAT; tabel manual (Description + Expected) menjadi test case tanpa aksi. Mapping kolom/baris header bisa dikoreksi di pratinjau. Sheet tak dikenali dilaporkan, tidak dibuang |
| Test Suites | Daftar test case, editor step (aksi, target, nilai, urutan), tombol Jalankan semua / yang tampil / case ini. Tiap aksi menampilkan bantuan + contoh, validasi sebelum simpan, penanda ● belum disimpan, Ctrl+S, duplikat step |
| Recorder | Chrome (headed, di komputer server) terbuka, interaksi direkam jadi step: klik, isian, pilihan, centang, Enter, navigasi (+ `cek_url` otomatis). Locator accessible didahulukan (`testid` > `role` > `label` > `placeholder` > `teks` > CSS > XPath); yang tidak unik ditandai dan alternatifnya bisa dipilih. Setelah berhenti: edit, urutkan, hapus, simpan sebagai test case, atau **Simpan & replay** |
| Flow Builder | Di editor step (Test Suites dan Recorder): simpan urutan step sebagai **flow** bernama (mis. Login), lalu sisipkan ke case lain. Flow disalin ke case (bukan referensi) |
| Live Execution | Status realtime (polling 1 dtk, tanpa WebSocket), daftar case, preview screenshot terakhir, timeline step, log/console/network; Pause, Resume, Stop, Ulangi yang gagal |
| Baseline Visual | Daftar gambar acuan `cek_screenshot` (thumbnail, hapus). Di detail execution, **Bandingkan visual** menampilkan baseline / actual / selisih dan tombol **Jadikan baseline baru** |
| Execution & Laporan | Riwayat, detail per case/step, perbandingan dua execution, ekspor HTML / PDF / Excel / JSON |

Target step: `teks=…`, `role=button[name=…]`, `label=`, `placeholder=`, `testid=`, `alt=`, `css=`, `xpath=` (tanpa prefix = CSS). Nilai khusus: `isi_form` berupa JSON `{"label=Nama": "Budi"}`; `cek_responsive` berupa `375x800,1024x768`; `wait` berupa milidetik atau `networkidle`. Daftar aksi lengkap: `GET /api/uat/actions`.

**Visual regression:** aksi `cek_screenshot` dengan nilai `nama[,toleransi%]` (default 0,1%). Run pertama membuat baseline di `storage/baselines/<project>/`; run berikutnya membandingkan piksel dan, bila berbeda, menyimpan gambar actual + diff sebagai bukti. API: `GET /baselines`, `POST /executions/{id}/steps/{step}/approve-baseline`, `DELETE /baselines/{project}/{nama}`. `cek_responsive` menyimpan screenshot per viewport.

Tes: `pytest tests/test_uat_*.py` (tes aksi menjalankan Chrome sungguhan terhadap halaman lokal; setiap aksi katalog wajib punya skenario lulus dan gagal).

Rahasia: field password tidak pernah direkam. Recorder menulis `${env:UAT_PASSWORD}` (atau `${env:UAT_SECRET}`), dan runner membacanya dari environment saat eksekusi. Hanya variabel berawalan `UAT_` yang boleh dibaca. Recorder hanya merekam frame utama dan satu tab; hover dan drag-drop tidak direkam.

Catatan perilaku: hanya satu execution aktif sekaligus; Pause/Stop berlaku sebelum step berikutnya (step yang sedang jalan diselesaikan dulu); case tanpa aksi berstatus SKIPPED; pass rate = Passed ÷ (Passed + Failed). Bukti disimpan di `storage/projects/<project>/executions/<execution>/{screenshots,videos,traces,logs,reports}` (diabaikan git). Data di `data/uat.db` (ganti dengan `UAT_DB_URL`); file upload aksi `upload_file` dibatasi ke `UAT_UPLOAD_DIR` (default `data/uat_files`).

CLI: `python -m uat import FILE.xlsx [--commit --project NAMA]`, `python -m uat run <suite_id> [--headed]`.

## Uji cepat 1 endpoint

Di Uji Beban pilih **1 endpoint**: isi method, URL lengkap, header, body, status sukses, proxy, dan SLO p95/gagal, atau tempel perintah cURL (DevTools → Copy as cURL) lalu klik **Isi form dari cURL**. Perintah cURL hanya dibaca sebagai teks, tidak dijalankan. Header `Cookie` dipindah ke cookies, `Content-Length`/`Host` dibuang, `-u` jadi Basic auth, `-k` mematikan verifikasi TLS.

Tombol **Jadikan scenario** mengubah isian menjadi YAML scenario untuk ditambah endpoint lain. Isi form (termasuk token) ikut tersimpan di `runs/<id>/scenario.json`; pakai `${ENV}` untuk nilai rahasia. API: `POST /quick/curl`, `POST /quick/yaml`, `POST /runs/quick`.

## Alur multi-endpoint: extract dan SLO per endpoint

Nilai dari respons sukses bisa diambil lalu dipakai endpoint berikutnya oleh user virtual yang sama:

```yaml
flow: sequence            # create -> detail berurutan per user
endpoints:
  - name: create_order
    method: POST
    path: /orders
    payload: {body: {sku: "S-{{seq}}", qty: 1}}
    extract: {order_id: data.id}       # json path (default), atau header:X-Id, cookie:sid
    slo: {max_fail_pct: 1, max_p95_ms: 800}
  - name: detail
    path: /orders/{{order_id}}
    slo: {max_p95_ms: 300}
```

- Nilai yang tidak ada di respons membuat request itu dihitung gagal (`extract order_id: 'data.id' tidak ada di respons`).
- Endpoint yang butuh variabel yang belum terisi tidak dikirim, tetapi dicatat gagal (`variabel ['order_id'] belum ada`) agar terlihat di laporan.
- Dengan `flow: random`, endpoint pemakai bisa terpilih sebelum pembuatnya; form Scenario memberi peringatan.
- `slo` per endpoint dievaluasi di samping SLO global (tab Verifikasi). Rute `[direct]`/`[proxy]` digabung: p95 terburuk, gagal% dari total. Endpoint ber-SLO tanpa request dianggap tidak lolos.

## Locustfile kustom

Locustfile yang sudah ada bisa dijalankan apa adanya: salin file `.py` ke folder `locustfiles/` (sengaja tidak ada upload lewat UI karena isinya kode yang dieksekusi), lalu di Uji Beban pilih **Locustfile**. Tag `@tag(...)` dan `os.getenv(...)` dibaca statis dari file untuk mengisi form. Statistik live tetap tampil lewat plugin. `environment.process_exit_code = 1` dari skrip dianggap **Tidak lolos**, dan output mulai baris `=== RINGKASAN` ditampilkan di kesimpulan. Contoh: `locustfiles/overquota_order.py`.

**Update file dari sumber.** Tombol **Update file** di samping pilihan locustfile (atau `python -m stresstest update-locustfile [nama.py]`) langsung menimpa file dengan versi terbaru dari sumber yang terdaftar di `locustfiles/sources.json`:

```json
{ "overquota_order.py": "../../../../laragon/www/locust/locustfile.py" }
```

Path relatif dihitung dari root project; path absolut juga bisa. Default host, proxy, Redis, dan `ticket_id` otomatis disamarkan. Update ditolak bila ada run berjalan, sumber bukan locustfile yang valid, atau masih memuat IP internal maupun default password/token/secret. Versi sebelumnya disimpan di `data/locustfile-backup/<nama>.bak` (satu versi).

## Watch Redis

Pantau key Redis selama run, misalnya sisa quota. Bagian `watch:` di scenario (atau form Locustfile kustom):

```yaml
watch:
  connection: redis_ticket                       # atau url: redis://...
  keys: ["${QUOTA_KEY}"]                         # key persis; boleh {{today}} / {{today_compact}} / ${ENV}
  pattern: "*_product_quota_{{today_compact}}_1001_*"   # opsional, SCAN berbatas
  interval: 1          # detik, minimal 1
  max_keys: 50         # maks 200
  rescan_seconds: 60   # 0 = pola di-scan sekali di awal
  alert_below: 0       # nilai di bawah ini ditandai (quota minus = oversell)
```

Beban ke Redis dijaga kecil: satu `MGET` per interval, pola lewat `SCAN` berbatas (maks 100 panggilan, tidak pernah `KEYS`), satu koneksi dipakai ulang, timeout 2 dtk, dan sampling diperlambat otomatis bila Redis error. Pemantau berjalan di server console, bukan di proses Locust. Pemantauan tanpa run tersedia di menu **Watch Redis** (API `POST /api/watch/live/start`, `POST /api/watch/live/stop`, `GET /api/watch/live`). Hasilnya muncul di tab **Watch Redis**, kesimpulan run, dan laporan.

## Query DB awal & akhir run (watch_db)

Jalankan query SELECT dua kali saja: sesaat sebelum beban dimulai dan setelah run selesai (setelah jeda `settle` agar order terakhir tercatat). Tidak ada polling selama run. Berlaku di mode Scenario (blok `watch_db`) dan mode Locustfile (langkah 3, field `watch_db` di `POST /api/runs/custom`). Hasilnya muncul di tab **Query DB** (nilai awal, akhir, selisih, baris hasil keduanya), kesimpulan run, laporan HTML/Markdown, dan output CLI.

```yaml
watch_db:
  connection: db_ticket            # profil DB di menu Koneksi DB & Redis (atau url: mysql+pymysql://...)
  max_rows: 10                     # baris hasil yang disimpan per query, maks 50
  alert_below: null                # opsional: tandai bila nilai awal/akhir di bawah angka ini
  queries:                         # maks 10
    - name: order_tercatat_hari_ini
      query: SELECT COUNT(*) AS jumlah_order, COALESCE(SUM(qty), 0) AS total_qty FROM order_ticket WHERE ticket_id = :ticket_id AND created_at >= CURRENT_DATE
      params: {ticket_id: 1001}
```

Angka di kolom pertama baris pertama dipakai untuk selisih. Aturan read-only sama dengan cek DB (satu statement SELECT/WITH/SHOW/EXPLAIN, transaksi read-only, rollback); koneksi ditutup setelah dipakai. Query yang error tidak menghentikan run. Untuk lulus/gagal otomatis (mis. selisih harus sama dengan order sukses) pakai `checks` tipe `db` dengan `expect`. Semua `scenarios/overquota_*.yaml` sudah berisi blok ini dengan nama tabel/kolom contoh: sesuaikan dengan skema DB tiket.

## Tes overquota / rate limit

Set `throttle_status: [429]` pada endpoint. Respons 429 tidak dihitung error, tetapi dicatat: jumlah throttle, **perkiraan jumlah request sukses sebelum throttle pertama** (≈ ambang kuota), dan header `Retry-After`. Gabungkan dengan `thresholds` (maks gagal %, p95, rata-rata) agar run otomatis lulus/gagal. Contoh ada di `quota_probe` pada `scenarios/demo.yaml`.

Angka ambang bersifat perkiraan, karena dengan banyak user paralel beberapa respons terhitung setelah throttle pertama muncul.

Scenario hasil konversi `locustfiles/overquota_order.py` (channel pwa, endpoint `/order/stresstest`):

| File | Tag asal | Yang dibuktikan | Env |
|---|---|---|---|
| `overquota_rebutan.yaml` | `quota_rebutan` (L-01) | qty 1 rebutan, tidak oversell | `QUOTA_KEY` |
| `overquota_qty_acak.yaml` | `quota_qty_acak` (L-04) | qty acak, tidak oversell | `QUOTA_KEY` |
| `overquota_over_request.yaml` | `quota_over_request` (L-05) | qty > sisa selalu ditolak | `QUOTA_KEY` |
| `overquota_ktp_valid.yaml` | `promo_ktp_valid` (L-11) | NIK sesuai regional lolos sampai quota habis; `invalid_nik` = gagal | `NIK_PREFIX_VALID`, `QUOTA_KEY` |
| `overquota_ktp_invalid.yaml` | `promo_ktp_invalid` (L-12) | NIK di luar regional selalu `invalid_nik`; order sukses = gagal, quota tidak berubah | `QUOTA_KEY` |

Ganti `ticket_id` di body dan pola Watch sesuai tiket uji (KTP: tiket `promo_ktp=true`). Skenario yang butuh akun/NIK tetap per user (`limit_user`, L-17), sinkronisasi serentak (`n03_bersamaan`), atau rekap per akun tetap dijalankan lewat Locustfile `overquota_order.py`.

Kelompok skenario di Locustfile `overquota_order.py` (daftar lengkap ada di petunjuk file, pilih **satu tag** per run):

| Tag | Users | Env tambahan |
|---|---|---|
| `quota_*`, `n02`, `n03`, `qty_include`, `multi_ticket*`, `tier_rebutan`, `flush_redis` | sampai 50 | `SISA_QUOTA_AWAL`; tiket paket: `QTY_INCLUDE`; akses Redis untuk `quota_penuh` dan `flush_redis` |
| `limit_*`, `order_limit*`, `additional_*`, `promo_ktp_*` | sampai 50 | `LIMIT_ORDER` / `LIMIT_PENDING`; tiket KTP: `SUBJEK=dc` |
| `n04` sampai `n14` (callback engine) | **1** | `NOTIF_SECRET_ID` |
| `semua_status`, `s01` sampai `s13` (EX/FL, reopen, bulk lewat API) | **1**, durasi `10m` | `INTERNAL_SECRET`, `REDIS_PREFIX`, `PRODUCT_ID`, `REDIS_HOST` |

`semua_status` menghapus key quota tiket uji agar dibangun ulang dari DB: pakai produk dan tanggal khusus uji. File ini salinan dari `laragon/www/locust/locustfile.py`; perbarui lewat tombol **Update file**, jangan diedit langsung karena akan tertimpa.

`${ENV}` diganti di header, path, query, body, cookie, kredensial login, proxy, cek, dan Watch. Run ditolak sebelum mulai bila env yang dipakai belum di-set (env di bagian `checks` hanya diwajibkan bila cek DB/Redis aktif).

## Koneksi database dan Redis

Buat profil di menu Koneksi, lalu di scenario cukup tulis `connection: nama` (tanpa URL/password):

```yaml
checks:
  - {type: db, name: orders_db, connection: prod_ro, query: SELECT COUNT(*) FROM orders}
  - {type: redis, name: queue, connection: cache, command: LLEN jobs}
```

Password disimpan di `data/connections.json` (izin 600) dan tidak pernah dikirim balik ke browser; atau isi **Env password** agar tidak ditulis ke disk. Form mendukung PostgreSQL, MySQL/MariaDB, SQLite, dan Redis (TLS untuk Postgres dan Redis). Untuk opsi lain, pakai `url:` manual.

## Mulai cepat

```bash
pip install -r requirements.txt            # + requirements-db.txt untuk driver Postgres/MySQL
env/bin/python -m stresstest serve                 # UI di http://127.0.0.1:8000
```

Demo lokal (butuh `redis-server`):

```bash
redis-server --port 6379 &
python -m demo.mini_proxy 8888 &                         # proxy contoh
uvicorn demo.mock_api:app --port 9000 &                  # API contoh (SQLite + Redis)
python -m stresstest run scenarios/demo.yaml -u 20 -r 5 -t 20s --proxy-mode mixed
```

Tanpa UI, `run` mengembalikan exit code 1 bila run gagal, ada cek DB/Redis yang gagal, atau Watch Redis menandai key, jadi cocok dipakai di CI. Opsi: `-u` users, `-r` spawn rate, `-t` durasi, `-p` proses, `--proxy-mode none|proxy|mixed`, `--no-checks`, `--report file.html|.md`.

## Scenario

Lihat `scenarios/demo.yaml` (berkomentar lengkap). Ringkasnya:

| Bagian | Isi |
|---|---|
| `name`, `host`, `headers`, `cookies`, `wait_min/max`, `verify_tls` | Target dan pengaturan global |
| `flow`, `http_client` | `random`/`sequence`; `fast` (default)/`standard` |
| `proxy` | `mode: none/proxy/mixed`, `ratio`, `urls` (boleh `${PROXY_URL}`) |
| `endpoints[]` | `name`, `method`, `path`, `weight`, `enabled`, `auth`, `headers`, `cookies`, `query`, `payload`, `timeout`, `expect_status`, `expect_json`, `expect_text`, `throttle_status`, `throttle_json`, `extract`, `slo` |
| `payload` | `mode: none/items/combine`, `order: sequential/random`, `items`, `variables`, `max_combinations`, `body`, `body_type: json/form/raw` |
| `thresholds` | `max_fail_pct`, `max_p95_ms`, `max_avg_ms` (SLO, dievaluasi di akhir run) |
| `shape` | Pola beban, lihat [Pola beban](#pola-beban-login-dan-laporan-tahap) |
| `auth` | Login sekali per user: `type: login`, `login: {method, path, headers, body, body_type, credentials, token_path, expect_status, expect_cookie, timeout}`, `header`, `prefix`, `refresh_on_status`, `refresh_every_seconds` |
| `checks[]` | `type: db` (query `SELECT` + `params`) atau `type: redis` (perintah baca + `field`); target lewat `connection:` atau `url:`; `expect` opsional |
| `watch`, `watch_db` | Lihat [Watch Redis](#watch-redis) dan [Query DB](#query-db-awal--akhir-run-watch_db) |

### Form dan YAML

Semua field di atas bisa diisi lewat Form Scenario. Form membaca ulang isi editor YAML setiap kali halaman Form dibuka, dan menulis kembali ke YAML (dengan validasi server) setiap kali ada isian yang diubah. Yang perlu diketahui saat dipakai bersama tim:

- **Komentar YAML hilang** begitu ada perubahan lewat Form, karena YAML ditulis ulang dari data. Simpan versi berkomentar di `scenarios/` dan edit lewat tab YAML bila komentarnya ingin dipertahankan.
- Nilai default tidak ditulis (mis. `weight: 1`, `enabled: true`, `flow: random`), dan field yang tidak berlaku untuk pilihan saat ini dibuang (mis. `items` saat `payload.mode: none`, `ratio` saat `proxy.mode` bukan `mixed`, field `shape` milik tipe lain).
- `params` pada Query DB awal & akhir (`watch_db`) hanya ditampilkan di Form dan diubah lewat YAML.
- Field JSON yang tidak valid di Form tidak disinkronkan; pesan errornya muncul di atas form dan YAML tetap versi terakhir yang valid.
- Bila YAML tidak bisa dibaca (salah sintaks, atau tipe salah seperti `headers: abc`), Form tidak dibuka agar tidak menimpa YAML yang sedang diperbaiki; perbaiki dulu di tab YAML. YAML yang terbaca tetapi belum valid tetap dibuka di Form dengan peringatan.

Validasi scenario (Form, tab YAML, Simpan, dan sebelum run) juga menangkap kesalahan umum saat YAML diedit tangan:

- Key yang ditulis dua kali (mis. dua `host:`) ditolak dengan nomor barisnya, bukan diam-diam memakai yang terakhir. Merge key YAML (`<<: *anchor`) tetap boleh ditimpa.
- Tanggal/waktu tanpa kutip (`booking_date: 2026-12-10`) disimpan sebagai teks, jadi tetap bisa dikirim di body JSON.
- `.inf`/`.nan` ditolak.
- Query `checks` tipe `db` yang bukan SELECT dan perintah Redis di luar whitelist baca ditolak saat validasi, bukan baru saat run.
- `tests/test_scenario_robust.py` memvalidasi semua `scenarios/*.yaml`, jadi file scenario yang rusak di repo ikut tertangkap `pytest`.

`expect: {mode: delta, op: "==", value: "@success:create_order"}` membandingkan selisih nilai sesudah-sebelum dengan jumlah request sukses endpoint `create_order`. Referensi lain: `@requests:<endpoint>`, `@failures:<endpoint>`, `@throttled:<endpoint>`; awali `-` (mis. `-@success:order`) untuk counter yang turun seperti sisa quota. Key/baris yang belum ada dihitung 0.

## Keamanan

- Server default hanya listen di `127.0.0.1`. Bila dibuka ke jaringan, set `STRESS_API_TOKEN` (UI akan menampilkan kolom token saat menerima 401).
- Cek DB read-only berlapis: hanya `SELECT/WITH/SHOW/EXPLAIN`, satu statement, kata kunci tulis ditolak, dan transaksi dibuka read-only (Postgres, MySQL, SQLite). Heuristik ini bisa menolak query sah yang memuat kata seperti `set` di dalam string. Untuk produksi, tetap gunakan **user database read-only**.
- Cek Redis memakai whitelist perintah baca (tanpa `KEYS`, `FLUSH*`, `CONFIG`, dll).
- Kredensial: pakai profil koneksi (`connection:`) atau `${ENV_VAR}` di URL; file run di `runs/` hanya berisi nama koneksi/placeholder, bukan password. Folder `data/` berisi password lokal, jangan di-commit (sudah di `.gitignore`).
- Hanya uji sistem yang Anda miliki atau berizin untuk diuji.

## Catatan teknis

- Scenario memakai `FastHttpUser` (geventhttpclient) secara default: sekitar 2x lebih hemat CPU daripada `HttpUser`. Proxy dipasang per user dengan membuat client sendiri (mendukung `http://user:pass@host:port`), cookie endpoint digabung dengan cookie sesi, dan timeout per endpoint lewat `gevent.Timeout`. Bila target bermasalah dengan client ini, set `http_client: standard` di scenario (kembali ke `HttpUser`/requests).
- Mode `standard` memakai `trust_env=False`, jadi variabel `HTTP_PROXY/HTTPS_PROXY` di mesin Anda tidak ikut terpakai. Client fast memang tidak membaca variabel itu.
- Proxy `https://` ke target HTTPS lewat tunnel CONNECT; `demo/mini_proxy.py` hanya untuk HTTP.
- Hemat resource server: respons API di-gzip, polling UI berhenti saat tab tersembunyi dan hanya meminta titik deret waktu baru, database UAT SQLite memakai mode WAL. Rinciannya, batas resource service/Docker, serta backup dan pembersihan terjadwal ada di [docs/DEPLOY.md](docs/DEPLOY.md) bagian 13.
- Statistik live ditulis oleh locustfile ke `runs/<id>/live.json` tiap detik; CSV Locust (`stats`, `stats_history`, `failures`) disimpan di folder run yang sama.
- Satu run aktif pada satu waktu.
- **Multi-proses** (`--processes` Locust, tidak tersedia di Windows): pilih di Uji Beban langkah 2, API `processes`, atau CLI `-p/--processes`. Scenario dan uji cepat default **Otomatis** = 1 proses per 100 user, maks jumlah core. Locustfile kustom default 1 proses karena hitungan di variabel modul (mis. ringkasan akhir) tidak terbagi antar proses; statistik request tetap digabung. Pada scenario, `{{seq}}`, urutan data payload, giliran akun login, dan proxy round-robin dibagi per proses sehingga tidak dobel, dan hitungan kuota/login dari worker dijumlahkan di master.
- Contoh ukur (mock lokal, 50 user tanpa jeda, 15 dtk): `HttpUser` 1 proses ±1.500 req/dtk dengan 1 core penuh; `FastHttpUser` 1 proses ±3.100 req/dtk; 4 proses ±4.700 req/dtk dengan target sebagai batas. Angka bergantung mesin dan target.
- Untuk beban melebihi satu mesin, jalankan Locust terdistribusi (`--master/--worker`) memakai `stresstest/locustfile.py` yang sama.

## UI

Hasil statistik ditampilkan sebagai list kartu per endpoint (metrik membungkus, tanpa geser horizontal), tab hasil membungkus ke baris berikutnya, dan menu samping bisa diciutkan jadi ikon saja (tombol di navbar desktop, pilihan diingat di browser).

`static/vuexy-theme.css` meniru tampilan Vuexy (sidebar, kartu, warna primer `#7367f0`, font Public Sans) di atas Bootstrap 5 dan Tabler Icons dari CDN. Vuexy adalah template berbayar sehingga file aslinya tidak disertakan. Bila Anda punya lisensi, ganti link CSS di `static/index.html` dengan `core.css` + `theme-default.css` Vuexy; nama class sudah mengikuti konvensinya.

## Tes

```bash
pytest -q        # unit + end-to-end (butuh redis-server) -> Locust asli, proxy, SQLite, Redis
```

## Referensi

- Locust: [running without the web UI](https://docs.locust.io/en/stable/running-without-web-ui.html), [opsi konfigurasi & `--csv`](https://docs.locust.io/en/stable/configuration.html), [HttpSession (proxies)](https://docs.locust.io/en/stable/api.html#locust.clients.HttpSession)
- [Locust for JMeter users: setting a proxy](https://howardosborne.github.io/locust_for_jmeter_users/other_features.html)

## Pola beban, login, dan laporan tahap

**Pola beban (`shape`)** menggantikan `users`/durasi di halaman Uji Beban:

| tipe | isi | kegunaan |
|---|---|---|
| `step` | `step_users`, `step_seconds`, `steps` | naik bertahap, cari titik patah |
| `ramp` | `from_users`, `to_users`, `seconds` | naik/turun linear |
| `spike` | `base_users`, `spike_users`, `base_seconds`, `spike_seconds`, `recover_seconds` | lonjakan mendadak lalu pulih |
| `custom` | `stages: [{duration, users}]` | bebas |

Hasil run menampilkan grafik user/RPS dan p95/gagal%, serta **laporan per tahap**. Tahap dinyatakan patah bila gagal > `thresholds.max_fail_pct` (default 1%) atau p95 melebihi `max_p95_ms` (jika kosong: lebih dari 3x p95 tahap pertama). Beberapa detik awal tiap tahap diabaikan agar masa transisi tidak mengotori angka.

**Login sekali per user (`auth`)**: tiap user login satu kali memakai akun dari `credentials` (bergiliran), token dipakai di semua request, dan login ulang otomatis saat status ada di `refresh_on_status` (default 401) atau tiap `refresh_every_seconds`. Endpoint publik diberi `auth: false`. Password boleh `${ENV_VAR}`. Statistik login/refresh tampil di halaman run.

## Resource mesin penguji, laporan, cookies, dan alur

- **Resource**: selama run dicatat tiap detik CPU, memori, disk (terpakai, baca/tulis), jaringan, dan CPU/RAM proses Locust. Ini metrik mesin penguji, bukan server target. Jika CPU host >= 85%, RAM >= 90% atau disk >= 90%, muncul peringatan bahwa latensi bisa mencerminkan generator yang kewalahan.
- **Laporan**: tombol "Laporan HTML / MD / JSON" di halaman Uji Beban, atau `GET /api/runs/{id}/report?format=html|md|json`, atau CLI `python -m stresstest run scenarios/demo.yaml --report hasil.html`. HTML mandiri (grafik SVG inline, siap dicetak) berisi ringkasan, grafik, laporan tahap, statistik endpoint, overquota, SLO, auth, resource, verifikasi DB/Redis, dan error.
- **Cookies**: `cookies:` di level scenario atau endpoint (endpoint menimpa; nilai boleh `{{var}}` dan `${ENV}`). Cookie dari `Set-Cookie` (mis. login sesi) disimpan otomatis per user. Untuk login berbasis cookie, kosongkan `token_path` dan isi `login.expect_cookie: [sid]`.
- **Multi endpoint**: `flow: random` (acak sesuai `weight`) atau `flow: sequence` (tiap user menjalankan endpoint aktif berurutan sesuai daftar, lalu mengulang).
- **Responsif**: menu geser dengan backdrop di layar kecil, tabel bisa digulir, form dan kartu menyesuaikan lebar.
