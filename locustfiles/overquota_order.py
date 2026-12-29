"""
Locust - Pengujian OVERQUOTA, LIMIT PER AKUN, dan CALLBACK ENGINE lewat endpoint stresstest
===========================================================================================
Satu file untuk semua skenario positif dan negatif di docs/FLOW-overquota.md (repo API).
File lama: locustfile_backup_20261204.py (POST /order asli) dan locustfile_callback.py
(skenario callback, sekarang digabung ke sini sebagai CallbackUser).

Endpoint yang diuji (tidak memanggil B2C):
  - pwa    : POST /order/stresstest          (StresstestController@storeStresstest)
             Cek limit SAMA dengan POST /order: limit pending (check_limit_order=true),
             kunci limit akun, Order Limit (product_limit + time_limit), additional_limit
             transaction/ktp, promo KTP. detikpayment=true membuat transaksi ke DetikPayment.
  - sukha  : POST /order/client/stresstest   (channel=sukha, VA dummy, TANPA cek limit)
  - msmile : POST /order/client/stresstest   (channel=msmile, VA dummy, TANPA cek limit)
  - callback: POST /transaction/notif_detik_payment (sama dengan DetikPayment memanggil verify_url),
             diteruskan API ke engine (Celery update_transaction_status).

Semua order mengirim transaction_type=redis. Tanpa field ini API TIDAK memotong quota.
Satuan quota dan limit = jumlah TIKET (qty), bukan qty x ticket_qty_include.

IDENTITAS AKUN (penting untuk skenario limit)
---------------------------------------------
API menghitung limit per akun: login per dc_id, non login per e-mail pesanan. Nomor HP tidak
dipakai. Tiap user Locust punya 1 akun tetap:
  SUBJEK=email (default)  : tanpa dc_id, e-mail tetap per user Locust
  SUBJEK=dc               : dc_id sintetis tetap per user Locust (wajib untuk promo KTP / alloprime)
  AKUN_POOL_SIZE=N        : semua user berbagi N akun (uji race limit akun). PHONE_POOL_SIZE = nama lama.

DAFTAR SKENARIO (SATU tag per run)
----------------------------------
A. Quota tanpa limit akun (tiket TANPA product_limit dan additional_limit)
  Tag                 Jenis    Yang dibuktikan
  quota_rebutan       positif  50 user rebutan qty 1 sampai habis, qty sukses == sisa awal, tidak oversell
  quota_qty_acak      positif  qty acak 1-3, tidak oversell; sisa < qty ditolak error_limit_quota_reduce
  qty_include         positif  tiket include > 1: quota turun per tiket, bukan per orang
  multi_ticket        positif  1 order 2 tiket berbeda: tiap tiket tidak oversell, order ditolak utuh
  tanpa_limit         positif  akun sama order berulang: hanya quota yang boleh menolak
  quota_over_request  negatif  qty > sisa quota selalu ditolak (alias n02_overquota)
  n03_bersamaan       negatif  3-5 user order qty 1 serentak saat sisa 2: maks 2 sukses
  quota_penuh         negatif  quota sudah 0: semua order ditolak, Redis tetap 0 (tidak negatif)
  tier_rebutan        negatif  2 tier produk SAMA (TICKET_ID, TICKET_ID_2) berebut 1 key quota, sendiri dan digabung
  multi_ticket_sama   negatif  ticket_id sama 2 baris dalam 1 order: cek oversell/bocor
  flush_redis         negatif  key quota dihapus saat order berjalan (FLUSH_STRATEGY ronde|watch)

B. Limit order pending per akun (LIMIT_TRANSACTION_PER_EMAIL di API, pwa)
  limit_booking       pos/neg  order BO per akun <= LIMIT_PENDING; sisanya error_max_order,
                               quota order yang ditolak kembali (CEK_REDIS)

C. Order Limit (product_limit + time_limit, pwa)
  order_limit         pos/neg  qty acak 1..LIMIT_ORDER+1; qty sukses per akun <= LIMIT_ORDER
                               (alias limit_user). Isi NIK_PREFIX_VALID untuk tiket promo KTP.
  order_limit_paralel negatif  semua user order serentak untuk AKUN_POOL_SIZE akun: kunci limit
                               akun (error_order_in_progress), qty per akun tetap <= LIMIT_ORDER
  order_limit_tier    negatif  2 baris tier produk sama (TICKET_ID_2) total > LIMIT_ORDER: ditolak
  promo_ktp_valid     positif  NIK sesuai regional lolos sampai quota habis
  promo_ktp_invalid   negatif  NIK di luar regional selalu invalid_nik

D. Additional limit (pwa)
  additional_transaction pos/neg additional_limit ["transaction"]: tiap akun maks 1 order per periode,
                               order ke-2 ditolak trx_limit_daily/period
  additional_ktp      pos/neg  additional_limit ["ktp"]: qty per NIK <= LIMIT_ORDER; akun yang sudah
                               order dengan NIK A lalu memakai NIK B ditolak nik_doesnt_match

E. Callback engine (CallbackUser, -u 1, alur berurutan per order; butuh NOTIF_SECRET_ID)
  n04_callback_dobel     FL 2x berurutan: quota kembali sekali
  n05_callback_bersamaan FL paralel untuk order yang sama: quota kembali sekali
  n06_status_final       SC untuk order yang sudah FL diabaikan
  n07_bayar_sukses       SC: quota tidak kembali
  n08_pending_ulang      BO berulang: quota tidak berubah
  n09_redis_tidak_sinkron Redis di-SET manual terlalu besar, lalu FL: pengembalian dibatasi DB
  n10_order_tidak_ada    callback order_id tidak ada: ditolak, quota tidak berubah
  n11_expired            order dibiarkan sampai engine meng-EX-kan: quota kembali sekali (lama)
  n12_limit_kembali      Order Limit habis, order di-FL: jatah akun kembali, order baru lolos
  n13_pending_kembali    limit pending habis, 1 order di-FL: slot pending kembali
  n14_rebuild_lalu_gagal key quota dihapus dan dibangun ulang dari DB, lalu order di-FL:
                         Redis = kapasitas - qty BO/SC/ST (tidak lebih)

F. Perubahan status lewat API (StatusUser, -u 1, semua channel; butuh akses Redis dan >= 4 paket quota)
  Endpoint: POST /transaction/order/status/update dan POST /transaction/update/status (reopen).
  semua_status           menjalankan s01-s12 berurutan dalam satu run
  s01_matriks_status     25 kombinasi BO/SC/ST/FL/EX -> BO/SC/ST/FL/EX: quota hanya bergerak saat
                         order mulai atau berhenti memegang quota
  s02_ex_bersamaan       EX dan FL paralel untuk order yang sama: quota kembali sekali
  s03_bayar_vs_expired   SC dan EX paralel: quota akhir cocok dengan status akhir
  s04_bulk_lepas         bulk EX dengan order_id dobel dan tidak dikenal: tiap order kembali sekali
  s05_reopen_cukup       FL/EX -> BO saat quota cukup memotong lagi; reopen kedua ditolak 404
  s06_reopen_habis       quota 0: reopen ditolak 409 di kedua endpoint (BO/SC/ST), quota tetap 0
  s07_reopen_bersamaan   banyak order EX berebut sisa 1 paket: tepat 1 hidup kembali
  s08_bulk_reopen_kurang bulk reopen melebihi sisa: semua ditolak, tidak ada yang terpotong
  s09_sisa_kurang        sisa 1 paket: reopen dan order 2 paket ditolak, order 1 paket lolos
  s10_redis_salah        Redis terlalu besar lalu EX: tidak ditambah melewati sisa DB (REDIS_MODE=langsung)
  s11_key_hilang         key quota hilang lalu EX, dan order bersamaan saat key kosong: dibangun tepat dari DB
  s12_campuran           order, EX, FL, SC, dan reopen bersamaan (S_PARALEL): order hidup <= sisa awal
  s13_antar_channel      order dan EX di channel lain tidak mengubah quota CHANNEL ini (butuh TICKET_ID_LAIN)

  Nama kelas boleh tidak disebut; kelas dipilih otomatis dari tag.

KOMBINASI YANG DIATUR LEWAT ENV
-------------------------------
  Ulangi quota_rebutan, quota_qty_acak, n03_bersamaan, quota_over_request, quota_penuh, dan semua_status untuk:
    channel     CHANNEL=pwa | sukha | msmile
    tipe hari   BOOKING_DATE hari kerja dan akhir pekan (TICKET_ID tipe yang sama)
    qty include QTY_INCLUDE=1 dan tiket paket QTY_INCLUDE=<qty_include produk>
    pembeli     SUBJEK=email dan SUBJEK=dc
  Order FL/EX -> BO dari CMS saat quota habis memang diizinkan CMS, jadi tidak diuji sebagai pelanggaran.
  Reset Quota / simpan produk CMS: klik di CMS saat quota_rebutan berjalan dengan CEK_REDIS=true.

ENV
---
  CHANNEL           pwa | sukha | msmile (default pwa)
  TICKET_ID         override ticket_id di CHANNEL_CONFIG
  TICKET_ID_2       tiket kedua (multi_ticket: produk lain; order_limit_tier: tier lain produk SAMA)
  QTY_INCLUDE       qty_include produk (default 1). qty skenario A dan F dikalikan ini; API menolak qty bukan kelipatan
  QTY_INCLUDE_2     qty_include tiket kedua (multi_ticket; default QTY_INCLUDE)
  QTY_TIER_1/_2     tier_rebutan: qty tiap baris, harus masuk min_qty-max_qty tier (default QTY_INCLUDE)
  S_PARALEL         StatusUser: jumlah request bersamaan (default 10)
  TICKET_ID_LAIN    s13: "channel:ticket_id" dipisah koma, mis. "sukha:1002,msmile:1003"
  SISA_QUOTA_AWAL   sisa quota Redis tiket 1 sebelum run (default 10)
  SISA_QUOTA_AWAL_2 sisa quota Redis tiket 2 (multi_ticket, default 10)
  BOOKING_DATE      YYYY-MM-DD (default hari ini)
  LIMIT_ORDER       product_limit tiket uji (wajib untuk order_limit*, additional_*, n12)
  LIMIT_PENDING     LIMIT_TRANSACTION_PER_EMAIL di API (default 3)
  SUBJEK            email | dc (lihat IDENTITAS AKUN)
  AKUN_POOL_SIZE    0 = 1 akun per user Locust; N = N akun dipakai bergantian semua user
  NIK_PREFIX_VALID  awalan NIK terdaftar di product_regional (promo KTP), mis. "3275"
  NIK_PREFIX_INVALID awalan NIK di luar regional (default "99")
  NIK_BEDA_PERSEN   additional_ktp: persen request yang memakai NIK lain (default 20)
  EXPIRED_MINUTES   dikirim sebagai expired_minutes (catatan: API stresstest belum meneruskannya
                    ke DetikPayment, jadi masa berlaku order mengikuti setting engine)
  LOCUST_HOST, PROXY_URL ("" = tanpa proxy)

  Cek Redis (wajib flush_redis, quota_penuh, n09, n14, StatusUser; opsional untuk skenario lain dengan CEK_REDIS=true):
  REDIS_PREFIX, PRODUCT_ID, PRODUCT_TYPE, QUOTA_KEY  key quota = {prefix}_product_quota_{YYYYMMDD}_{product_id}_{type}_{channel}
  REDIS_MODE        langsung | api. langsung: REDIS_HOST/PORT/DB/USERNAME/PASSWORD/TLS (redis-py).
                    api: INTERNAL_SECRET (ORDER_STATUS_SECRET) lewat /get_data_redis_by_name.
                    Endpoint ini tidak ada di API versi baru; di sana pakai langsung.
  CEK_REDIS         true: baca key quota di awal dan akhir run, bandingkan dengan qty sukses
                    (quota bocor dari rollback = FAIL)
  FLUSH_STRATEGY, WATCH_POLL_MS, FLUSH_RONDE_DETIK, FLUSH_OFFSETS_MS, ORDER_SEBAR_MS  khusus flush_redis

  Callback (CallbackUser):
  NOTIF_SECRET_ID   WAJIB. DETIKPAYMENT_SECRET_ID di API (tidak pernah dicetak)
  JEDA_ENGINE       batas detik menunggu engine (default 30)
  JEDA_SKIP         detik menunggu callback yang seharusnya dilewati engine (default 10)
  JEDA_EXPIRE       n11: batas detik menunggu order EX (default 900)
  N05_PARALEL, N09_REDIS_SALAH, JEDA_MANUAL  lihat skenario

CARA MENJALANKAN (maksimal 50 concurrent user; staging/development saja)
------------------------------------------------------------------------
  # A. quota (tiket tanpa limit)
  CHANNEL=pwa SISA_QUOTA_AWAL=10 locust -f locustfile.py OverquotaUser --headless -u 50 -r 10 -t 2m --tags quota_rebutan
  CHANNEL=pwa SISA_QUOTA_AWAL=2  locust -f locustfile.py OverquotaUser --headless -u 5 -r 5 -t 30s --tags n03_bersamaan
  CHANNEL=pwa SISA_QUOTA_AWAL=0 CEK_REDIS=true REDIS_PREFIX=<prefix> PRODUCT_ID=<id> REDIS_HOST=127.0.0.1 REDIS_PORT=6380 \
    locust -f locustfile.py OverquotaUser --headless -u 20 -r 10 -t 30s --tags quota_penuh

  # B. limit pending: tiket tanpa limit, quota besar
  CHANNEL=pwa TICKET_ID=<tiket> LIMIT_PENDING=3 SISA_QUOTA_AWAL=100 locust -f locustfile.py OverquotaUser --headless -u 10 -r 5 -t 1m --tags limit_booking

  # C. Order Limit (product_limit=2), quota > user x LIMIT_ORDER
  CHANNEL=pwa TICKET_ID=<tiket_limit> LIMIT_ORDER=2 SISA_QUOTA_AWAL=100 locust -f locustfile.py OverquotaUser --headless -u 20 -r 5 -t 1m --tags order_limit
  CHANNEL=pwa TICKET_ID=<tiket_limit> LIMIT_ORDER=2 AKUN_POOL_SIZE=3 SISA_QUOTA_AWAL=100 locust -f locustfile.py OverquotaUser --headless -u 30 -r 30 -t 30s --tags order_limit_paralel
  CHANNEL=pwa TICKET_ID=<tier_a> TICKET_ID_2=<tier_b_produk_sama> LIMIT_ORDER=3 SISA_QUOTA_AWAL=100 locust -f locustfile.py OverquotaUser --headless -u 10 -r 5 -t 1m --tags order_limit_tier

  # D. additional limit
  CHANNEL=pwa TICKET_ID=<tiket_add_trx> LIMIT_ORDER=2 SISA_QUOTA_AWAL=100 locust -f locustfile.py OverquotaUser --headless -u 20 -r 5 -t 1m --tags additional_transaction
  CHANNEL=pwa SUBJEK=dc TICKET_ID=<tiket_add_ktp> LIMIT_ORDER=2 SISA_QUOTA_AWAL=100 locust -f locustfile.py OverquotaUser --headless -u 20 -r 5 -t 1m --tags additional_ktp

  # E. callback engine (satu tag, -u 1, sebut CallbackUser)
  export NOTIF_SECRET_ID=...   # dari env API, jangan ditulis di file
  CHANNEL=pwa SISA_QUOTA_AWAL=10 CEK_REDIS=true REDIS_PREFIX=<prefix> PRODUCT_ID=<id> REDIS_MODE=api INTERNAL_SECRET=... \
    locust -f locustfile.py CallbackUser --headless -u 1 -r 1 -t 5m --tags n04_callback_dobel
  CHANNEL=pwa TICKET_ID=<tiket_limit> LIMIT_ORDER=2 locust -f locustfile.py CallbackUser --headless -u 1 -r 1 -t 5m --tags n12_limit_kembali

  # F. perubahan status lewat API (INTERNAL_SECRET = ORDER_STATUS_SECRET API). Key quota uji DIHAPUS di awal
  # skenario agar dibangun ulang dari DB: pakai produk dan tanggal khusus uji.
  CHANNEL=pwa REDIS_PREFIX=<prefix> PRODUCT_ID=<id> REDIS_HOST=127.0.0.1 REDIS_PORT=6380 INTERNAL_SECRET=... \\
    locust -f locustfile.py StatusUser --headless -u 1 -r 1 -t 10m --tags semua_status

SETELAH RUN
-----------
  Baca RINGKASAN. Exit code 1 jika ada pelanggaran (oversell, limit akun bocor, over request lolos,
  quota bocor dari rollback, callback FAIL). Cocokkan dengan DB: SUM(qty) BO/SC/ST produk dan tanggal
  uji <= kapasitas. Order uji yang masih BO di akhir skenario callback digagalkan (FL) agar quota kembali.
  Untuk msmile, trigger update status ke engine WAJIB dengan skip_msmile=true.
"""

import logging
import os
import random
import string
import time
import uuid
from datetime import datetime

import gevent
from gevent.event import Event
from locust import HttpUser, between, constant, events, tag, task
from locust.clients import HttpSession
from locust.exception import StopUser

# ---------------------------------------------------------------------------
# KONFIGURASI - sesuaikan dengan data staging
# ---------------------------------------------------------------------------
HOST = os.getenv("LOCUST_HOST", "https://api-staging.example.com")

# Kosongkan env PROXY_URL ("") untuk menonaktifkan proxy
PROXY_URL = os.getenv("PROXY_URL", "http://proxy.example.com:3128")
PROXIES = {"http": PROXY_URL, "https": PROXY_URL} if PROXY_URL else {}

MAX_USERS = 50
CHANNEL = os.getenv("CHANNEL", "pwa").lower()
BOOKING_DATE = os.getenv("BOOKING_DATE", datetime.now().strftime("%Y-%m-%d"))
SISA_QUOTA_AWAL = int(os.getenv("SISA_QUOTA_AWAL", "10"))
EXPIRED_MINUTES = int(os.getenv("EXPIRED_MINUTES", "30"))
LIMIT_ORDER = int(os.getenv("LIMIT_ORDER", "0"))
LIMIT_PENDING = int(os.getenv("LIMIT_PENDING", "3"))
SUBJEK = os.getenv("SUBJEK", "email").lower()
AKUN_POOL_SIZE = int(os.getenv("AKUN_POOL_SIZE") or os.getenv("PHONE_POOL_SIZE") or "0")
NIK_PREFIX_VALID = os.getenv("NIK_PREFIX_VALID", "")
NIK_PREFIX_INVALID = os.getenv("NIK_PREFIX_INVALID", "99")
NIK_BEDA_PERSEN = int(os.getenv("NIK_BEDA_PERSEN", "20"))
# API menolak qty yang bukan kelipatan qty_include (error_qty_step)
QTY_INCLUDE = int(os.getenv("QTY_INCLUDE", "1"))
QTY_INCLUDE_2 = int(os.getenv("QTY_INCLUDE_2") or QTY_INCLUDE)
QTY_POOL = [n * QTY_INCLUDE for n in (1, 2, 3)]
QTY_TIER_1 = int(os.getenv("QTY_TIER_1") or QTY_INCLUDE)
QTY_TIER_2 = int(os.getenv("QTY_TIER_2") or QTY_INCLUDE)
S_PARALEL = int(os.getenv("S_PARALEL", "10"))
TICKET_ID_LAIN = {c.strip().lower(): int(t) for c, t in
                  (x.split(":") for x in os.getenv("TICKET_ID_LAIN", "").split(",") if x.strip())}
TICKET_ID_2 = int(os.getenv("TICKET_ID_2")) if os.getenv("TICKET_ID_2") else None
SISA_QUOTA_AWAL_2 = int(os.getenv("SISA_QUOTA_AWAL_2", "10"))

# Redis (flush_redis, quota_penuh, CEK_REDIS, callback)
INTERNAL_SECRET = os.getenv("INTERNAL_SECRET", "")
REDIS_PREFIX = os.getenv("REDIS_PREFIX", "")
PRODUCT_ID = os.getenv("PRODUCT_ID", "")
PRODUCT_TYPE = os.getenv("PRODUCT_TYPE", "").lower() or (
    "weekend" if datetime.strptime(BOOKING_DATE, "%Y-%m-%d").weekday() >= 5 else "weekday")
QUOTA_KEY = os.getenv("QUOTA_KEY") or (
    f"{REDIS_PREFIX}_product_quota_{BOOKING_DATE.replace('-', '')}_{PRODUCT_ID}_{PRODUCT_TYPE}_{CHANNEL}")
CEK_REDIS = os.getenv("CEK_REDIS", "false").lower() in ("1", "true", "yes")
FLUSH_STRATEGY = os.getenv("FLUSH_STRATEGY", "ronde").lower()
WATCH_POLL_MS = int(os.getenv("WATCH_POLL_MS", "2"))
FLUSH_RONDE_DETIK = float(os.getenv("FLUSH_RONDE_DETIK", "3"))
FLUSH_OFFSETS_MS = sorted(int(x) for x in os.getenv("FLUSH_OFFSETS_MS", "0,150,400,800").split(",") if x.strip())
ORDER_SEBAR_MS = int(os.getenv("ORDER_SEBAR_MS", "1000"))
# Koneksi Redis langsung ke server (mode "langsung"); kosongkan REDIS_HOST untuk lewat endpoint API
REDIS_HOST = os.getenv("REDIS_HOST", "")
REDIS_PORT = int(os.getenv("REDIS_PORT", "6379"))
REDIS_DB = int(os.getenv("REDIS_DB", "0"))
REDIS_USERNAME = os.getenv("REDIS_USERNAME", "")
# Jangan isi default dengan password asli; kirim lewat env saat run
REDIS_PASSWORD = os.getenv("REDIS_PASSWORD", "")
REDIS_TLS = os.getenv("REDIS_TLS", "false").lower() in ("1", "true", "yes")
REDIS_MODE = (os.getenv("REDIS_MODE") or ("langsung" if REDIS_HOST else "api")).lower()

# Callback
NOTIF_SECRET_ID = os.getenv("NOTIF_SECRET_ID", "")
JEDA_ENGINE = int(os.getenv("JEDA_ENGINE", "30"))
JEDA_SKIP = int(os.getenv("JEDA_SKIP", "10"))
JEDA_EXPIRE = int(os.getenv("JEDA_EXPIRE", "900"))
N05_PARALEL = int(os.getenv("N05_PARALEL", "5"))
N09_REDIS_SALAH = int(os.getenv("N09_REDIS_SALAH", "9"))
JEDA_MANUAL = int(os.getenv("JEDA_MANUAL", "120"))

# ticket_id None = belum diisi; script berhenti sebelum mengirim request
CHANNEL_CONFIG = {
    "pwa": {
        "endpoint": "/order/stresstest",
        "site": "bekasi",
        "ticket_id": 1001,
    },
    "sukha": {
        "endpoint": "/order/client/stresstest",
        "site": "bekasi",
        "ticket_id": 1002,
    },
    "msmile": {
        "endpoint": "/order/client/stresstest",
        "site": "bekasi",
        "ticket_id": 1003,
    },
}
if os.getenv("TICKET_ID") and CHANNEL in CHANNEL_CONFIG:
    CHANNEL_CONFIG[CHANNEL]["ticket_id"] = int(os.getenv("TICKET_ID"))
if os.getenv("SITE") and CHANNEL in CHANNEL_CONFIG:
    CHANNEL_CONFIG[CHANNEL]["site"] = os.getenv("SITE")

# Tag yang hanya bisa diuji di pwa: endpoint client stresstest tidak punya cek NIK/limit
TAG_KHUSUS_PWA = {
    "promo_ktp_valid", "promo_ktp_invalid", "limit_user", "limit_booking", "order_limit",
    "order_limit_paralel", "order_limit_tier", "additional_transaction", "additional_ktp",
    "n12_limit_kembali", "n13_pending_kembali",
}
TAG_BUTUH_LIMIT = {"limit_user", "order_limit", "order_limit_paralel", "order_limit_tier",
                   "additional_transaction", "additional_ktp", "n12_limit_kembali"}
TAG_CALLBACK = {
    "n04_callback_dobel", "n05_callback_bersamaan", "n06_status_final", "n07_bayar_sukses",
    "n08_pending_ulang", "n09_redis_tidak_sinkron", "n10_order_tidak_ada", "n11_expired",
    "n12_limit_kembali", "n13_pending_kembali", "n14_rebuild_lalu_gagal",
}
# Skenario StatusUser: tag -> method, dijalankan berurutan oleh semua_status
SKENARIO_STATUS = {
    "s01_matriks_status": "s01", "s02_ex_bersamaan": "s02", "s03_bayar_vs_expired": "s03",
    "s04_bulk_lepas": "s04", "s05_reopen_cukup": "s05", "s06_reopen_habis": "s06",
    "s07_reopen_bersamaan": "s07", "s08_bulk_reopen_kurang": "s08", "s09_sisa_kurang": "s09",
    "s10_redis_salah": "s10", "s11_key_hilang": "s11", "s12_campuran": "s12",
}
TAG_STATUS = set(SKENARIO_STATUS) | {"semua_status", "s13_antar_channel"}
TAG_BUTUH_REDIS = {"flush_redis", "quota_penuh", "n09_redis_tidak_sinkron", "n14_rebuild_lalu_gagal"} | TAG_STATUS
# Semua order di tag ini seharusnya ditolak quota
TAG_HARUS_DITOLAK = {"quota_over_request", "n02_overquota", "quota_penuh"}
# qty tag ini mengikuti QTY_INCLUDE
TAG_QTY_INCLUDE = {"quota_rebutan", "quota_qty_acak", "qty_include", "quota_over_request", "n02_overquota",
                   "n03_bersamaan", "quota_penuh", "flush_redis", "tanpa_limit", "multi_ticket", "tier_rebutan",
                   "multi_ticket_sama"} | TAG_STATUS
STATUS_PEGANG = ("BO", "SC", "ST")
STATUS_LEPAS = ("FL", "EX")

# message_key penolakan dari API, dikelompokkan per jenis
KEY_QUOTA = {"error_limit_quota", "error_limit_quota_reduce"}
KEY_LIMIT_USER = {"purchase_limit_daily", "purchase_limit_period", "max_trx_quota_order", "max_trx_first_order"}
KEY_LIMIT_TRX = {"trx_limit_daily", "trx_limit_period"}
KEY_LIMIT_BOOKING = {"error_max_order"}
KEY_KUNCI = {"error_order_in_progress"}
KEY_NIK = {"invalid_nik"}
KEY_NIK_LAIN = {"nik_doesnt_match", "nik_used_by_other_user"}

# ---------------------------------------------------------------------------
# Rekap hasil (locust single process; jangan dipakai dengan --processes/worker)
# ---------------------------------------------------------------------------
STATS = {
    "order_sukses": 0,
    "qty_sukses": 0,
    "ditolak_quota": 0,
    "ditolak_limit_user": 0,
    "ditolak_limit_trx": 0,
    "ditolak_limit_booking": 0,
    "ditolak_kunci": 0,
    "ditolak_nik": 0,
    "ditolak_nik_lain": 0,
    "ditolak_validasi": 0,
    "ditolak_qty": 0,
    "error_lain": 0,
    "koneksi_gagal": 0,
    # pelanggaran -> exit code 1
    "over_request_lolos": 0,
    "nik_invalid_lolos": 0,
    "limit_muncul_di_tanpa_limit": 0,
    "tier_lewat_limit_lolos": 0,
    "nik_beda_lolos": 0,
    "quota_penuh_lolos": 0,
}
ORDER_IDS = []
# Per akun (subjek limit API): jumlah order dan qty yang sukses
AKUN_ORDER = {}
AKUN_QTY = {}
AKUN_NIK = {}
NIK_QTY = {}
AKUN_POOL = []
# Qty sukses per ticket_id (dipakai multi_ticket untuk cek oversell tiap tiket)
QTY_PER_TICKET = {}
AKTIF_TAGS = set()
# Diset saat spawn selesai; dipakai skenario serentak
SEMUA_USER_SIAP = Event()
# flush_redis: aba-aba ronde yang sedang ditunggu user, diganti tiap ronde oleh koordinator
ABA_ABA = [Event()]
FLUSH_STATS = {"ronde": 0, "flush_terkirim": 0, "flush_gagal": 0, "del_kena_key": 0,
               "key_ada_sebelum": None, "key_akhir": None,
               "del_setelah_potong": 0, "key_dibangun_ulang": 0, "poll_gagal": 0}
# Callback: (skenario, nama cek, harapan, aktual, PASS/FAIL/MANUAL)
HASIL = []


def random_phone():
    return "8" + "".join(random.choices(string.digits, k=10))


def random_nik(prefix):
    return prefix + "".join(random.choices(string.digits, k=16 - len(prefix)))


def buat_akun():
    """Satu akun uji: subjek limit API = dc_id (SUBJEK=dc) atau e-mail pesanan (SUBJEK=email)."""
    email = f"loadtest.{uuid.uuid4().hex[:12]}@example.com"
    dc_id = str(random.randint(900000000, 999999999)) if SUBJEK == "dc" else ""
    return {
        "email": email,
        "dc_id": dc_id,
        "phone": random_phone(),
        "nik": random_nik(NIK_PREFIX_VALID or "32"),
        "subjek": f"dc:{dc_id}" if dc_id else f"email:{email}",
    }


def build_payload(qty, akun=None, extra=None, tickets=None, channel=None):
    channel = channel or CHANNEL
    cfg = CHANNEL_CONFIG[channel]
    akun = akun or buat_akun()
    payload = {
        "site": cfg["site"],
        "date": BOOKING_DATE,
        "name": "Load Test " + "".join(random.choices(string.ascii_uppercase, k=5)),
        "email": akun["email"],
        "country_code": "ID",
        "country_name": "Indonesia",
        "dial_code": "+62",
        "phone": akun["phone"],
        "nationality": "local",
        "transaction_type": "redis",
        "tickets": tickets or [{"ticket_id": cfg["ticket_id"], "qty": qty}],
    }
    if akun["dc_id"]:
        payload["dc_id"] = akun["dc_id"]
    if channel == "pwa":
        payload.update({"detikpayment": "true", "expired_minutes": EXPIRED_MINUTES})
    if channel in ("sukha", "msmile"):
        payload.update({
            "channel": channel,
            "custom_phone": akun["phone"],
            "custom_email": akun["email"],
            "encrypt_url": "false",
        })
    if extra:
        payload.update(extra)
    return payload


def klasifikasi(status, message_key, message=None):
    """Kategori penolakan dari API (render() selalu HTTP 200; kode bisnis di field status)."""
    if status == 422:
        return "validasi"
    if status == 400 and str(message_key or "").startswith("error_qty_"):
        return "qty"
    if status != 401:
        return None
    # /order/client/stresstest menolak quota tanpa message_key; teksnya selalu Indonesia
    if not message_key and "kuota tiket" in str(message or "").lower():
        return "quota"
    for kategori, keys in (("quota", KEY_QUOTA), ("limit_user", KEY_LIMIT_USER), ("limit_trx", KEY_LIMIT_TRX),
                           ("limit_booking", KEY_LIMIT_BOOKING), ("kunci", KEY_KUNCI), ("nik", KEY_NIK),
                           ("nik_lain", KEY_NIK_LAIN)):
        if message_key in keys:
            return kategori
    return None


# ---------------------------------------------------------------------------
# Akses key quota Redis: lewat endpoint internal API atau koneksi Redis langsung
# ---------------------------------------------------------------------------
REDIS_ENV = []

# API versi baru tidak menyediakan endpoint Redis lewat HTTP.
ENDPOINT_REDIS_DIHAPUS = (
    "Endpoint /get_data_redis_by_name atau /clear_redis_by_name tidak ada di API (404). Endpoint ini dihapus "
    "di API versi baru. Pakai REDIS_MODE=langsung dengan REDIS_HOST/PORT/DB/USERNAME/PASSWORD."
)


class RedisLewatApi:
    """GET/DEL lewat /get_data_redis_by_name dan /clear_redis_by_name (header X-Internal-Secret)."""

    def __init__(self):
        env = REDIS_ENV[0]
        self.session = HttpSession(base_url=HOST, request_event=env.events.request, user=None)
        self.session.headers["X-Internal-Secret"] = INTERNAL_SECRET
        if PROXIES:
            self.session.proxies.update(PROXIES)
        self.redis_error = OSError

    def label(self):
        return f"api {HOST}"

    def baca(self):
        resp = self.session.get("/get_data_redis_by_name", params={"key": QUOTA_KEY}, name="redis GET quota")
        if resp.status_code == 401:
            raise SystemExit("get_data_redis_by_name 401: INTERNAL_SECRET salah atau ORDER_STATUS_SECRET belum diisi di API")
        if resp.status_code == 404:
            raise SystemExit(ENDPOINT_REDIS_DIHAPUS)
        try:
            nilai = resp.json().get(QUOTA_KEY)
        except (ValueError, AttributeError):
            # Key tidak ada -> API mengembalikan [] (bukan object)
            return None
        return int(nilai[0]) if isinstance(nilai, list) and nilai else None

    def baca_diam(self):
        return self.baca()

    def hapus(self, ronde, offset_ms, nama=None):
        with self.session.get("/clear_redis_by_name", params={"key": QUOTA_KEY}, catch_response=True,
                              name=nama or f"redis DEL quota [+{offset_ms}ms]") as resp:
            if resp.status_code == 404:
                resp.failure("endpoint clear_redis_by_name tidak ada di API")
                raise SystemExit(ENDPOINT_REDIS_DIHAPUS)
            if resp.status_code == 200 and resp.text.strip() == "DONE":
                FLUSH_STATS["flush_terkirim"] += 1
                resp.success()
                return 1
            FLUSH_STATS["flush_gagal"] += 1
            resp.failure(f"ronde {ronde}: http={resp.status_code} body={resp.text[:100]}")
            return 0

    def set_nilai(self, nilai):
        return False


class RedisLangsung:
    """GET/DEL langsung ke Redis server yang dipakai API (redis-py, socket di-patch gevent oleh Locust)."""

    def __init__(self):
        import redis  # hanya dibutuhkan mode langsung
        from redis.backoff import NoBackoff
        from redis.retry import Retry

        self.redis_error = redis.RedisError

        def buat_client(username, password):
            return redis.Redis(
                host=REDIS_HOST, port=REDIS_PORT, db=REDIS_DB,
                username=username or None, password=password or None,
                ssl=REDIS_TLS, socket_connect_timeout=5, socket_timeout=5,
                decode_responses=True,
                # Redis server lama belum mendukung HELLO/RESP3; pakai RESP2 agar tidak ada warning fallback
                protocol=2,
                # Tanpa retry: DEL yang diulang tidak lagi jatuh di offset yang dimaksud
                retry=Retry(NoBackoff(), 0),
                max_connections=max(4, len(FLUSH_OFFSETS_MS) * 2),
            )

        self.client = buat_client(REDIS_USERNAME, REDIS_PASSWORD)
        try:
            self.client.ping()
        except self.redis_error as e:
            if "no password is set" not in str(e):
                self._gagal_konek(e)
            logging.warning("Redis %s tidak memakai password, tetapi REDIS_USERNAME/REDIS_PASSWORD terisi dari env. "
                            "Menyambung ulang tanpa AUTH (hapus dengan: unset REDIS_USERNAME REDIS_PASSWORD)",
                            self.label())
            self.client = buat_client(None, None)
            try:
                self.client.ping()
            except self.redis_error as e2:
                self._gagal_konek(e2)

    def _gagal_konek(self, e):
        pesan = f"Tidak bisa terhubung ke Redis {self.label()}: {type(e).__name__}: {e}"
        if "SSH-" in str(e):
            pesan += (" -> port ini SSH, bukan Redis. Pakai port Redis (umumnya 6379), atau buka tunnel "
                      "ssh -N -L 6380:127.0.0.1:6379 <user>@<server> lalu REDIS_HOST=127.0.0.1 REDIS_PORT=6380")
        elif "invalid username-password" in str(e) or "NOAUTH" in str(e):
            pesan += " -> cek REDIS_PASSWORD (dan REDIS_USERNAME jika Redis memakai ACL)"
        logging.error(pesan)
        raise SystemExit(pesan)

    def label(self):
        return f"redis{'s' if REDIS_TLS else ''}://{REDIS_HOST}:{REDIS_PORT}/{REDIS_DB}"

    def _catat(self, nama, mulai, exc=None):
        REDIS_ENV[0].events.request.fire(
            request_type="REDIS", name=nama, response_time=(time.monotonic() - mulai) * 1000,
            response_length=0, exception=exc, context={})

    def baca(self):
        mulai = time.monotonic()
        try:
            nilai = self.client.get(QUOTA_KEY)
        except self.redis_error as e:
            self._catat("GET quota", mulai, e)
            return None
        self._catat("GET quota", mulai)
        return int(nilai) if nilai is not None else None

    def baca_diam(self):
        """GET tanpa event Locust; dipakai poll mode watch agar statistik tidak dibanjiri GET."""
        nilai = self.client.get(QUOTA_KEY)
        return int(nilai) if nilai is not None else None

    def hapus(self, ronde, offset_ms, nama=None):
        """DEL key quota saja (key versi _gen dibiarkan: order berikutnya mengisi ulang dengan versi baru)."""
        nama = nama or f"DEL quota [+{offset_ms}ms]"
        mulai = time.monotonic()
        try:
            terhapus = self.client.delete(QUOTA_KEY)
        except self.redis_error as e:
            FLUSH_STATS["flush_gagal"] += 1
            self._catat(nama, mulai, e)
            return 0
        FLUSH_STATS["flush_terkirim"] += 1
        FLUSH_STATS["del_kena_key"] += terhapus
        self._catat(nama, mulai)
        return terhapus

    def set_nilai(self, nilai):
        """SET key quota (n09). Versi _gen tidak diubah, sama dengan SET manual lewat redis-cli."""
        self.client.set(QUOTA_KEY, nilai)
        return True


REDIS_AKSES = []


def redis_aktif():
    return bool(REDIS_AKSES)


def baca_quota_redis():
    """Sisa quota di Redis, None jika key tidak ada, tidak bisa dibaca, atau akses Redis tidak diaktifkan."""
    return REDIS_AKSES[0].baca() if REDIS_AKSES else None


def _flush_sekali(ronde, offset_ms):
    REDIS_AKSES[0].hapus(ronde, offset_ms)


def _koordinator_flush():
    """Tiap ronde: lepas aba-aba ke semua user (order) dan kirim DEL key quota pada saat yang sama."""
    while True:
        gevent.sleep(FLUSH_RONDE_DETIK)
        FLUSH_STATS["ronde"] += 1
        ronde = FLUSH_STATS["ronde"]
        aba_aba, ABA_ABA[0] = ABA_ABA[0], Event()
        mulai = time.monotonic()
        aba_aba.set()
        for offset_ms in FLUSH_OFFSETS_MS:
            sisa = offset_ms / 1000 - (time.monotonic() - mulai)
            if sisa > 0:
                gevent.sleep(sisa)
            gevent.spawn(_flush_sekali, ronde, offset_ms)


def _pengawas_quota():
    """Mode watch: DEL key quota begitu nilainya turun (ada storeQuota yang order-nya belum tersimpan)."""
    akses = REDIS_AKSES[0]
    terakhir = None
    jeda = WATCH_POLL_MS / 1000
    while True:
        try:
            sekarang = akses.baca_diam()
        except akses.redis_error:
            FLUSH_STATS["poll_gagal"] += 1
            gevent.sleep(jeda)
            continue

        if sekarang is not None:
            if terakhir is None:
                FLUSH_STATS["key_dibangun_ulang"] += 1
            elif sekarang < terakhir:
                if akses.hapus(None, None, nama="DEL quota [setelah potong]"):
                    FLUSH_STATS["del_setelah_potong"] += 1
                sekarang = None
        terakhir = sekarang
        gevent.sleep(jeda)


def _siapkan_redis(environment):
    wajib = [("REDIS_PREFIX", REDIS_PREFIX), ("PRODUCT_ID", PRODUCT_ID or os.getenv("QUOTA_KEY"))]
    wajib.append(("INTERNAL_SECRET", INTERNAL_SECRET) if REDIS_MODE == "api" else ("REDIS_HOST", REDIS_HOST))
    kurang = [n for n, v in wajib if not v]
    if kurang:
        raise SystemExit(f"Cek Redis butuh env {', '.join(kurang)}")
    if REDIS_MODE not in ("api", "langsung"):
        raise SystemExit(f"REDIS_MODE harus api atau langsung, dapat: {REDIS_MODE}")
    if "*" in QUOTA_KEY or "?" in QUOTA_KEY or "[" in QUOTA_KEY:
        raise SystemExit("QUOTA_KEY tidak boleh berisi wildcard: clear_redis_by_name memakai KEYS pattern")
    if not QUOTA_KEY.startswith(REDIS_PREFIX):
        raise SystemExit("QUOTA_KEY harus diawali REDIS_PREFIX (pengaman agar tidak menghapus key lain)")
    REDIS_ENV.append(environment)
    REDIS_AKSES.append(RedisLangsung() if REDIS_MODE == "langsung" else RedisLewatApi())
    print(f"=== Redis lewat {REDIS_AKSES[0].label()} | key {QUOTA_KEY} ===")
    FLUSH_STATS["key_ada_sebelum"] = baca_quota_redis()
    if FLUSH_STATS["key_ada_sebelum"] is None:
        print(f"!!! Key {QUOTA_KEY} belum ada di Redis. Wajar jika belum pernah ada order untuk tanggal ini; "
              "jika sudah ada, cek PRODUCT_ID/PRODUCT_TYPE/QUOTA_KEY")
    elif FLUSH_STATS["key_ada_sebelum"] != SISA_QUOTA_AWAL and not AKTIF_TAGS & TAG_STATUS:
        print(f"!!! Redis {FLUSH_STATS['key_ada_sebelum']} != SISA_QUOTA_AWAL {SISA_QUOTA_AWAL}; "
              "harapan dihitung dari SISA_QUOTA_AWAL")


@events.init.add_listener
def _pilih_kelas(environment, **kwargs):
    """Tanpa nama kelas di perintah (mis. dari UI TestForge), kelas dipilih dari tag."""
    opts = environment.parsed_options
    if not opts or getattr(opts, "user_classes", None):
        return
    tags = set(getattr(opts, "tags", None) or [])
    nama = "CallbackUser" if tags & TAG_CALLBACK else "StatusUser" if tags & TAG_STATUS else "OverquotaUser"
    environment.user_classes[:] = [u for u in environment.user_classes if u.__name__ == nama]


@events.test_start.add_listener
def _validasi_konfigurasi(environment, **kwargs):
    opts = environment.parsed_options
    AKTIF_TAGS.update(getattr(opts, "tags", None) or [])

    if CHANNEL not in CHANNEL_CONFIG:
        raise SystemExit(f"CHANNEL harus salah satu dari {list(CHANNEL_CONFIG)}, dapat: {CHANNEL}")
    if CHANNEL_CONFIG[CHANNEL]["ticket_id"] is None:
        raise SystemExit(f"Isi CHANNEL_CONFIG['{CHANNEL}']['ticket_id'] atau env TICKET_ID dulu")
    if SUBJEK not in ("email", "dc"):
        raise SystemExit(f"SUBJEK harus email atau dc, dapat: {SUBJEK}")

    num_users = getattr(opts, "num_users", None) if opts else None
    if num_users and num_users > MAX_USERS:
        raise SystemExit(f"Maksimal {MAX_USERS} concurrent user, diminta {num_users}")

    if not AKTIF_TAGS:
        raise SystemExit("Pilih skenario dengan --tags (lihat DAFTAR SKENARIO di atas file)")
    if len(AKTIF_TAGS) != 1:
        raise SystemExit("Pilih tepat SATU tag per run agar ringkasan bisa dinilai")

    callback = AKTIF_TAGS & TAG_CALLBACK
    kelas = {u.__name__ for u in environment.user_classes}
    if callback and kelas != {"CallbackUser"}:
        raise SystemExit("Skenario callback dijalankan dengan kelas CallbackUser saja: "
                         "locust -f locustfile.py CallbackUser -u 1 --tags <tag>")
    if AKTIF_TAGS & TAG_STATUS:
        if kelas != {"StatusUser"}:
            raise SystemExit("Skenario status dijalankan dengan kelas StatusUser saja: "
                             "locust -f locustfile.py StatusUser -u 1 --tags <tag>")
        if num_users not in (None, 1):
            raise SystemExit("Skenario status adalah alur berurutan; jalankan dengan -u 1 (paralel diatur S_PARALEL)")
        if S_PARALEL < 2:
            raise SystemExit("S_PARALEL minimal 2")
        if "s13_antar_channel" in AKTIF_TAGS and (
                not TICKET_ID_LAIN or CHANNEL in TICKET_ID_LAIN or set(TICKET_ID_LAIN) - set(CHANNEL_CONFIG)):
            raise SystemExit('s13 butuh TICKET_ID_LAIN="channel:ticket_id" untuk channel selain CHANNEL')
    elif "StatusUser" in kelas:
        raise SystemExit("Kelas StatusUser hanya untuk tag s01-s13 dan semua_status")
    if min(QTY_INCLUDE, QTY_INCLUDE_2, QTY_TIER_1, QTY_TIER_2) < 1:
        raise SystemExit("QTY_INCLUDE, QTY_INCLUDE_2, QTY_TIER_1, dan QTY_TIER_2 minimal 1")
    if QTY_INCLUDE > 1 and not AKTIF_TAGS <= TAG_QTY_INCLUDE:
        raise SystemExit(f"QTY_INCLUDE > 1 hanya didukung tag {sorted(TAG_QTY_INCLUDE)}")
    if not callback and "CallbackUser" in kelas:
        raise SystemExit("Skenario order dijalankan dengan kelas OverquotaUser: locust -f locustfile.py OverquotaUser ...")
    if callback:
        if not NOTIF_SECRET_ID and "n10_order_tidak_ada" not in AKTIF_TAGS:
            raise SystemExit("Isi env NOTIF_SECRET_ID (DETIKPAYMENT_SECRET_ID di API)")
        if num_users not in (None, 1):
            raise SystemExit("Skenario callback adalah alur berurutan; jalankan dengan -u 1")
        if CHANNEL not in ("pwa", "sukha"):
            raise SystemExit("Callback hanya pwa atau sukha: msmile butuh skip_msmile yang tidak bisa dikirim lewat callback")

    khusus_pwa = AKTIF_TAGS & TAG_KHUSUS_PWA
    if khusus_pwa and CHANNEL != "pwa":
        raise SystemExit(f"Tag {sorted(khusus_pwa)} hanya untuk CHANNEL=pwa; "
                         "endpoint client stresstest tidak menjalankan cek NIK/limit")
    if AKTIF_TAGS & TAG_BUTUH_LIMIT and LIMIT_ORDER <= 0:
        raise SystemExit("Tag ini butuh env LIMIT_ORDER = product_limit tiket uji")
    if "promo_ktp_valid" in AKTIF_TAGS and not NIK_PREFIX_VALID:
        raise SystemExit("Tag promo_ktp_valid butuh env NIK_PREFIX_VALID (kode regional terdaftar)")
    if AKTIF_TAGS & {"promo_ktp_valid", "promo_ktp_invalid"} and SUBJEK != "dc":
        raise SystemExit("Promo KTP wajib login: jalankan dengan SUBJEK=dc")
    if "n09_redis_tidak_sinkron" in AKTIF_TAGS and SISA_QUOTA_AWAL < 3:
        raise SystemExit("N-09 butuh SISA_QUOTA_AWAL >= 3 (order hold + order target qty 2)")
    if "order_limit_paralel" in AKTIF_TAGS and AKUN_POOL_SIZE <= 0:
        raise SystemExit("order_limit_paralel butuh AKUN_POOL_SIZE > 0 (beberapa user berbagi akun)")

    if AKTIF_TAGS & {"multi_ticket", "order_limit_tier", "tier_rebutan"}:
        if not TICKET_ID_2:
            raise SystemExit("Tag ini butuh env TICKET_ID_2")
        if TICKET_ID_2 == CHANNEL_CONFIG[CHANNEL]["ticket_id"]:
            raise SystemExit("TICKET_ID_2 harus berbeda dari tiket pertama; untuk tiket sama pakai multi_ticket_sama")

    if "flush_redis" in AKTIF_TAGS:
        if FLUSH_STRATEGY not in ("ronde", "watch"):
            raise SystemExit(f"FLUSH_STRATEGY harus ronde atau watch, dapat: {FLUSH_STRATEGY}")
        if FLUSH_STRATEGY == "watch" and REDIS_MODE != "langsung":
            raise SystemExit("FLUSH_STRATEGY=watch butuh REDIS_MODE=langsung (isi REDIS_HOST)")
        if WATCH_POLL_MS < 1:
            raise SystemExit("WATCH_POLL_MS minimal 1")
    if "n09_redis_tidak_sinkron" in AKTIF_TAGS and REDIS_MODE != "langsung":
        print("!!! N-09 lewat REDIS_MODE=api: SET manual dijalankan tester lewat redis-cli")

    if AKTIF_TAGS & TAG_BUTUH_REDIS or CEK_REDIS:
        _siapkan_redis(environment)

    AKUN_POOL.extend(buat_akun() for _ in range(AKUN_POOL_SIZE))

    print(f"=== TEST | tags={sorted(AKTIF_TAGS)} channel={CHANNEL} "
          f"endpoint={CHANNEL_CONFIG[CHANNEL]['endpoint']} ticket={CHANNEL_CONFIG[CHANNEL]['ticket_id']} "
          f"tanggal={BOOKING_DATE} sisa_awal={SISA_QUOTA_AWAL} limit_order={LIMIT_ORDER or '-'} "
          f"limit_pending={LIMIT_PENDING} qty_include={QTY_INCLUDE} subjek={SUBJEK} akun_pool={AKUN_POOL_SIZE or 'per user'} "
          f"cek_redis={'ya' if REDIS_AKSES else 'tidak'} ===")


@events.spawning_complete.add_listener
def _batasi_user(user_count, **kwargs):
    if user_count > MAX_USERS:
        print(f"!!! Jumlah user {user_count} melebihi {MAX_USERS}; hasil test ini tidak valid")
    SEMUA_USER_SIAP.set()
    if "flush_redis" in AKTIF_TAGS and not KOORDINATOR:
        KOORDINATOR.append(gevent.spawn(_pengawas_quota if FLUSH_STRATEGY == "watch" else _koordinator_flush))


KOORDINATOR = []


@events.test_stop.add_listener
def _hentikan_koordinator(**kwargs):
    for g in KOORDINATOR:
        g.kill(block=False)
    if REDIS_AKSES and not AKTIF_TAGS & (TAG_CALLBACK | TAG_STATUS):
        # Tunggu order in-flight selesai sebelum membaca key terakhir
        gevent.sleep(2)
        FLUSH_STATS["key_akhir"] = baca_quota_redis()


# ===========================================================================
# A-D. Skenario order (banyak user)
# ===========================================================================
class OverquotaUser(HttpUser):
    host = HOST
    # Jeda pendek supaya request benar-benar berebut quota
    wait_time = between(0.1, 0.5)

    def on_start(self):
        if PROXIES:
            self.client.proxies.update(PROXIES)
        # Akun tetap per user Locust; subjek limit API = dc_id atau e-mail
        self.akun_tetap = buat_akun()

    def _akun(self):
        return random.choice(AKUN_POOL) if AKUN_POOL else self.akun_tetap

    # ---------------- A. quota ----------------
    @tag("quota_rebutan")
    @task
    def quota_rebutan(self):
        self._order(qty=QTY_INCLUDE, name="quota_rebutan")

    @tag("quota_qty_acak")
    @task
    def quota_qty_acak(self):
        self._order(qty=random.choice(QTY_POOL), name="quota_qty_acak")

    @tag("quota_over_request", "n02_overquota")
    @task
    def quota_over_request(self):
        # Kelipatan QTY_INCLUDE terkecil di atas sisa quota
        qty = (SISA_QUOTA_AWAL // QTY_INCLUDE + 1) * QTY_INCLUDE
        if self._order(qty=qty, name="quota_over_request") == "sukses":
            STATS["over_request_lolos"] += 1

    @tag("n03_bersamaan")
    @task
    def n03_bersamaan(self):
        # Semua user menunggu spawn selesai lalu order sekali secara serentak
        SEMUA_USER_SIAP.wait()
        self._order(qty=QTY_INCLUDE, name="n03_bersamaan")
        raise StopUser()

    @tag("quota_penuh")
    @task
    def quota_penuh(self):
        if self._order(qty=QTY_INCLUDE, name="quota_penuh") == "sukses":
            STATS["quota_penuh_lolos"] += 1

    @tag("flush_redis")
    @task
    def flush_redis(self):
        if FLUSH_STRATEGY == "watch":
            self._order(qty=QTY_INCLUDE, name="flush_redis_watch")
            return
        ABA_ABA[0].wait()
        if ORDER_SEBAR_MS:
            gevent.sleep(random.uniform(0, ORDER_SEBAR_MS) / 1000)
        self._order(qty=QTY_INCLUDE, name="flush_redis")

    @tag("qty_include")
    @task
    def qty_include(self):
        self._order(qty=random.choice(QTY_POOL), name="qty_include")

    @tag("tanpa_limit")
    @task
    def tanpa_limit(self):
        # Akun sama order berulang tanpa check_limit_order: hanya quota yang boleh menolak
        kategori = self._order(qty=QTY_INCLUDE, name="tanpa_limit", akun=self.akun_tetap)
        if kategori in ("limit_user", "limit_trx", "limit_booking", "kunci"):
            STATS["limit_muncul_di_tanpa_limit"] += 1

    @tag("multi_ticket")
    @task
    def multi_ticket(self):
        t1 = CHANNEL_CONFIG[CHANNEL]["ticket_id"]
        tickets = [
            {"ticket_id": t1, "qty": random.choice([1, 2]) * QTY_INCLUDE},
            {"ticket_id": TICKET_ID_2, "qty": random.choice([1, 2]) * QTY_INCLUDE_2},
        ]
        self._order(qty=tickets[0]["qty"], name="multi_ticket", tickets=tickets)

    @tag("tier_rebutan")
    @task
    def tier_rebutan(self):
        # Tier berbeda dari produk yang sama memakai satu key quota: total keduanya <= SISA_QUOTA_AWAL
        baris = [{"ticket_id": CHANNEL_CONFIG[CHANNEL]["ticket_id"], "qty": QTY_TIER_1},
                 {"ticket_id": TICKET_ID_2, "qty": QTY_TIER_2}]
        tickets = random.choice([baris[:1], baris[1:], baris])
        self._order(qty=sum(t["qty"] for t in tickets), name="tier_rebutan", tickets=tickets)

    @tag("multi_ticket_sama")
    @task
    def multi_ticket_sama(self):
        t1 = CHANNEL_CONFIG[CHANNEL]["ticket_id"]
        tickets = [{"ticket_id": t1, "qty": QTY_INCLUDE}, {"ticket_id": t1, "qty": QTY_INCLUDE}]
        self._order(qty=2 * QTY_INCLUDE, name="multi_ticket_sama", tickets=tickets, ditolak_wajar={"validasi"})

    # ---------------- B. limit pending ----------------
    @tag("limit_booking")
    @task
    def limit_booking(self):
        self._order(qty=1, name="limit_booking", akun=self._akun(),
                    extra={"check_limit_order": "true"}, ditolak_wajar={"limit_booking", "kunci"})

    # ---------------- C. Order Limit ----------------
    @tag("order_limit", "limit_user")
    @task
    def order_limit(self):
        # qty sampai LIMIT_ORDER + 1 supaya max_trx_first_order dan max_trx_quota_order ikut teruji
        akun = self._akun()
        extra = {"check_limit_order": "true"}
        if NIK_PREFIX_VALID:
            extra["nik"] = akun["nik"]
        self._order(qty=random.randint(1, LIMIT_ORDER + 1), name="order_limit", akun=akun, extra=extra,
                    ditolak_wajar={"limit_user", "limit_booking", "kunci"})

    @tag("order_limit_paralel")
    @task
    def order_limit_paralel(self):
        # Semua user order sekali serentak; beberapa user memakai akun yang sama
        SEMUA_USER_SIAP.wait()
        self._order(qty=LIMIT_ORDER, name="order_limit_paralel", akun=self._akun(),
                    ditolak_wajar={"limit_user", "kunci"})
        raise StopUser()

    @tag("order_limit_tier")
    @task
    def order_limit_tier(self):
        # Dua baris tier produk sama. Separuh request total = LIMIT_ORDER (boleh lolos sekali per akun),
        # separuh total = LIMIT_ORDER + 1 (harus selalu ditolak)
        t1 = CHANNEL_CONFIG[CHANNEL]["ticket_id"]
        lewat = random.random() < 0.5
        total = LIMIT_ORDER + 1 if lewat else LIMIT_ORDER
        q1 = max(1, total // 2)
        tickets = [{"ticket_id": t1, "qty": q1}, {"ticket_id": TICKET_ID_2, "qty": total - q1}]
        if total - q1 <= 0:
            tickets = tickets[:1]
        kategori = self._order(qty=total, name="order_limit_tier", akun=self._akun(), tickets=tickets,
                               ditolak_wajar={"limit_user", "kunci"})
        if lewat and kategori == "sukses":
            STATS["tier_lewat_limit_lolos"] += 1

    @tag("promo_ktp_valid")
    @task
    def promo_ktp_valid(self):
        self._order(qty=1, name="promo_ktp_valid", akun=buat_akun(), extra={"nik": random_nik(NIK_PREFIX_VALID)},
                    ditolak_wajar={"limit_user", "kunci"})

    @tag("promo_ktp_invalid")
    @task
    def promo_ktp_invalid(self):
        kategori = self._order(qty=1, name="promo_ktp_invalid", akun=buat_akun(),
                               extra={"nik": random_nik(NIK_PREFIX_INVALID)}, ditolak_wajar={"nik"})
        if kategori == "sukses":
            STATS["nik_invalid_lolos"] += 1

    # ---------------- D. additional limit ----------------
    @tag("additional_transaction")
    @task
    def additional_transaction(self):
        self._order(qty=random.randint(1, LIMIT_ORDER), name="additional_transaction", akun=self._akun(),
                    ditolak_wajar={"limit_trx", "limit_user", "kunci"})

    @tag("additional_ktp")
    @task
    def additional_ktp(self):
        akun = self._akun()
        nik_beda = random.randint(1, 100) <= NIK_BEDA_PERSEN
        nik = random_nik(NIK_PREFIX_VALID or "32") if nik_beda else akun["nik"]
        sudah_order = akun["subjek"] in AKUN_NIK
        kategori = self._order(qty=random.randint(1, LIMIT_ORDER), name="additional_ktp", akun=akun,
                               extra={"nik": nik}, ditolak_wajar={"limit_user", "nik_lain", "kunci"})
        if kategori == "sukses" and sudah_order and AKUN_NIK.get(akun["subjek"]) != nik:
            STATS["nik_beda_lolos"] += 1

    # ---------------- inti request ----------------
    def _order(self, qty, name, akun=None, extra=None, ditolak_wajar=(), tickets=None):
        """Kirim order dan kembalikan kategori hasil.

        Penolakan quota selalu dianggap wajar. Penolakan lain hanya wajar jika disebut di
        ditolak_wajar; selain itu ditandai gagal di statistik Locust.
        """
        endpoint = CHANNEL_CONFIG[CHANNEL]["endpoint"]
        akun = akun or buat_akun()
        payload = build_payload(qty, akun=akun, extra=extra, tickets=tickets)
        with self.client.post(endpoint, json=payload, catch_response=True,
                              name=f"{endpoint} [{CHANNEL}:{name}]") as resp:
            if resp.status_code == 0:
                STATS["koneksi_gagal"] += 1
                resp.failure(f"Koneksi gagal: {resp.error}")
                return "koneksi"

            try:
                body = resp.json()
            except ValueError:
                STATS["error_lain"] += 1
                resp.failure(f"Bukan JSON, http={resp.status_code}, body={resp.text[:200]}")
                return "error"

            status = body.get("status")
            message_key = body.get("message_key")

            if status == 200 and body.get("order_id"):
                STATS["order_sukses"] += 1
                STATS["qty_sukses"] += qty
                ORDER_IDS.append(body["order_id"])
                subjek = akun["subjek"]
                AKUN_ORDER[subjek] = AKUN_ORDER.get(subjek, 0) + 1
                AKUN_QTY[subjek] = AKUN_QTY.get(subjek, 0) + qty
                if payload.get("nik"):
                    AKUN_NIK.setdefault(subjek, payload["nik"])
                    NIK_QTY[payload["nik"]] = NIK_QTY.get(payload["nik"], 0) + qty
                for t in payload["tickets"]:
                    QTY_PER_TICKET[t["ticket_id"]] = QTY_PER_TICKET.get(t["ticket_id"], 0) + t["qty"]
                if name in ("quota_over_request", "promo_ktp_invalid", "quota_penuh"):
                    resp.failure(f"{name} seharusnya ditolak tapi lolos: {body['order_id']}")
                else:
                    resp.success()
                return "sukses"

            kategori = klasifikasi(status, message_key, body.get("message"))
            if kategori == "quota":
                STATS["ditolak_quota"] += 1
                resp.success()
                return "quota"
            if kategori:
                STATS[f"ditolak_{kategori}"] += 1
                if kategori in ditolak_wajar:
                    resp.success()
                else:
                    resp.failure(f"Ditolak {message_key} di skenario {name}")
                return kategori

            STATS["error_lain"] += 1
            resp.failure(f"status={status} message_key={message_key} message={body.get('message') or body.get('desc')}")
            return "error"


# ===========================================================================
# E. Skenario callback engine (1 user, alur berurutan)
# ===========================================================================
def catat(skenario, nama, harapan, aktual, status=None):
    if status is None:
        status = "PASS" if harapan == aktual else "FAIL"
    HASIL.append((skenario, nama, harapan, aktual, status))
    print(f"[{skenario}] {status:6} {nama}: harapan={harapan} aktual={aktual}")


class CallbackUser(HttpUser):
    host = HOST
    wait_time = constant(1)

    def on_start(self):
        if PROXIES:
            self.client.proxies.update(PROXIES)
        self.order_bo = []
        self.qty_order = {}

    # ---------------- helper request ----------------
    def buat_order(self, skenario, qty, akun=None, extra=None, channel=None):
        """Buat order uji; kembalikan (order_id, body) atau (None, body) jika ditolak."""
        akun = akun or buat_akun()
        channel = channel or CHANNEL
        payload = build_payload(qty, akun=akun, extra=extra, channel=channel)
        if channel == "pwa":
            # Masa berlaku panjang: scheduler tidak boleh meng-EX-kan order di tengah skenario
            payload["expired_minutes"] = max(EXPIRED_MINUTES, 30)
        with self.client.post(CHANNEL_CONFIG[channel]["endpoint"], json=payload, catch_response=True,
                              name=f"order [{skenario}]") as resp:
            try:
                body = resp.json()
            except ValueError:
                resp.failure(f"Bukan JSON, http={resp.status_code}")
                return None, {}
            if body.get("status") == 200 and body.get("order_id"):
                resp.success()
                self.order_bo.append(body["order_id"])
                self.qty_order[body["order_id"]] = qty
                print(f"[{skenario}] order {body['order_id']} qty {qty} akun {akun['subjek']}")
                return body["order_id"], body
            # Penolakan bisa jadi yang diharapkan skenario; penilaian ada di catat()
            resp.success()
            return None, body

    def callback(self, order_id, status, label, payment_method=None, bank=None):
        """Kirim callback seperti DetikPayment; kembalikan body JSON (atau None)."""
        data = {"order_id": order_id, "status": status}
        if payment_method:
            data["payment_method"] = payment_method
        if bank:
            data["bank"] = bank
        # secret_id di query seperti verify_url asli; name dipakai agar URL tidak masuk statistik
        with self.client.post("/transaction/notif_detik_payment",
                              params={"order_id": order_id, "secret_id": NOTIF_SECRET_ID},
                              json=data, catch_response=True, name=f"callback {label}") as resp:
            try:
                body = resp.json()
            except ValueError:
                resp.failure(f"Bukan JSON, http={resp.status_code}")
                return None
            resp.success()
            return body

    def status_order(self, order_id):
        resp = self.client.get(f"/transaction/detail-transaction/{order_id}", name="status order")
        try:
            return (resp.json().get("data") or {}).get("payment_progress")
        except (ValueError, AttributeError):
            return None

    def tunggu_status(self, order_id, harapan, batas=None):
        """Polling status sampai sama dengan harapan atau batas detik habis."""
        status = None
        batas = batas or JEDA_ENGINE
        mulai = time.monotonic()
        while time.monotonic() - mulai < batas:
            status = self.status_order(order_id)
            if status == harapan:
                break
            gevent.sleep(2)
        return status

    def cek_quota(self, skenario, nama, harapan):
        if not redis_aktif():
            catat(skenario, nama, harapan, "cek manual: redis-cli GET " + QUOTA_KEY, "MANUAL")
            return
        catat(skenario, nama, harapan, baca_quota_redis())

    def quota_awal(self):
        nilai = baca_quota_redis()
        return SISA_QUOTA_AWAL if nilai is None else nilai

    def selesai(self, skenario):
        # Order yang masih BO digagalkan agar quota tidak tertahan sampai expired
        for order_id in self.order_bo:
            if self.status_order(order_id) == "BO":
                self.callback(order_id, "failure", "bersih-bersih")
                print(f"[{skenario}] order {order_id} masih BO, dikirim FL untuk melepas quota")
        self.environment.runner.quit()

    # ---------------- skenario ----------------
    @tag("n04_callback_dobel")
    @task
    def n04(self):
        sk = "N-04"
        awal = self.quota_awal()
        order_id, _ = self.buat_order(sk, 2)
        if order_id:
            self.cek_quota(sk, "quota setelah order BO qty 2", awal - 2)
            self.callback(order_id, "failure", "FL ke-1")
            catat(sk, "status setelah FL ke-1", "FL", self.tunggu_status(order_id, "FL"))
            self.callback(order_id, "failure", "FL ke-2")
            gevent.sleep(JEDA_SKIP)
            catat(sk, "status setelah FL ke-2", "FL", self.status_order(order_id))
            self.cek_quota(sk, "quota kembali sekali (+2, bukan +4)", awal)
        else:
            catat(sk, "buat order", "order_id", "ditolak")
        self.selesai(sk)

    @tag("n05_callback_bersamaan")
    @task
    def n05(self):
        sk = "N-05"
        awal = self.quota_awal()
        order_id, _ = self.buat_order(sk, 2)
        if order_id:
            self.cek_quota(sk, "quota setelah order BO qty 2", awal - 2)
            jobs = [gevent.spawn(self.callback, order_id, "failure", f"FL paralel {i + 1}")
                    for i in range(N05_PARALEL)]
            gevent.joinall(jobs)
            catat(sk, "status setelah FL paralel", "FL", self.tunggu_status(order_id, "FL"))
            gevent.sleep(JEDA_SKIP)
            self.cek_quota(sk, f"quota kembali sekali dari {N05_PARALEL} callback", awal)
            catat(sk, "log worker", "'changed by another process' atau 'skipped'", "cek manual", "MANUAL")
        else:
            catat(sk, "buat order", "order_id", "ditolak")
        self.selesai(sk)

    @tag("n06_status_final")
    @task
    def n06(self):
        sk = "N-06"
        awal = self.quota_awal()
        order_id, _ = self.buat_order(sk, 2)
        if order_id:
            self.callback(order_id, "failure", "FL")
            catat(sk, "status setelah FL", "FL", self.tunggu_status(order_id, "FL"))
            self.cek_quota(sk, "quota setelah FL", awal)
            self.callback(order_id, "success", "SC untuk order FL")
            gevent.sleep(JEDA_SKIP)
            catat(sk, "status tetap FL setelah callback SC", "FL", self.status_order(order_id))
            self.cek_quota(sk, "quota tidak berubah", awal)
            catat(sk, "email/e-ticket", "tidak terkirim", "cek manual", "MANUAL")
        else:
            catat(sk, "buat order", "order_id", "ditolak")
        self.selesai(sk)

    @tag("n07_bayar_sukses")
    @task
    def n07(self):
        sk = "N-07"
        awal = self.quota_awal()
        order_id, _ = self.buat_order(sk, 2)
        if order_id:
            self.cek_quota(sk, "quota setelah order BO qty 2", awal - 2)
            self.callback(order_id, "success", "SC")
            catat(sk, "status setelah callback sukses", "SC", self.tunggu_status(order_id, "SC"))
            self.cek_quota(sk, "quota tetap (tidak kembali)", awal - 2)
            print(f"[{sk}] order {order_id} SC menahan quota 2; lepas manual di staging jika perlu")
        else:
            catat(sk, "buat order", "order_id", "ditolak")
        self.selesai(sk)

    @tag("n08_pending_ulang")
    @task
    def n08(self):
        sk = "N-08"
        awal = self.quota_awal()
        order_id, _ = self.buat_order(sk, 2)
        if order_id:
            self.callback(order_id, "pending", "BO ke-1", payment_method="VA", bank="BCA")
            gevent.sleep(JEDA_SKIP)
            catat(sk, "status setelah BO ke-1", "BO", self.status_order(order_id))
            self.cek_quota(sk, "quota setelah BO ke-1", awal - 2)
            self.callback(order_id, "pending", "BO ke-2", payment_method="VA", bank="BCA")
            gevent.sleep(JEDA_SKIP)
            catat(sk, "status setelah BO ke-2", "BO", self.status_order(order_id))
            self.cek_quota(sk, "quota tetap setelah BO ke-2", awal - 2)
        else:
            catat(sk, "buat order", "order_id", "ditolak")
        self.selesai(sk)

    @tag("n09_redis_tidak_sinkron")
    @task
    def n09(self):
        sk = "N-09"
        qty_hold = SISA_QUOTA_AWAL - 2
        hold_id, _ = self.buat_order(sk, qty_hold)
        order_id, _ = self.buat_order(sk, 2) if hold_id else (None, None)
        if order_id:
            self.cek_quota(sk, "quota setelah hold + target", 0)
            if REDIS_AKSES and REDIS_AKSES[0].set_nilai(N09_REDIS_SALAH):
                print(f"[{sk}] SET {QUOTA_KEY} {N09_REDIS_SALAH}")
            else:
                print(f"\n>>> [{sk}] Jalankan di redis-cli staging dalam {JEDA_MANUAL} detik:\n"
                      f">>>   SET {QUOTA_KEY} {N09_REDIS_SALAH}\n")
                gevent.sleep(JEDA_MANUAL)
            self.cek_quota(sk, "SET sudah dijalankan", N09_REDIS_SALAH)
            self.callback(order_id, "failure", "FL target")
            catat(sk, "status target setelah FL", "FL", self.tunggu_status(order_id, "FL"))
            gevent.sleep(2)
            self.cek_quota(sk, f"quota dibatasi kapasitas (bukan {N09_REDIS_SALAH + 2})", SISA_QUOTA_AWAL - qty_hold)
        else:
            catat(sk, "buat order hold + target", "order_id", "ditolak")
        self.selesai(sk)

    @tag("n10_order_tidak_ada")
    @task
    def n10(self):
        sk = "N-10"
        awal = self.quota_awal()
        order_id = "TIDAK-ADA-" + uuid.uuid4().hex[:8].upper()
        body = self.callback(order_id, "failure", "order tidak ada") or {}
        catat(sk, "callback ditolak API", "Order Not Found", body.get("message"))
        gevent.sleep(JEDA_SKIP)
        self.cek_quota(sk, "quota tidak berubah", awal)
        self.selesai(sk)

    @tag("n11_expired")
    @task
    def n11(self):
        # Order dibiarkan tanpa callback sampai scheduling_status engine meng-EX-kan (expire_date engine)
        sk = "N-11"
        awal = self.quota_awal()
        order_id, _ = self.buat_order(sk, 2)
        if order_id:
            self.cek_quota(sk, "quota setelah order BO qty 2", awal - 2)
            status = self.tunggu_status(order_id, "EX", batas=JEDA_EXPIRE)
            catat(sk, f"status EX dalam {JEDA_EXPIRE} detik", "EX", status)
            gevent.sleep(2)
            self.cek_quota(sk, "quota kembali sekali", awal if status == "EX" else awal - 2)
        else:
            catat(sk, "buat order", "order_id", "ditolak")
        self.selesai(sk)

    @tag("n12_limit_kembali")
    @task
    def n12(self):
        # Tiket dengan product_limit = LIMIT_ORDER. Jatah akun habis, order pertama di-FL, jatah kembali.
        sk = "N-12"
        akun = buat_akun()
        pertama, _ = self.buat_order(sk, LIMIT_ORDER, akun=akun)
        if not pertama:
            catat(sk, "order pertama qty LIMIT_ORDER", "order_id", "ditolak")
            self.selesai(sk)
            return
        _, body = self.buat_order(sk, 1, akun=akun)
        catat(sk, "order ke-2 ditolak limit akun", True, body.get("message_key") in KEY_LIMIT_USER,
              None)
        self.callback(pertama, "failure", "FL order pertama")
        catat(sk, "status order pertama", "FL", self.tunggu_status(pertama, "FL"))
        ketiga, body = self.buat_order(sk, LIMIT_ORDER, akun=akun)
        catat(sk, "order setelah FL lolos (jatah kembali)", True, bool(ketiga))
        if not ketiga:
            print(f"[{sk}] ditolak {body.get('message_key')}")
        self.selesai(sk)

    @tag("n13_pending_kembali")
    @task
    def n13(self):
        # Tiket tanpa limit. LIMIT_PENDING order BO, order berikutnya error_max_order, FL satu, slot kembali.
        sk = "N-13"
        akun = buat_akun()
        extra = {"check_limit_order": "true"}
        dibuat = []
        for _ in range(LIMIT_PENDING):
            order_id, _ = self.buat_order(sk, 1, akun=akun, extra=extra)
            if order_id:
                dibuat.append(order_id)
        catat(sk, f"{LIMIT_PENDING} order BO pertama lolos", LIMIT_PENDING, len(dibuat))
        _, body = self.buat_order(sk, 1, akun=akun, extra=extra)
        catat(sk, "order berikutnya ditolak", "error_max_order", body.get("message_key"))
        if dibuat:
            self.callback(dibuat[0], "failure", "FL satu order")
            catat(sk, "status order yang di-FL", "FL", self.tunggu_status(dibuat[0], "FL"))
            baru, body = self.buat_order(sk, 1, akun=akun, extra=extra)
            catat(sk, "order setelah FL lolos (slot kembali)", True, bool(baru))
        self.selesai(sk)

    @tag("n14_rebuild_lalu_gagal")
    @task
    def n14(self):
        # Key quota dihapus setelah order A tersimpan, dibangun ulang dari DB oleh order B, lalu A di-FL.
        # Pengembalian harus tepat: Redis = sisa awal - qty B (bukan lebih).
        sk = "N-14"
        awal = self.quota_awal()
        order_a, _ = self.buat_order(sk, 2)
        if not order_a:
            catat(sk, "buat order A", "order_id", "ditolak")
            self.selesai(sk)
            return
        REDIS_AKSES[0].hapus(None, None, nama="DEL quota [n14]")
        catat(sk, "key terhapus", None, baca_quota_redis())
        order_b, _ = self.buat_order(sk, 1)
        catat(sk, "key dibangun ulang dari DB lalu dipotong B", awal - 3, baca_quota_redis())
        self.callback(order_a, "failure", "FL order A")
        catat(sk, "status A", "FL", self.tunggu_status(order_a, "FL"))
        gevent.sleep(2)
        self.cek_quota(sk, "quota = sisa awal - qty B", awal - 1 if order_b else awal)
        self.selesai(sk)


# ===========================================================================
# F. Skenario perubahan status lewat API (1 user, alur berurutan)
# ===========================================================================
class StatusUser(CallbackUser):
    """Order diubah statusnya lewat endpoint API, bukan callback engine. Quota dilepas sebelum API menjawab."""

    # ---------------- helper ----------------
    def ubah_status(self, order_ids, status, reopen=False):
        """Kirim perubahan status; kembalikan kode bisnis (200, 404, 409, ...)."""
        ids = order_ids if isinstance(order_ids, str) else ",".join(order_ids)
        path = "/transaction/update/status" if reopen else "/transaction/order/status/update"
        data = {"order_id": ids} if reopen else {"order_id": ids, "status": status}
        headers = {"X-Internal-Secret": INTERNAL_SECRET} if INTERNAL_SECRET else {}
        with self.client.post(path, json=data, headers=headers, catch_response=True,
                              name="status reopen" if reopen else f"status {status}") as resp:
            # 404 dan 409 adalah penolakan yang dinilai skenario
            if resp.status_code in (200, 404, 409):
                resp.success()
            elif resp.status_code == 401:
                resp.failure("INTERNAL_SECRET kosong atau salah")
            else:
                resp.failure(f"http={resp.status_code} body={resp.text[:150]}")
            return resp.status_code

    def order_uji(self, sk, paket=1, channel=None):
        # detikpayment kosong: skenario status tidak perlu transaksi di DetikPayment
        order_id, body = self.buat_order(sk, paket * QTY_INCLUDE, extra={"detikpayment": ""}, channel=channel)
        self.penolakan = body
        return order_id

    def wajib_order(self, sk, paket=1):
        order_id = self.order_uji(sk, paket)
        if not order_id:
            raise RuntimeError(f"order {paket} paket ditolak: {self.penolakan.get('message_key')} "
                               f"{self.penolakan.get('message')}")
        return order_id

    def ditolak_quota(self):
        b = self.penolakan
        return klasifikasi(b.get("status"), b.get("message_key"), b.get("message")) == "quota"

    def serentak(self, *panggilan):
        """Jalankan (fungsi, argumen...) bersamaan dan kembalikan hasilnya sesuai urutan."""
        jobs = [gevent.spawn(f, *a) for f, *a in panggilan]
        gevent.joinall(jobs, raise_error=True)
        return [j.value for j in jobs]

    def batas_quota(self, sk, nama, harapan):
        """Lebih dari harapan = overquota (FAIL). Kurang = quota tertahan, ditandai MANUAL."""
        nilai = baca_quota_redis()
        kurang = nilai is not None and 0 <= nilai < harapan
        catat(sk, nama, harapan, nilai, "MANUAL" if kurang else None)

    def sisakan(self, sk, paket):
        """Habiskan quota dengan order nyata sampai tersisa sekian paket."""
        ukuran = None
        while True:
            lebih = baca_quota_redis() // QTY_INCLUDE - paket
            if lebih <= 0:
                break
            ukuran = min(ukuran or lebih, lebih)
            if self.order_uji(sk, ukuran):
                continue
            # Tier bisa membatasi max_qty per order
            if not str(self.penolakan.get("message_key") or "").startswith("error_qty_") or ukuran == 1:
                raise RuntimeError(f"quota tidak bisa dihabiskan: {self.penolakan.get('message')}")
            ukuran = max(1, ukuran // 2)
        catat(sk, f"persiapan: sisa {paket} paket", paket, baca_quota_redis() // QTY_INCLUDE)

    def mulai(self, sk):
        """Bangun ulang key dari DB supaya sisa awal selalu benar, lalu kembalikan sisanya."""
        REDIS_AKSES[0].hapus(None, None, nama="DEL quota [status]")
        order_id = self.wajib_order(sk)
        if self.ubah_status(order_id, "EX") != 200:
            raise RuntimeError("status tidak bisa diubah: cek INTERNAL_SECRET (ORDER_STATUS_SECRET di API)")
        awal = baca_quota_redis()
        if awal is None:
            raise RuntimeError(f"key {QUOTA_KEY} tidak terbentuk: cek PRODUCT_ID/PRODUCT_TYPE/REDIS_PREFIX")
        if awal < 4 * QTY_INCLUDE:
            raise RuntimeError(f"sisa quota {awal}, butuh minimal {4 * QTY_INCLUDE}")
        return awal

    def bersihkan(self, sk, awal):
        """Lepas semua order uji satu per satu; quota harus kembali persis ke sisa awal."""
        for order_id in self.order_bo:
            if self.status_order(order_id) in STATUS_PEGANG:
                self.ubah_status(order_id, "EX")
        self.order_bo = []
        if awal is not None:
            self.batas_quota(sk, "quota setelah semua order uji dilepas", awal)

    @tag("semua_status", "s13_antar_channel", *SKENARIO_STATUS)
    @task
    def jalankan(self):
        aktif = next(iter(AKTIF_TAGS))
        if aktif == "semua_status":
            daftar = list(SKENARIO_STATUS.values())
        else:
            daftar = [SKENARIO_STATUS.get(aktif, "s13")]
        for nama in daftar:
            sk, awal = nama.upper(), None
            try:
                awal = self.mulai(sk)
                getattr(self, nama)(sk, awal)
            except Exception as e:  # satu skenario gagal tidak boleh menghentikan yang lain
                catat(sk, "skenario berjalan sampai selesai", "ya", f"{type(e).__name__}: {e}", "FAIL")
            finally:
                self.bersihkan(sk, awal)
        self.environment.runner.quit()

    # ---------------- skenario ----------------
    def s01(self, sk, awal):
        semua = STATUS_PEGANG + STATUS_LEPAS
        for dari in semua:
            for ke in semua:
                order_id = self.wajib_order(sk)
                if dari != "BO":
                    self.ubah_status(order_id, dari)
                kode = self.ubah_status(order_id, ke)
                sisa = awal - QTY_INCLUDE if ke in STATUS_PEGANG else awal
                catat(sk, f"{dari} -> {ke}: (kode, status, quota)", (200, ke, sisa),
                      (kode, self.status_order(order_id), baca_quota_redis()))
                self.ubah_status(order_id, "EX")

    def s02(self, sk, awal):
        for asal in STATUS_PEGANG:
            order_id = self.wajib_order(sk, 2)
            if asal != "BO":
                self.ubah_status(order_id, asal)
            self.serentak(*[(self.ubah_status, order_id, STATUS_LEPAS[i % 2]) for i in range(S_PARALEL)])
            catat(sk, f"{asal}: order lepas", True, self.status_order(order_id) in STATUS_LEPAS)
            self.batas_quota(sk, f"{asal}: quota kembali sekali dari {S_PARALEL} request", awal)
        if REDIS_MODE != "langsung":
            catat(sk, "pengembalian ganda saat ada checkout berjalan", "REDIS_MODE=langsung", REDIS_MODE, "MANUAL")
            return
        # Batas sisa DB menutupi pengembalian ganda. Redis dibuat 2 paket lebih kecil, seperti saat ada checkout
        # yang sudah memotong quota tetapi belum tersimpan, supaya pengembalian kedua terlihat.
        order_id = self.wajib_order(sk)
        REDIS_AKSES[0].set_nilai(awal - 3 * QTY_INCLUDE)
        self.serentak(*[(self.ubah_status, order_id, STATUS_LEPAS[i % 2]) for i in range(S_PARALEL)])
        self.ubah_status(order_id, "FL")
        self.cek_quota(sk, "checkout berjalan 2 paket: quota kembali sekali", awal - 2 * QTY_INCLUDE)
        REDIS_AKSES[0].set_nilai(awal)

    def s03(self, sk, awal):
        order_id = self.wajib_order(sk, 2)
        self.serentak(*[(self.ubah_status, order_id, ("SC", "EX")[i % 2]) for i in range(S_PARALEL)])
        status = self.status_order(order_id)
        self.batas_quota(sk, f"quota sesuai status akhir {status}",
                         awal - 2 * QTY_INCLUDE if status in STATUS_PEGANG else awal)

    def s04(self, sk, awal):
        ids = [self.wajib_order(sk) for _ in range(3)]
        self.cek_quota(sk, "quota setelah 3 order", awal - 3 * QTY_INCLUDE)
        kode = self.ubah_status(ids + ids[:1] + ["TIDAK-ADA-" + uuid.uuid4().hex[:8]], "EX")
        catat(sk, "bulk EX diterima", 200, kode)
        self.cek_quota(sk, "tiap order kembali sekali", awal)
        self.ubah_status(ids, "FL")
        self.cek_quota(sk, "bulk FL untuk order EX tidak menambah quota", awal)

    def s05(self, sk, awal):
        for status in STATUS_LEPAS:
            order_id = self.wajib_order(sk)
            self.ubah_status(order_id, status)
            catat(sk, f"reopen dari {status}", 200, self.ubah_status(order_id, "BO", reopen=True))
            self.cek_quota(sk, "reopen memotong quota lagi", awal - QTY_INCLUDE)
            catat(sk, "reopen kedua ditolak", 404, self.ubah_status(order_id, "BO", reopen=True))
            self.cek_quota(sk, "reopen kedua tidak memotong", awal - QTY_INCLUDE)
            self.ubah_status(order_id, "EX")
            self.cek_quota(sk, "order hasil reopen dilepas sekali", awal)
        order_id = self.wajib_order(sk)
        self.ubah_status(order_id, "EX")
        kode = self.serentak(*[(self.ubah_status, order_id, "BO", True) for _ in range(S_PARALEL)])
        catat(sk, "reopen paralel order yang sama: jumlah diterima", 1, kode.count(200))
        self.batas_quota(sk, "reopen paralel memotong sekali", awal - QTY_INCLUDE)

    def s06(self, sk, awal):
        for dari in STATUS_LEPAS:
            order_id = self.wajib_order(sk)
            self.ubah_status(order_id, dari)
            self.sisakan(sk, 0)
            catat(sk, f"{dari} -> BO lewat endpoint reopen", 409, self.ubah_status(order_id, "BO", reopen=True))
            for ke in STATUS_PEGANG:
                catat(sk, f"{dari} -> {ke} saat quota habis", 409, self.ubah_status(order_id, ke))
            catat(sk, "status tidak berubah", dari, self.status_order(order_id))
            self.cek_quota(sk, "quota tidak negatif dan tidak bertambah", awal % QTY_INCLUDE)
            catat(sk, "order baru ditolak quota", (True, True), (not self.order_uji(sk), self.ditolak_quota()))
            for lain in self.order_bo:
                self.ubah_status(lain, "EX")

    def s07(self, sk, awal):
        ids = []
        for _ in range(S_PARALEL):
            ids.append(self.wajib_order(sk))
            self.ubah_status(ids[-1], "EX")
        self.sisakan(sk, 1)
        kode = self.serentak(*[(self.ubah_status, i, "BO", n % 2 == 0) for n, i in enumerate(ids)])
        catat(sk, f"reopen diterima dari {S_PARALEL} order", 1, kode.count(200))
        catat(sk, "order yang hidup", 1, sum(self.status_order(i) in STATUS_PEGANG for i in ids))
        self.cek_quota(sk, "quota habis, tidak negatif", awal % QTY_INCLUDE)

    def s08(self, sk, awal):
        ids = [self.wajib_order(sk) for _ in range(2)]
        self.ubah_status(ids, "EX")
        self.sisakan(sk, 1)
        catat(sk, "bulk reopen 2 paket saat sisa 1", 409, self.ubah_status(ids, "BO"))
        catat(sk, "semua order tetap EX", ["EX", "EX"], [self.status_order(i) for i in ids])
        self.cek_quota(sk, "quota yang sempat dipotong kembali", QTY_INCLUDE + awal % QTY_INCLUDE)

    def s09(self, sk, awal):
        order_id = self.wajib_order(sk, 2)
        self.ubah_status(order_id, "EX")
        self.sisakan(sk, 1)
        sisa = QTY_INCLUDE + awal % QTY_INCLUDE
        catat(sk, "reopen 2 paket saat sisa 1", 409, self.ubah_status(order_id, "BO", reopen=True))
        catat(sk, "order baru 2 paket ditolak quota", (True, True), (not self.order_uji(sk, 2), self.ditolak_quota()))
        self.cek_quota(sk, "quota tidak berubah", sisa)
        catat(sk, "order 1 paket lolos", True, bool(self.order_uji(sk, 1)))
        self.cek_quota(sk, "quota habis", sisa - QTY_INCLUDE)

    def s10(self, sk, awal):
        if REDIS_MODE != "langsung":
            catat(sk, "SET key quota", "REDIS_MODE=langsung", REDIS_MODE, "MANUAL")
            return
        for status in STATUS_LEPAS:
            order_id = self.wajib_order(sk, 2)
            REDIS_AKSES[0].set_nilai(awal)
            self.ubah_status(order_id, status)
            self.cek_quota(sk, f"{status}: Redis terlalu besar tidak ditambah lagi", awal)
        order_id = self.wajib_order(sk, 2)
        REDIS_AKSES[0].set_nilai(0)
        self.ubah_status(order_id, "EX")
        self.cek_quota(sk, "Redis terlalu kecil hanya ditambah qty order", 2 * QTY_INCLUDE)
        REDIS_AKSES[0].set_nilai(awal)

    def s11(self, sk, awal):
        order_id = self.wajib_order(sk, 2)
        REDIS_AKSES[0].hapus(None, None, nama="DEL quota [s11]")
        self.ubah_status(order_id, "EX")
        catat(sk, "EX tidak membuat key quota baru", None, baca_quota_redis())
        ids = self.serentak(*[(self.order_uji, sk) for _ in range(S_PARALEL)])
        sukses = sum(bool(i) for i in ids)
        catat(sk, f"order serentak saat key kosong: sukses dari {S_PARALEL}",
              min(S_PARALEL, awal // QTY_INCLUDE), sukses)
        self.cek_quota(sk, "key dibangun dari DB lalu dipotong", awal - sukses * QTY_INCLUDE)

    def s12(self, sk, awal):
        """Pembeli berebut sisa quota sementara order lain dibayar, dilepas, dan dihidupkan lagi."""
        self.sisakan(sk, min(S_PARALEL // 2, awal // QTY_INCLUDE))
        for ronde in range(1, 4):
            ids = list(self.order_bo)
            random.shuffle(ids)
            aksi = [(self.order_uji, sk) for _ in range(S_PARALEL)]
            for i, order_id in enumerate(ids[:S_PARALEL]):
                aksi.append((self.ubah_status, order_id, ("EX", "FL", "SC", "BO")[i % 4]))
                aksi.append((self.ubah_status, order_id, "BO", True))
            random.shuffle(aksi)
            self.serentak(*aksi)
            hidup = sum(self.qty_order[i] for i in self.order_bo if self.status_order(i) in STATUS_PEGANG)
            catat(sk, f"ronde {ronde}: qty order hidup {hidup} <= sisa awal {awal}", True, hidup <= awal)
            self.batas_quota(sk, f"ronde {ronde}: Redis = sisa awal - order hidup", awal - hidup)

    def s13(self, sk, awal):
        for channel, ticket_id in TICKET_ID_LAIN.items():
            CHANNEL_CONFIG[channel]["ticket_id"] = ticket_id
            sendiri = self.wajib_order(sk)
            lain = self.order_uji(sk, channel=channel)
            catat(sk, f"order {channel} terbentuk", True, bool(lain))
            self.cek_quota(sk, f"order {channel} tidak memotong quota {CHANNEL}", awal - QTY_INCLUDE)
            if lain:
                self.ubah_status([sendiri, lain], "EX")
                self.cek_quota(sk, f"bulk EX {CHANNEL} + {channel} hanya mengembalikan milik {CHANNEL}", awal)


@events.quitting.add_listener
def _ringkasan(environment, **kwargs):
    if AKTIF_TAGS & (TAG_CALLBACK | TAG_STATUS):
        _ringkasan_callback(environment)
    else:
        _ringkasan_order(environment)


def _ringkasan_callback(environment):
    gagal = [h for h in HASIL if h[4] == "FAIL"]
    print("\n=== RINGKASAN CALLBACK / STATUS TEST ===")
    print(f"Tag / channel / tiket : {sorted(AKTIF_TAGS)} / {CHANNEL} / {CHANNEL_CONFIG[CHANNEL]['ticket_id']}")
    if not HASIL:
        print("HASIL                 : tidak ada pengecekan (order gagal dibuat? lihat log di atas)")
        environment.process_exit_code = 1
    elif gagal:
        print(f"HASIL                 : FAIL ({len(gagal)} pengecekan)")
        environment.process_exit_code = 1
    else:
        manual = sum(1 for h in HASIL if h[4] == "MANUAL")
        print(f"HASIL                 : tidak ada FAIL otomatis; {manual} pengecekan MANUAL")
    # FAIL dan MANUAL lebih dulu: UI TestForge hanya menampilkan 80 baris pertama ringkasan
    for skenario, nama, harapan, aktual, status in sorted(HASIL, key=lambda h: ("FAIL", "MANUAL", "PASS").index(h[4])):
        print(f"  {status:6} [{skenario}] {nama}: harapan={harapan} aktual={aktual}")


def _ringkasan_order(environment):
    pelanggaran = []
    catatan = []
    if STATS["qty_sukses"] > SISA_QUOTA_AWAL:
        pelanggaran.append(f"oversell: qty sukses {STATS['qty_sukses']} > sisa awal {SISA_QUOTA_AWAL}")
    for kunci, pesan in (("over_request_lolos", "over request lolos"),
                         ("nik_invalid_lolos", "NIK di luar regional lolos"),
                         ("limit_muncul_di_tanpa_limit", "limit tetap aktif di skenario tanpa_limit"),
                         ("tier_lewat_limit_lolos", "order 2 baris tier dengan total > LIMIT_ORDER lolos"),
                         ("nik_beda_lolos", "akun yang sudah order memakai NIK lain dan lolos"),
                         ("quota_penuh_lolos", "order lolos saat quota sudah 0")):
        if STATS[kunci]:
            pelanggaran.append(f"{pesan} {STATS[kunci]}x")

    if AKTIF_TAGS & TAG_HARUS_DITOLAK and not STATS["ditolak_quota"]:
        pelanggaran.append("tidak ada penolakan quota: hasil tidak bisa dinilai (cek 'Ditolak aturan qty', "
                           "max_qty tiket harus lebih besar dari sisa quota)")
    if AKTIF_TAGS <= {"quota_rebutan", "quota_qty_acak", "qty_include", "tier_rebutan", "n03_bersamaan"} \
            and not STATS["ditolak_quota"]:
        catatan.append("quota belum habis selama run: overquota belum teruji. Tambah user/durasi atau kecilkan quota")

    tanpa_sukses_wajar = {"promo_ktp_invalid", "quota_over_request", "n02_overquota", "multi_ticket_sama", "quota_penuh"}
    if STATS["order_sukses"] == 0 and not AKTIF_TAGS <= tanpa_sukses_wajar:
        pelanggaran.append("tidak ada order sukses: cek TICKET_ID, sisa quota, NIK_PREFIX_VALID, "
                           "atau 'Error lain' (hasil skenario tidak bisa dinilai)")

    if "multi_ticket" in AKTIF_TAGS and QTY_PER_TICKET.get(TICKET_ID_2, 0) > SISA_QUOTA_AWAL_2:
        pelanggaran.append(f"oversell tiket kedua: qty sukses {QTY_PER_TICKET[TICKET_ID_2]} > sisa awal {SISA_QUOTA_AWAL_2}")

    max_qty_akun = max(AKUN_QTY.values(), default=0)
    max_order_akun = max(AKUN_ORDER.values(), default=0)
    max_qty_nik = max(NIK_QTY.values(), default=0)
    if AKTIF_TAGS & {"order_limit", "limit_user", "order_limit_paralel", "order_limit_tier"} and max_qty_akun > LIMIT_ORDER:
        pelanggaran.append(f"Order Limit bocor: qty sukses per akun sampai {max_qty_akun} > LIMIT_ORDER {LIMIT_ORDER}")
    if "additional_transaction" in AKTIF_TAGS and max_order_akun > 1:
        pelanggaran.append(f"additional_limit transaction bocor: order sukses per akun sampai {max_order_akun} > 1")
    if "additional_ktp" in AKTIF_TAGS and max_qty_nik > LIMIT_ORDER:
        pelanggaran.append(f"additional_limit ktp bocor: qty sukses per NIK sampai {max_qty_nik} > LIMIT_ORDER {LIMIT_ORDER}")
    if AKTIF_TAGS & {"limit_booking", "order_limit"} and max_order_akun > LIMIT_PENDING:
        pelanggaran.append(f"limit pending bocor: order BO per akun sampai {max_order_akun} > LIMIT_PENDING {LIMIT_PENDING}")
    if "order_limit_paralel" in AKTIF_TAGS and not STATS["ditolak_kunci"] and not STATS["ditolak_limit_user"]:
        catatan.append("order_limit_paralel: tidak ada penolakan kunci/limit; tambah user atau kecilkan AKUN_POOL_SIZE")

    akhir = FLUSH_STATS["key_akhir"]
    if REDIS_AKSES and akhir is not None:
        harapan = max(0, SISA_QUOTA_AWAL - STATS["qty_sukses"])
        if akhir < 0:
            pelanggaran.append(f"Redis negatif di akhir run: {akhir}")
        if "flush_redis" in AKTIF_TAGS:
            if akhir > harapan:
                pelanggaran.append(f"Redis akhir {akhir} > seharusnya {harapan}: key dibangun ulang tanpa "
                                   "menghitung order in-flight (quota bocor)")
        elif "multi_ticket" not in AKTIF_TAGS:
            if akhir > harapan:
                pelanggaran.append(f"quota bocor: Redis akhir {akhir} > sisa awal - qty sukses {harapan} "
                                   "(rollback order yang ditolak mengembalikan lebih dari yang dipotong)")
            elif akhir < harapan:
                catatan.append(f"Redis akhir {akhir} < {harapan}: quota tertahan (order in-flight saat stop, "
                               "atau rollback tidak mengembalikan). Undersell, bukan overquota; cek ulang setelah 1 menit")

    if "flush_redis" in AKTIF_TAGS:
        if FLUSH_STATS["flush_terkirim"] == 0:
            pelanggaran.append("tidak ada DEL yang berhasil: cek koneksi Redis / INTERNAL_SECRET (hasil tidak bisa dinilai)")
        if REDIS_MODE == "langsung" and FLUSH_STATS["flush_terkirim"] and not FLUSH_STATS["del_kena_key"]:
            pelanggaran.append("semua DEL mengenai key kosong: cek QUOTA_KEY/PRODUCT_TYPE/REDIS_DB")

    print("\n=== RINGKASAN TEST ===")
    print(f"Tags                    : {sorted(AKTIF_TAGS)}")
    print(f"Channel / ticket        : {CHANNEL} / {CHANNEL_CONFIG[CHANNEL]['ticket_id']}")
    print(f"Sisa quota awal         : {SISA_QUOTA_AWAL}")
    print(f"Order sukses            : {STATS['order_sukses']}")
    print(f"Total qty sukses (tiket): {STATS['qty_sukses']}")
    print(f"Ditolak quota           : {STATS['ditolak_quota']}")
    print(f"Ditolak Order Limit     : {STATS['ditolak_limit_user']}")
    print(f"Ditolak limit transaksi : {STATS['ditolak_limit_trx']}")
    print(f"Ditolak limit pending   : {STATS['ditolak_limit_booking']}")
    print(f"Ditolak kunci akun      : {STATS['ditolak_kunci']}")
    print(f"Ditolak NIK regional    : {STATS['ditolak_nik']}")
    print(f"Ditolak NIK beda/dipakai: {STATS['ditolak_nik_lain']}")
    print(f"Ditolak validasi (422)  : {STATS['ditolak_validasi']}")
    print(f"Ditolak aturan qty      : {STATS['ditolak_qty']}")
    print(f"Error lain              : {STATS['error_lain']}")
    print(f"Koneksi gagal/timeout   : {STATS['koneksi_gagal']}")
    if AKUN_QTY:
        print(f"Akun berbeda (sukses)   : {len(AKUN_QTY)}, max qty/akun {max_qty_akun}, max order/akun {max_order_akun}"
              + (f", max qty/NIK {max_qty_nik}" if NIK_QTY else ""))
    print(f"Redis sisa quota seharusnya: {SISA_QUOTA_AWAL - STATS['qty_sukses']} (satuan tiket)")
    if REDIS_AKSES:
        print(f"Redis sebelum / akhir   : {FLUSH_STATS['key_ada_sebelum']} / {FLUSH_STATS['key_akhir']} "
              f"({REDIS_MODE} {REDIS_AKSES[0].label()})")
    if "multi_ticket" in AKTIF_TAGS:
        t1 = CHANNEL_CONFIG[CHANNEL]["ticket_id"]
        print(f"Tiket 1 ({t1}) qty sukses : {QTY_PER_TICKET.get(t1, 0)}, Redis seharusnya {SISA_QUOTA_AWAL - QTY_PER_TICKET.get(t1, 0)}")
        print(f"Tiket 2 ({TICKET_ID_2}) qty sukses : {QTY_PER_TICKET.get(TICKET_ID_2, 0)}, Redis seharusnya {SISA_QUOTA_AWAL_2 - QTY_PER_TICKET.get(TICKET_ID_2, 0)}")
    if "flush_redis" in AKTIF_TAGS:
        if FLUSH_STRATEGY == "watch":
            print(f"DEL setelah potong quota: {FLUSH_STATS['del_setelah_potong']}x, "
                  f"key dibangun ulang dari DB {FLUSH_STATS['key_dibangun_ulang']}x, poll gagal {FLUSH_STATS['poll_gagal']}x")
            if STATS["qty_sukses"] > SISA_QUOTA_AWAL:
                print("Kesimpulan watch        : OVERQUOTA TERBUKTI. Key yang dibangun ulang dari DB tidak "
                      "menghitung order yang sudah memotong quota tapi belum tersimpan (varian 1, belum ditutup).")
        else:
            print(f"Ronde serentak          : {FLUSH_STATS['ronde']} (offset DEL {FLUSH_OFFSETS_MS} ms, "
                  f"sebaran order 0..{ORDER_SEBAR_MS} ms)")
        print(f"DEL terkirim / gagal    : {FLUSH_STATS['flush_terkirim']} / {FLUSH_STATS['flush_gagal']}"
              + (f", menghapus key yang ada {FLUSH_STATS['del_kena_key']}x" if REDIS_MODE == "langsung" else ""))
    if "multi_ticket_sama" in AKTIF_TAGS and STATS["order_sukses"]:
        print("Catatan multi_ticket_sama: tiap order sukses memotong quota 2 tetapi DB bisa hanya mencatat 1 baris. "
              "Bandingkan Redis dengan SUM qty di DB.")
    for c in catatan:
        print(f"Catatan                 : {c}")
    print("Contoh order_id sukses  :", ", ".join(ORDER_IDS[:10]))
    if pelanggaran:
        print("HASIL                   : FAIL")
        for p in pelanggaran:
            print(f"  - {p}")
        environment.process_exit_code = 1
    else:
        print("HASIL                   : tidak ada pelanggaran")
