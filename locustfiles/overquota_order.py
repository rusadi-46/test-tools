"""
Locust - Pengujian OVERQUOTA dan LIMIT ORDER lewat endpoint stresstest
======================================================================
File lama (POST /order, flow asli dengan B2C + payment) dibackup ke
locustfile_backup_20261204.py. Skenario di file ini dipetakan ke ID pada sheet
"Skenario Test" di TEST_SCRIPT_OVERQUOTA.xlsx.

Endpoint yang diuji (tidak memanggil B2C):
  - pwa    : POST /order/stresstest          (StresstestController@storeStresstest)
             tetap membuat transaksi ke DetikPayment (detikpayment=true) dengan
             expired_time singkat lewat expired_minutes (default 3, rentang 2-60).
             Satu-satunya endpoint stresstest yang menjalankan promo KTP, limit
             order per user (product.limit/time_limit) dan limit booking pending.
  - sukha  : POST /order/client/stresstest   (OrderChannelController@stresstest, channel=sukha)
  - msmile : POST /order/client/stresstest   (OrderChannelController@stresstest, channel=msmile)
             sukha/msmile memakai VA dummy dan TIDAK menjalankan limit apa pun.

Semua request mengirim transaction_type=redis. Tanpa field ini API TIDAK memotong
quota sama sekali sehingga test tidak bermakna.

Satuan quota = jumlah TIKET (qty), bukan jumlah orang (qty x ticket_qty_include).

DAFTAR SKENARIO (pilih dengan --tags, SATU tag per run agar ringkasan mudah dibaca)
--------------------------------------------------------------------------------
  Tag                 ID Excel  Channel     Yang dibuktikan
  quota_rebutan       L-01..03  semua       50 user rebutan qty 1, tidak oversell
  quota_qty_acak      L-04      semua       qty acak 1-3, tidak oversell
  quota_over_request  L-05      semua       qty > sisa quota selalu ditolak
  qty_include         L-10      semua       tiket include > 1: quota turun per tiket
  promo_ktp_valid     L-11      pwa         NIK sesuai regional lolos sampai quota habis
  promo_ktp_invalid   L-12      pwa         NIK di luar regional selalu invalid_nik
  limit_user          L-13/14   pwa         tiket reguler: qty sukses per no HP <= product.limit
                      L-17      pwa         tiket promo KTP (isi NIK_PREFIX_VALID): qty per NIK <= limit
  limit_booking       L-15      pwa         order BO per no HP per hari <= LIMIT_PENDING
  tanpa_limit         L-16      semua       no HP sama order berulang, tidak kena limit
  multi_ticket        L-18      semua       1 order 2 tiket berbeda: quota tiap tiket tidak oversell,
                                            order ditolak utuh jika salah satu tiket habis
  multi_ticket_sama   L-19      semua       1 order berisi ticket_id yang sama 2 baris (tanpa validasi
                                            distinct di endpoint stresstest): cek oversell/bocor
  n02_overquota       N-02      semua       sisa quota 2, order qty 3 selalu ditolak (= quota_over_request)
  n03_bersamaan       N-03      semua       3-5 user order qty 1 serentak saat sisa 2: maks 2 sukses

  N-04..N-10 (callback payment ke engine) ada di locustfile_callback.py.

ENV
---
  CHANNEL           pwa | sukha | msmile (default pwa)
  TICKET_ID         override ticket_id di CHANNEL_CONFIG (tiket include/KTP/limit berbeda)
  SISA_QUOTA_AWAL   sisa quota Redis sebelum run (default 10)
  BOOKING_DATE      YYYY-MM-DD (default hari ini)
  EXPIRED_MINUTES   lama order pwa berlaku di DetikPayment (default 3)
  TICKET_ID_2       tiket kedua untuk multi_ticket (channel sama, payment method sama dengan tiket 1)
  SISA_QUOTA_AWAL_2 sisa quota Redis tiket kedua sebelum run (default 10)
  LIMIT_ORDER       nilai product.limit tiket uji (wajib untuk limit_user)
  LIMIT_PENDING     nilai LIMIT_TRANSACTION_PER_EMAIL di API (default 3, untuk limit_booking)
  PHONE_POOL_SIZE   0 = tiap user Locust punya 1 no HP tetap (default);
                    N > 0 = semua user berbagi N no HP (uji race limit per user)
  NIK_PREFIX_VALID  awalan NIK yang terdaftar di product_regional (wajib promo_ktp_valid),
                    contoh "3275" untuk validasi kota, "32" untuk provinsi. Untuk limit_user:
                    kosong = tiket reguler, diisi = tiket promo KTP dengan NIK tetap per user
  NIK_PREFIX_INVALID awalan NIK di luar regional (default "99")
  LOCUST_HOST, PROXY_URL ("" = tanpa proxy), DC_ID

CARA MENJALANKAN (maksimal 50 concurrent user)
----------------------------------------------
  # L-01..L-03: quota rebutan per channel
  CHANNEL=pwa    SISA_QUOTA_AWAL=10 locust -f locustfile.py --headless -u 50 -r 10 -t 2m --tags quota_rebutan --csv=report_pwa
  CHANNEL=sukha  SISA_QUOTA_AWAL=10 locust -f locustfile.py --headless -u 50 -r 10 -t 2m --tags quota_rebutan --csv=report_sukha
  CHANNEL=msmile SISA_QUOTA_AWAL=10 locust -f locustfile.py --headless -u 50 -r 10 -t 2m --tags quota_rebutan --csv=report_msmile

  # L-04 / L-05
  CHANNEL=pwa SISA_QUOTA_AWAL=10 locust -f locustfile.py --headless -u 50 -r 10 -t 2m --tags quota_qty_acak
  CHANNEL=pwa SISA_QUOTA_AWAL=10 locust -f locustfile.py --headless -u 20 -r 10 -t 1m --tags quota_over_request

  # L-10: tiket dengan ticket_qty_include > 1 (mis. 4)
  CHANNEL=pwa TICKET_ID=<tiket_include> SISA_QUOTA_AWAL=10 locust -f locustfile.py --headless -u 50 -r 10 -t 2m --tags qty_include

  # L-11 / L-12: tiket promo_ktp=true (product.limit harus terisi, validasi NIK ada di dalam blok limit)
  CHANNEL=pwa TICKET_ID=<tiket_ktp> NIK_PREFIX_VALID=3275 SISA_QUOTA_AWAL=10 locust -f locustfile.py --headless -u 50 -r 10 -t 2m --tags promo_ktp_valid
  CHANNEL=pwa TICKET_ID=<tiket_ktp> SISA_QUOTA_AWAL=10 locust -f locustfile.py --headless -u 20 -r 10 -t 1m --tags promo_ktp_invalid

  # L-13: limit per user tiket REGULER (promo_ktp=false, product.limit=2, time_limit day atau period)
  #       sisa quota harus > user x LIMIT_ORDER agar yang menolak adalah limit, bukan quota
  CHANNEL=pwa TICKET_ID=<tiket_limit> LIMIT_ORDER=2 SISA_QUOTA_AWAL=100 locust -f locustfile.py --headless -u 20 -r 5 -t 1m --tags limit_user
  # L-14: sama, tetapi 20 user berbagi 5 no HP (race pada limit per user)
  CHANNEL=pwa TICKET_ID=<tiket_limit> LIMIT_ORDER=2 PHONE_POOL_SIZE=5 SISA_QUOTA_AWAL=100 locust -f locustfile.py --headless -u 20 -r 20 -t 1m --tags limit_user

  # L-17: limit per user tiket PROMO KTP (promo_ktp=true, product.limit=2); tiap user Locust
  #       memakai 1 no HP + 1 NIK tetap, jadi limit per NIK (additional_limit ktp) ikut teruji
  CHANNEL=pwa TICKET_ID=<tiket_ktp_limit> LIMIT_ORDER=2 NIK_PREFIX_VALID=3275 SISA_QUOTA_AWAL=100 locust -f locustfile.py --headless -u 20 -r 5 -t 1m --tags limit_user

  # L-18: multi ticket, 2 tiket berbeda dalam 1 order (qty acak 1-2 per tiket)
  CHANNEL=pwa TICKET_ID=<tiket_a> TICKET_ID_2=<tiket_b> SISA_QUOTA_AWAL=10 SISA_QUOTA_AWAL_2=6 locust -f locustfile.py --headless -u 50 -r 10 -t 2m --tags multi_ticket
  # L-19: ticket_id yang sama dikirim 2 baris dalam 1 order. Pakai sisa quota GANJIL (mis. 9):
  #       API mengecek sisa per baris, jadi saat sisa 1 order 1+1 tetap lolos dan Redis jadi -1.
  #       Semua ditolak 422 = endpoint sudah memvalidasi distinct (hasil yang benar).
  CHANNEL=pwa TICKET_ID=<tiket_a> SISA_QUOTA_AWAL=9 locust -f locustfile.py --headless -u 50 -r 10 -t 1m --tags multi_ticket_sama

  # N-02: sisa quota 2, order qty 3 (SISA_QUOTA_AWAL + 1) harus selalu ditolak
  CHANNEL=pwa SISA_QUOTA_AWAL=2 locust -f locustfile.py --headless -u 5 -r 5 -t 30s --tags n02_overquota
  # N-03: 5 user, masing-masing order qty 1 SEKALI secara serentak; -r sama dengan -u
  CHANNEL=pwa SISA_QUOTA_AWAL=2 locust -f locustfile.py --headless -u 5 -r 5 -t 30s --tags n03_bersamaan

  # L-15: limit booking pending (check_limit_order=true), tiket TANPA product.limit
  CHANNEL=pwa TICKET_ID=<tiket_tanpa_limit> LIMIT_PENDING=3 SISA_QUOTA_AWAL=100 locust -f locustfile.py --headless -u 10 -r 5 -t 1m --tags limit_booking

  # L-16: tanpa pengecekan limit (khusus uji quota), tiket TANPA product.limit
  CHANNEL=pwa TICKET_ID=<tiket_tanpa_limit> SISA_QUOTA_AWAL=30 locust -f locustfile.py --headless -u 10 -r 5 -t 1m --tags tanpa_limit


  Jumlah user > 50 ditolak oleh script (MAX_USERS).

SEBELUM RUN (WAJIB, staging/development saja)
---------------------------------------------
  1. Isi CHANNEL_CONFIG (atau env TICKET_ID): ticket_id milik channel yang diuji
     dan site-nya. Jangan pakai satu ticket_id untuk dua channel sekaligus.
  2. Catat sisa quota awal dan isi lewat env SISA_QUOTA_AWAL, contoh:
       redis-cli GET {prefix}_product_quota_{YYYYMMDD}_{ticket_id}_{channel}
     Jika key belum ada, hitung: product_ticket.qty - SUM(qty) order BO/SC/ST.
  3. Cek setting produk tiket uji (query ada di sheet "Cara Cek"):
     limit, time_limit, promo_ktp, additional_limit, regional_validation,
     dan product_ticket.ticket_qty_include.
  4. Untuk msmile pastikan setting site punya channel.msmile.reference_url.

SETELAH RUN
-----------
  Baca RINGKASAN di akhir output. Exit code 1 jika ada pelanggaran (oversell,
  over request lolos, NIK invalid lolos, limit per user/booking terlewati, atau
  limit muncul di skenario tanpa_limit). Cocokkan dengan DB dan Redis sesuai Excel.
  Untuk msmile, trigger update status ke engine WAJIB dengan skip_msmile=true
  agar engine tidak memanggil API MSmile untuk order stresstest.
"""

import os
import random
import string
import uuid
from datetime import datetime

from gevent.event import Event
from locust import HttpUser, between, events, tag, task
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
# Lama order uji berlaku di DetikPayment (menit, dibatasi API ke 2-60)
EXPIRED_MINUTES = int(os.getenv("EXPIRED_MINUTES", "1"))
LIMIT_ORDER = int(os.getenv("LIMIT_ORDER", "0"))
LIMIT_PENDING = int(os.getenv("LIMIT_PENDING", "3"))
PHONE_POOL_SIZE = int(os.getenv("PHONE_POOL_SIZE", "0"))
NIK_PREFIX_VALID = os.getenv("NIK_PREFIX_VALID", "")
NIK_PREFIX_INVALID = os.getenv("NIK_PREFIX_INVALID", "99")
QTY_POOL = [1, 2, 3]
TICKET_ID_2 = int(os.getenv("TICKET_ID_2")) if os.getenv("TICKET_ID_2") else None
SISA_QUOTA_AWAL_2 = int(os.getenv("SISA_QUOTA_AWAL_2", "10"))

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

# dc_id dibutuhkan jika produk alloprime / lokal Bali; kosongkan jika tidak perlu
DC_ID = "7006916"

# Tag yang hanya bisa diuji di pwa: endpoint client stresstest tidak punya cek NIK/limit
TAG_KHUSUS_PWA = {"promo_ktp_valid", "promo_ktp_invalid", "limit_user", "limit_booking"}

# message_key penolakan dari API, dikelompokkan per jenis
KEY_QUOTA = {"error_limit_quota", "error_limit_quota_reduce"}
KEY_LIMIT_USER = {
    "purchase_limit_daily", "purchase_limit_period",
    "trx_limit_daily", "trx_limit_period",
    "max_trx_quota_order", "max_trx_first_order",
}
KEY_LIMIT_BOOKING = {"error_max_order"}
KEY_NIK = {"invalid_nik"}

# ---------------------------------------------------------------------------
# Rekap hasil (locust single process; jangan dipakai dengan --processes/worker)
# ---------------------------------------------------------------------------
STATS = {
    "order_sukses": 0,
    "qty_sukses": 0,
    "ditolak_quota": 0,
    "ditolak_limit_user": 0,
    "ditolak_limit_booking": 0,
    "ditolak_nik": 0,
    "ditolak_validasi": 0,
    "error_lain": 0,
    "koneksi_gagal": 0,
    # pelanggaran -> exit code 1
    "over_request_lolos": 0,
    "nik_invalid_lolos": 0,
    "limit_muncul_di_tanpa_limit": 0,
}
ORDER_IDS = []
# Per no HP: jumlah order dan qty yang sukses, untuk cek limit_user / limit_booking
PHONE_ORDER = {}
PHONE_QTY = {}
PHONE_POOL = []
# Qty sukses per ticket_id (dipakai multi_ticket untuk cek oversell tiap tiket)
QTY_PER_TICKET = {}
AKTIF_TAGS = set()
# Diset saat spawn selesai; dipakai n03_bersamaan agar semua user order serentak
SEMUA_USER_SIAP = Event()


def random_phone():
    return "8" + "".join(random.choices(string.digits, k=10))


def random_nik(prefix):
    return prefix + "".join(random.choices(string.digits, k=16 - len(prefix)))


def build_payload(qty, phone=None, extra=None, tickets=None):
    cfg = CHANNEL_CONFIG[CHANNEL]
    phone = phone or random_phone()
    email = f"loadtest.{uuid.uuid4().hex[:10]}@example.com"
    payload = {
        "site": cfg["site"],
        "date": BOOKING_DATE,
        "name": "Load Test " + "".join(random.choices(string.ascii_uppercase, k=5)),
        "email": email,
        "country_code": "ID",
        "country_name": "Indonesia",
        "dial_code": "+62",
        "phone": phone,
        "nationality": "local",
        "transaction_type": "redis",
        "tickets": tickets or [{"ticket_id": cfg["ticket_id"], "qty": qty}],
    }
    if DC_ID:
        payload["dc_id"] = DC_ID
    if CHANNEL == "pwa":
        payload.update({
            "detikpayment": "true",
            "expired_minutes": EXPIRED_MINUTES,
        })
    if CHANNEL in ("sukha", "msmile"):
        payload.update({
            "channel": CHANNEL,
            "custom_phone": phone,
            "custom_email": email,
            "encrypt_url": "false",
        })
    if extra:
        payload.update(extra)
    return payload


@events.test_start.add_listener
def _validasi_konfigurasi(environment, **kwargs):
    opts = environment.parsed_options
    AKTIF_TAGS.update(getattr(opts, "tags", None) or [])

    if CHANNEL not in CHANNEL_CONFIG:
        raise SystemExit(f"CHANNEL harus salah satu dari {list(CHANNEL_CONFIG)}, dapat: {CHANNEL}")
    if CHANNEL_CONFIG[CHANNEL]["ticket_id"] is None:
        raise SystemExit(f"Isi CHANNEL_CONFIG['{CHANNEL}']['ticket_id'] atau env TICKET_ID dulu")

    num_users = getattr(opts, "num_users", None) if opts else None
    if num_users and num_users > MAX_USERS:
        raise SystemExit(f"Maksimal {MAX_USERS} concurrent user, diminta {num_users}")

    if not AKTIF_TAGS:
        raise SystemExit("Pilih skenario dengan --tags (lihat DAFTAR SKENARIO di atas file)")
    khusus_pwa = AKTIF_TAGS & TAG_KHUSUS_PWA
    if khusus_pwa and CHANNEL != "pwa":
        raise SystemExit(f"Tag {sorted(khusus_pwa)} hanya untuk CHANNEL=pwa; "
                         "endpoint client stresstest tidak menjalankan cek NIK/limit")
    if "limit_user" in AKTIF_TAGS and LIMIT_ORDER <= 0:
        raise SystemExit("Tag limit_user butuh env LIMIT_ORDER = product.limit tiket uji")
    if "promo_ktp_valid" in AKTIF_TAGS and not NIK_PREFIX_VALID:
        raise SystemExit("Tag promo_ktp_valid butuh env NIK_PREFIX_VALID (kode regional terdaftar)")

    if AKTIF_TAGS & {"multi_ticket"}:
        if not TICKET_ID_2:
            raise SystemExit("Tag multi_ticket butuh env TICKET_ID_2 (tiket kedua, channel sama)")
        if TICKET_ID_2 == CHANNEL_CONFIG[CHANNEL]["ticket_id"]:
            raise SystemExit("TICKET_ID_2 harus berbeda dari tiket pertama; untuk tiket sama pakai multi_ticket_sama")

    PHONE_POOL.extend(random_phone() for _ in range(PHONE_POOL_SIZE))

    print(f"=== TEST | tags={sorted(AKTIF_TAGS)} channel={CHANNEL} "
          f"endpoint={CHANNEL_CONFIG[CHANNEL]['endpoint']} ticket={CHANNEL_CONFIG[CHANNEL]['ticket_id']} "
          f"tanggal={BOOKING_DATE} sisa_awal={SISA_QUOTA_AWAL} limit_order={LIMIT_ORDER or '-'} "
          f"limit_pending={LIMIT_PENDING} phone_pool={PHONE_POOL_SIZE or 'per user'} "
          f"expired_minutes={EXPIRED_MINUTES if CHANNEL == 'pwa' else '-'} ===")


@events.spawning_complete.add_listener
def _batasi_user(user_count, **kwargs):
    # Mode Web UI tidak lewat parsed_options.num_users, jadi cek lagi setelah spawn
    if user_count > MAX_USERS:
        print(f"!!! Jumlah user {user_count} melebihi {MAX_USERS}; hasil test ini tidak valid")
    SEMUA_USER_SIAP.set()


class OverquotaUser(HttpUser):
    host = HOST
    # Jeda pendek supaya request benar-benar berebut quota
    wait_time = between(0.1, 0.5)

    def on_start(self):
        if PROXIES:
            self.client.proxies.update(PROXIES)
        # No HP tetap per user Locust, dipakai skenario limit
        self.phone_tetap = random_phone()
        self.nik_tetap = random_nik(NIK_PREFIX_VALID) if NIK_PREFIX_VALID else None

    def _phone_limit(self):
        return random.choice(PHONE_POOL) if PHONE_POOL else self.phone_tetap

    # ---------------- skenario quota ----------------
    @tag("quota_rebutan")
    @task(3)
    def quota_rebutan(self):
        self._order(qty=1, name="quota_rebutan")

    @tag("quota_qty_acak")
    @task(2)
    def quota_qty_acak(self):
        self._order(qty=random.choice(QTY_POOL), name="quota_qty_acak")

    @tag("quota_over_request", "n02_overquota")
    @task(1)
    def quota_over_request(self):
        kategori = self._order(qty=SISA_QUOTA_AWAL + 1, name="quota_over_request")
        if kategori == "sukses":
            STATS["over_request_lolos"] += 1

    @tag("n03_bersamaan")
    @task(1)
    def n03_bersamaan(self):
        # Semua user menunggu spawn selesai lalu order sekali secara serentak; tanpa
        # menunggu, user pertama sudah order sebelum user terakhir lahir (bukan bersamaan).
        SEMUA_USER_SIAP.wait()
        self._order(qty=1, name="n03_bersamaan")
        raise StopUser()

    @tag("qty_include")
    @task(2)
    def qty_include(self):
        # Sama dengan qty acak; yang dicek: Redis turun sebesar qty tiket, bukan qty x include
        self._order(qty=random.choice(QTY_POOL), name="qty_include")

    # ---------------- skenario promo KTP (pwa) ----------------
    @tag("promo_ktp_valid")
    @task(2)
    def promo_ktp_valid(self):
        self._order(qty=1, name="promo_ktp_valid", extra={"nik": random_nik(NIK_PREFIX_VALID)})

    @tag("promo_ktp_invalid")
    @task(1)
    def promo_ktp_invalid(self):
        kategori = self._order(qty=1, name="promo_ktp_invalid",
                               extra={"nik": random_nik(NIK_PREFIX_INVALID)},
                               ditolak_wajar={"nik"})
        if kategori == "sukses":
            STATS["nik_invalid_lolos"] += 1

    # ---------------- skenario limit (pwa) ----------------
    @tag("limit_user")
    @task(2)
    def limit_user(self):
        # Tiket reguler tanpa nik; tiket promo KTP wajib nik valid (NIK tetap per user Locust)
        extra = {"nik": self.nik_tetap} if self.nik_tetap else None
        self._order(qty=1, name="limit_user", phone=self._phone_limit(), extra=extra,
                    ditolak_wajar={"limit_user"})

    @tag("limit_booking")
    @task(2)
    def limit_booking(self):
        self._order(qty=1, name="limit_booking", phone=self._phone_limit(),
                    extra={"check_limit_order": "true"}, ditolak_wajar={"limit_booking"})

    @tag("tanpa_limit")
    @task(2)
    def tanpa_limit(self):
        # No HP sama dipakai berulang tanpa check_limit_order: hanya quota yang boleh menolak
        kategori = self._order(qty=1, name="tanpa_limit", phone=self.phone_tetap)
        if kategori in ("limit_user", "limit_booking"):
            STATS["limit_muncul_di_tanpa_limit"] += 1

    # ---------------- skenario multi ticket ----------------
    @tag("multi_ticket")
    @task(2)
    def multi_ticket(self):
        t1 = CHANNEL_CONFIG[CHANNEL]["ticket_id"]
        tickets = [
            {"ticket_id": t1, "qty": random.choice([1, 2])},
            {"ticket_id": TICKET_ID_2, "qty": random.choice([1, 2])},
        ]
        self._order(qty=tickets[0]["qty"], name="multi_ticket", tickets=tickets)

    @tag("multi_ticket_sama")
    @task(1)
    def multi_ticket_sama(self):
        # Endpoint asli menolak (validasi distinct); stresstest belum punya validasi itu
        t1 = CHANNEL_CONFIG[CHANNEL]["ticket_id"]
        tickets = [{"ticket_id": t1, "qty": 1}, {"ticket_id": t1, "qty": 1}]
        self._order(qty=2, name="multi_ticket_sama", tickets=tickets, ditolak_wajar={"validasi"})

    # ---------------- inti request ----------------
    def _order(self, qty, name, phone=None, extra=None, ditolak_wajar=(), tickets=None):
        """Kirim order dan kembalikan kategori hasil.

        Penolakan quota selalu dianggap wajar. Penolakan lain hanya wajar jika
        disebut di ditolak_wajar; selain itu ditandai gagal di statistik Locust.
        """
        endpoint = CHANNEL_CONFIG[CHANNEL]["endpoint"]
        payload = build_payload(qty, phone=phone, extra=extra, tickets=tickets)
        with self.client.post(
            endpoint,
            json=payload,
            catch_response=True,
            name=f"{endpoint} [{CHANNEL}:{name}]",
        ) as resp:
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

            # render() API selalu HTTP 200; kode bisnis ada di field "status"
            status = body.get("status")
            message_key = body.get("message_key")

            if status == 200 and body.get("order_id"):
                STATS["order_sukses"] += 1
                STATS["qty_sukses"] += qty
                ORDER_IDS.append(body["order_id"])
                no_hp = payload["phone"]
                PHONE_ORDER[no_hp] = PHONE_ORDER.get(no_hp, 0) + 1
                PHONE_QTY[no_hp] = PHONE_QTY.get(no_hp, 0) + qty
                for t in payload["tickets"]:
                    QTY_PER_TICKET[t["ticket_id"]] = QTY_PER_TICKET.get(t["ticket_id"], 0) + t["qty"]
                if name == "quota_over_request" or name == "promo_ktp_invalid":
                    resp.failure(f"{name} seharusnya ditolak tapi lolos: {body['order_id']}")
                else:
                    resp.success()
                return "sukses"

            kategori = None
            if status == 401 and message_key in KEY_QUOTA:
                STATS["ditolak_quota"] += 1
                resp.success()
                return "quota"
            if status == 401 and message_key in KEY_LIMIT_USER:
                kategori, stat = "limit_user", "ditolak_limit_user"
            elif status == 401 and message_key in KEY_LIMIT_BOOKING:
                kategori, stat = "limit_booking", "ditolak_limit_booking"
            elif status == 401 and message_key in KEY_NIK:
                kategori, stat = "nik", "ditolak_nik"
            elif status == 422:
                kategori, stat = "validasi", "ditolak_validasi"

            if kategori:
                STATS[stat] += 1
                if kategori in ditolak_wajar:
                    resp.success()
                else:
                    resp.failure(f"Ditolak {message_key} di skenario {name}")
                return kategori

            STATS["error_lain"] += 1
            resp.failure(f"status={status} message_key={message_key} message={body.get('message')}")
            return "error"


@events.quitting.add_listener
def _ringkasan(environment, **kwargs):
    pelanggaran = []
    if STATS["qty_sukses"] > SISA_QUOTA_AWAL:
        pelanggaran.append(f"oversell: qty sukses {STATS['qty_sukses']} > sisa awal {SISA_QUOTA_AWAL}")
    if STATS["over_request_lolos"]:
        pelanggaran.append(f"over request lolos {STATS['over_request_lolos']}x")
    if STATS["nik_invalid_lolos"]:
        pelanggaran.append(f"NIK di luar regional lolos {STATS['nik_invalid_lolos']}x")
    if STATS["limit_muncul_di_tanpa_limit"]:
        pelanggaran.append(f"limit tetap aktif di skenario tanpa_limit {STATS['limit_muncul_di_tanpa_limit']}x")

    # Skenario yang memang mengharapkan semua ditolak tidak butuh order sukses
    if STATS["order_sukses"] == 0 and not AKTIF_TAGS <= {"promo_ktp_invalid", "quota_over_request", "n02_overquota", "multi_ticket_sama"}:
        pelanggaran.append("tidak ada order sukses: cek TICKET_ID, sisa quota, NIK_PREFIX_VALID, "
                           "atau 'Error lain' (hasil skenario tidak bisa dinilai)")

    if "multi_ticket" in AKTIF_TAGS and QTY_PER_TICKET.get(TICKET_ID_2, 0) > SISA_QUOTA_AWAL_2:
        pelanggaran.append(f"oversell tiket kedua: qty sukses {QTY_PER_TICKET[TICKET_ID_2]} > sisa awal {SISA_QUOTA_AWAL_2}")

    max_qty_hp = max(PHONE_QTY.values(), default=0)
    max_order_hp = max(PHONE_ORDER.values(), default=0)
    if "limit_user" in AKTIF_TAGS and max_qty_hp > LIMIT_ORDER:
        pelanggaran.append(f"limit per user bocor: qty sukses per no HP sampai {max_qty_hp} > LIMIT_ORDER {LIMIT_ORDER}")
    if "limit_booking" in AKTIF_TAGS and max_order_hp > LIMIT_PENDING:
        pelanggaran.append(f"limit booking bocor: order per no HP sampai {max_order_hp} > LIMIT_PENDING {LIMIT_PENDING}")

    print("\n=== RINGKASAN TEST ===")
    print(f"Tags                    : {sorted(AKTIF_TAGS)}")
    print(f"Channel / ticket        : {CHANNEL} / {CHANNEL_CONFIG[CHANNEL]['ticket_id']}")
    print(f"Sisa quota awal         : {SISA_QUOTA_AWAL}")
    print(f"Order sukses            : {STATS['order_sukses']}")
    print(f"Total qty sukses (tiket): {STATS['qty_sukses']}")
    print(f"Ditolak quota           : {STATS['ditolak_quota']}")
    print(f"Ditolak limit user      : {STATS['ditolak_limit_user']}")
    print(f"Ditolak limit booking   : {STATS['ditolak_limit_booking']}")
    print(f"Ditolak NIK             : {STATS['ditolak_nik']}")
    print(f"Ditolak validasi (422)  : {STATS['ditolak_validasi']}")
    print(f"Error lain              : {STATS['error_lain']}")
    print(f"Koneksi gagal/timeout   : {STATS['koneksi_gagal']}")
    if PHONE_QTY:
        print(f"No HP berbeda (sukses)  : {len(PHONE_QTY)}, max qty/no HP {max_qty_hp}, max order/no HP {max_order_hp}")
    if STATS["qty_sukses"] < SISA_QUOTA_AWAL and not pelanggaran:
        print("Catatan: quota belum habis. Wajar untuk skenario limit; untuk skenario quota "
              "tambah durasi/user (maks 50) atau cek 'Error lain'.")
    print(f"Redis sisa quota seharusnya: {SISA_QUOTA_AWAL - STATS['qty_sukses']} "
          "(satuan tiket, bukan qty x include)")
    if "multi_ticket" in AKTIF_TAGS:
        t1 = CHANNEL_CONFIG[CHANNEL]["ticket_id"]
        print(f"Tiket 1 ({t1}) qty sukses : {QTY_PER_TICKET.get(t1, 0)}, Redis seharusnya {SISA_QUOTA_AWAL - QTY_PER_TICKET.get(t1, 0)}")
        print(f"Tiket 2 ({TICKET_ID_2}) qty sukses : {QTY_PER_TICKET.get(TICKET_ID_2, 0)}, Redis seharusnya {SISA_QUOTA_AWAL_2 - QTY_PER_TICKET.get(TICKET_ID_2, 0)}")
    if "multi_ticket_sama" in AKTIF_TAGS and STATS["order_sukses"]:
        print("Catatan multi_ticket_sama: tiap order sukses memotong quota 2 tetapi DB hanya mencatat 1 baris "
              "(qty 1). Bandingkan Redis dengan SUM qty di DB untuk melihat quota yang bocor.")
    print("Contoh order_id sukses  :", ", ".join(ORDER_IDS[:10]))
    if pelanggaran:
        print("HASIL                   : FAIL")
        for p in pelanggaran:
            print(f"  - {p}")
        environment.process_exit_code = 1
    else:
        print("HASIL                   : tidak ada pelanggaran")
