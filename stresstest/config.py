"""Skema scenario (YAML/JSON) dan validasinya."""
from __future__ import annotations

import datetime as dt
import os
import re
from pathlib import Path
from typing import Annotated, Any, Literal, Union

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from .payloads import BUILTINS, find_tokens


class ScenarioError(ValueError):
    pass


class _Model(BaseModel):
    # inf/NaN dari YAML (.inf, .nan) ditolak: lolos batas ge=0 tetapi membuat jeda/timeout tak berujung
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


def expand_env(value: str) -> str:
    """Ganti ${VAR} dari environment, agar kredensial tidak disimpan di file scenario."""

    def sub(m: re.Match) -> str:
        name = m.group(1)
        if name not in os.environ:
            raise ScenarioError(f"environment variable {name} belum di-set")
        return os.environ[name]

    return re.sub(_ENV_REF, sub, value)


_ENV_REF = r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}"


def expand_env_deep(value: Any) -> Any:
    """expand_env untuk semua string di dalam dict/list (header, query, body)."""
    if isinstance(value, str):
        return expand_env(value) if "${" in value else value
    if isinstance(value, list):
        return [expand_env_deep(v) for v in value]
    if isinstance(value, dict):
        return {expand_env_deep(k): expand_env_deep(v) for k, v in value.items()}
    return value


def missing_env(scenario: "Scenario", include_checks: bool = True) -> list[str]:
    """Nama ${ENV} yang dipakai scenario tetapi belum di-set, agar run ditolak sebelum mulai."""
    found = set(re.findall(_ENV_REF, scenario.model_dump_json(exclude=None if include_checks else {"checks"})))
    return sorted(n for n in found if n not in os.environ)


class ProxyConfig(_Model):
    mode: Literal["none", "proxy", "mixed"] = "none"
    urls: list[str] = []
    ratio: float = Field(0.5, ge=0, le=1)  # porsi user yang lewat proxy saat mode=mixed

    @model_validator(mode="after")
    def _need_urls(self):
        if self.mode != "none" and not self.urls:
            raise ValueError(f"proxy.mode '{self.mode}' butuh minimal satu URL di proxy.urls")
        return self


class PayloadConfig(_Model):
    mode: Literal["none", "items", "combine"] = "none"
    order: Literal["sequential", "random"] = "sequential"
    items: list[dict[str, Any]] = []
    variables: dict[str, list[Any]] = {}
    max_combinations: int = Field(10_000, ge=1)
    body_type: Literal["json", "form", "raw"] = "json"
    body: Any = None

    @model_validator(mode="after")
    def _check(self):
        if self.mode == "items" and not self.items:
            raise ValueError("payload.mode 'items' butuh daftar payload.items")
        if self.mode == "combine":
            if not self.variables:
                raise ValueError("payload.mode 'combine' butuh payload.variables")
            empty = [k for k, v in self.variables.items() if not v]
            if empty:
                raise ValueError(f"variabel kosong: {empty}")
        return self

    def variable_names(self) -> set[str]:
        if self.mode == "items":
            return set().union(*(i.keys() for i in self.items))
        if self.mode == "combine":
            return set(self.variables)
        return set()


class Expect(_Model):
    mode: Literal["value", "delta"] = "value"
    op: Literal["==", "!=", ">", ">=", "<", "<=", "contains"] = "=="
    # angka/teks, atau referensi hasil load test: "@success:nama_endpoint",
    # "@requests:nama_endpoint", "@failures:nama_endpoint"
    value: Any


class Thresholds(_Model):
    """Batas SLO yang dievaluasi di akhir run (kosong = tidak dicek)."""

    max_fail_pct: float | None = Field(None, ge=0)
    max_p95_ms: float | None = Field(None, gt=0)
    max_avg_ms: float | None = Field(None, gt=0)


VAR_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
EXTRACT_RE = re.compile(r"^(json:|header:|cookie:)?\S+$")


class Endpoint(_Model):
    name: str = Field(pattern=r"^[A-Za-z0-9_.-]+$")
    method: Literal["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"] = "GET"
    path: str
    weight: int = Field(1, ge=1)
    enabled: bool = True
    auth: bool = True  # False = jangan kirim token (mis. endpoint publik)
    headers: dict[str, Any] = {}
    cookies: dict[str, Any] = {}  # cookie tambahan untuk endpoint ini (menimpa cookie scenario); boleh {{var}}
    query: dict[str, Any] = {}
    payload: PayloadConfig = PayloadConfig()
    timeout: float = Field(30, gt=0)
    expect_status: list[int] = []
    # Status yang dianggap "kena kuota/rate limit" (mis. 429): dihitung sukses tetapi dicatat terpisah,
    # lengkap dengan perkiraan jumlah request sukses sebelum throttle pertama dan header Retry-After.
    throttle_status: list[int] = []
    # Sama seperti throttle_status, tetapi dibaca dari body JSON untuk API yang selalu membalas HTTP 200.
    # Path bertitik -> daftar nilai yang diterima; semua path harus cocok, mis.
    # {status: [401], message_key: [error_limit_quota]}
    throttle_json: dict[str, list[Any]] = {}
    expect_json: dict[str, Any] = {}
    expect_text: str | None = None
    # Ambil nilai dari respons sukses untuk dipakai endpoint lain sebagai {{nama}}, per user virtual.
    # Sumber: path JSON bertitik (data.order_id), "header:Nama-Header", atau "cookie:nama".
    extract: dict[str, str] = {}
    slo: Thresholds | None = None  # SLO khusus endpoint ini, dievaluasi di samping SLO global

    @model_validator(mode="after")
    def _check(self):
        if not self.path.startswith("/"):
            raise ValueError(f"endpoint '{self.name}': path harus diawali '/'")
        for var, src in self.extract.items():
            if not VAR_RE.match(var) or var in BUILTINS:
                raise ValueError(f"endpoint '{self.name}': nama variabel extract '{var}' tidak valid "
                                 "(huruf/angka/_, diawali huruf, bukan nama bawaan)")
            if not EXTRACT_RE.match(src) or src.split(":", 1)[-1] == "":
                raise ValueError(f"endpoint '{self.name}': sumber extract '{src}' tidak valid "
                                 "(contoh: data.order_id, header:X-Request-Id, cookie:sid)")
            if var in self.payload.variable_names():
                raise ValueError(f"endpoint '{self.name}': variabel '{var}' sudah dipakai di payload")
        return self

    def used_vars(self) -> set[str]:
        used: set[str] = set()
        for part in (self.path, self.query, self.headers, self.cookies, self.payload.body):
            used |= find_tokens(part)
        return {t.split(":")[0] for t in used}


def _one_target(url: str | None, connection: str | None) -> None:
    if bool(url) == bool(connection):
        raise ValueError("isi salah satu: 'connection' (nama profil di menu Koneksi DB & Redis) atau 'url', jangan keduanya")


class DbCheck(_Model):
    type: Literal["db"] = "db"
    name: str
    connection: str | None = None  # nama profil koneksi (disarankan: password tidak ikut tersimpan di scenario)
    url: str | None = None  # alternatif: URL SQLAlchemy, boleh memakai ${ENV_VAR}
    query: str
    params: dict[str, Any] = {}
    expect: Expect | None = None

    @model_validator(mode="after")
    def _target(self):
        _one_target(self.url, self.connection)
        from .checks import CheckError, guard_sql  # impor lambat: checks mengimpor modul ini

        try:
            guard_sql(self.query)
        except CheckError as exc:
            raise ValueError(f"cek '{self.name}': {exc}") from exc
        return self


class RedisCheck(_Model):
    type: Literal["redis"] = "redis"
    name: str
    connection: str | None = None
    url: str | None = None  # redis://... boleh memakai ${ENV_VAR}
    command: str  # mis. "GET orders:count", "LLEN queue", "INFO memory"
    field: str | None = None  # ambil satu field bila hasilnya dict (mis. INFO)
    expect: Expect | None = None

    @model_validator(mode="after")
    def _target(self):
        _one_target(self.url, self.connection)
        from .checks import CheckError, guard_redis

        try:
            guard_redis(self.command)
        except CheckError as exc:
            raise ValueError(f"cek '{self.name}': {exc}") from exc
        return self


Check = Annotated[Union[DbCheck, RedisCheck], Field(discriminator="type")]


class WatchConfig(_Model):
    """Pantau key Redis selama run (mis. sisa quota). Hanya MGET/SCAN, jadi aman untuk Redis yang sedang dipakai."""

    connection: str | None = None
    url: str | None = None
    # key persis; boleh {{today}}, {{today_compact}} (YYYYMMDD) dan ${ENV}
    keys: list[str] = Field(default_factory=list, max_length=200)
    # pola SCAN, mis. "*_product_quota_{{today_compact}}_*"; di-resolve di awal lalu tiap rescan_seconds
    pattern: str | None = None
    interval: float = Field(1, ge=1, le=60)  # detik antar sampel; minimal 1 agar Redis tidak dibebani
    max_keys: int = Field(50, ge=1, le=200)
    rescan_seconds: float = Field(60, ge=0)  # 0 = pola hanya di-scan sekali di awal
    alert_below: float | None = 0  # nilai di bawah ini ditandai (quota minus = oversell); null = mati

    @model_validator(mode="after")
    def _check(self):
        _one_target(self.url, self.connection)
        self.keys = [k.strip() for k in self.keys if k.strip()]
        if not self.keys and not (self.pattern or "").strip():
            raise ValueError("watch butuh 'keys' atau 'pattern'")
        unknown = {t.split(":")[0] for part in (self.keys, self.pattern or "") for t in find_tokens(part)} - {"today", "today_compact"}
        if unknown:
            raise ValueError(f"watch hanya mendukung {{{{today}}}} dan {{{{today_compact}}}}, bukan {sorted(unknown)}")
        return self


class DbWatchQuery(_Model):
    name: str = Field(min_length=1, max_length=60)
    # satu SELECT read-only; angka di kolom pertama baris pertama dipakai untuk selisih awal -> akhir
    query: str
    params: dict[str, Any] = {}


class DbWatchConfig(_Model):
    """Query DB read-only di awal dan di akhir run (mis. jumlah order tercatat untuk tiket uji).

    Hanya dua kali per query, tanpa polling, agar DB yang sedang diuji tidak ikut terbebani.
    """

    connection: str | None = None
    url: str | None = None
    queries: list[DbWatchQuery] = Field(min_length=1, max_length=10)
    max_rows: int = Field(10, ge=1, le=50)  # baris hasil yang disimpan per query
    alert_below: float | None = None  # nilai di bawah ini ditandai; null = mati

    @model_validator(mode="after")
    def _check(self):
        _one_target(self.url, self.connection)
        from .checks import CheckError, guard_sql  # impor lambat: checks mengimpor modul ini

        names = [q.name for q in self.queries]
        dup = {n for n in names if names.count(n) > 1}
        if dup:
            raise ValueError(f"nama query watch_db duplikat: {sorted(dup)}")
        for q in self.queries:
            try:
                guard_sql(q.query)
            except CheckError as exc:
                raise ValueError(f"watch_db '{q.name}': {exc}") from exc
        return self


class Stage(_Model):
    duration: float = Field(gt=0)  # detik
    users: int = Field(ge=1)
    spawn_rate: float | None = Field(None, gt=0)


class ShapeConfig(_Model):
    """Pola beban. constant = pakai users/spawn rate/durasi dari run; selain itu pola ini yang mengatur."""

    type: Literal["constant", "step", "ramp", "spike", "custom"] = "constant"
    spawn_rate: float = Field(10, gt=0)  # user baru per detik saat pindah tahap
    # step: naik step_users tiap step_seconds, sebanyak steps tahap
    step_users: int | None = Field(None, ge=1)
    step_seconds: float | None = Field(None, gt=0)
    steps: int | None = Field(None, ge=1, le=200)
    # ramp: naik/turun linear dari from_users ke to_users selama seconds
    from_users: int | None = Field(None, ge=1)
    to_users: int | None = Field(None, ge=1)
    seconds: float | None = Field(None, gt=0)
    # spike: base -> lonjakan -> kembali ke base
    base_users: int | None = Field(None, ge=1)
    spike_users: int | None = Field(None, ge=1)
    base_seconds: float | None = Field(None, gt=0)
    spike_seconds: float | None = Field(None, gt=0)
    recover_seconds: float | None = Field(None, ge=0)
    stages: list[Stage] = []  # custom

    @model_validator(mode="after")
    def _check(self):
        need = {"step": ("step_users", "step_seconds", "steps"), "ramp": ("from_users", "to_users", "seconds"),
                "spike": ("base_users", "spike_users", "base_seconds", "spike_seconds")}
        missing = [k for k in need.get(self.type, ()) if getattr(self, k) is None]
        if missing:
            raise ValueError(f"shape.type '{self.type}' butuh: {', '.join(missing)}")
        if self.type == "custom" and not self.stages:
            raise ValueError("shape.type 'custom' butuh daftar shape.stages")
        return self

    def expand(self) -> list[Stage]:
        if self.type == "step":
            return [Stage(duration=self.step_seconds, users=self.step_users * (i + 1)) for i in range(self.steps)]
        if self.type == "ramp":
            n = max(2, min(30, round(self.seconds / 10)))
            return [Stage(duration=self.seconds / n, users=max(1, round(self.from_users + (self.to_users - self.from_users) * i / (n - 1))))
                    for i in range(n)]
        if self.type == "spike":
            out = [Stage(duration=self.base_seconds, users=self.base_users), Stage(duration=self.spike_seconds, users=self.spike_users)]
            if self.recover_seconds:
                out.append(Stage(duration=self.recover_seconds, users=self.base_users))
            return out
        if self.type == "custom":
            return list(self.stages)
        return []

    def total_seconds(self) -> float:
        return sum(s.duration for s in self.expand())

    def max_users(self) -> int:
        return max((s.users for s in self.expand()), default=0)


class LoginConfig(_Model):
    method: Literal["POST", "PUT", "GET"] = "POST"
    path: str
    headers: dict[str, Any] = {}
    body: Any = None
    body_type: Literal["json", "form", "raw"] = "json"
    # pool akun; user ke-n memakai akun ke-(n mod jumlah). Nilai boleh ${ENV_VAR}.
    credentials: list[dict[str, Any]] = []
    token_path: str | None = None  # path bertitik ke token di respons JSON; kosong = andalkan cookie sesi
    expect_status: list[int] = []
    expect_cookie: list[str] = []  # nama cookie yang harus ada setelah login (login berbasis sesi)
    timeout: float = Field(30, gt=0)

    @model_validator(mode="after")
    def _check(self):
        if not self.path.startswith("/"):
            raise ValueError("auth.login.path harus diawali '/'")
        used: set[str] = set()
        for part in (self.path, self.headers, self.body):
            used |= find_tokens(part)
        known = set().union(*(c.keys() for c in self.credentials)) | BUILTINS if self.credentials else set(BUILTINS)
        unknown = {t.split(":")[0] for t in used} - known
        if unknown:
            raise ValueError(f"auth.login memakai variabel yang tidak ada di credentials: {sorted(unknown)}")
        return self


class AuthConfig(_Model):
    type: Literal["none", "login"] = "none"
    login: LoginConfig | None = None
    header: str = "Authorization"
    prefix: str = "Bearer "
    refresh_on_status: list[int] = [401]  # login ulang lalu coba lagi sekali bila endpoint membalas status ini
    refresh_every_seconds: float = Field(0, ge=0)  # login ulang proaktif; 0 = mati

    @model_validator(mode="after")
    def _check(self):
        if self.type == "login" and self.login is None:
            raise ValueError("auth.type 'login' butuh bagian auth.login")
        return self


class Scenario(_Model):
    name: str = "scenario"
    thresholds: Thresholds = Thresholds()
    shape: ShapeConfig = ShapeConfig()
    auth: AuthConfig = AuthConfig()
    host: str
    verify_tls: bool = True
    wait_min: float = Field(0, ge=0)
    wait_max: float = Field(0, ge=0)
    headers: dict[str, Any] = {}
    cookies: dict[str, Any] = {}  # cookie untuk semua request; nilai boleh ${ENV}. Set-Cookie dari server (mis. login) tersimpan otomatis per user.
    # random = endpoint dipilih acak sesuai weight; sequence = tiap user menjalankan endpoint berurutan sesuai daftar (alur/journey).
    flow: Literal["random", "sequence"] = "random"
    # fast = FastHttpUser (geventhttpclient, jauh lebih hemat CPU); standard = HttpUser (requests) untuk kompatibilitas
    http_client: Literal["fast", "standard"] = "fast"
    proxy: ProxyConfig = ProxyConfig()
    endpoints: list[Endpoint]
    checks: list[Check] = []
    watch: WatchConfig | None = None
    watch_db: DbWatchConfig | None = None

    @model_validator(mode="after")
    def _check(self):
        if not re.match(r"^https?://", self.host):
            raise ValueError("host harus diawali http:// atau https://")
        self.host = self.host.rstrip("/")
        if self.wait_max < self.wait_min:
            raise ValueError("wait_max harus >= wait_min")
        if not any(e.enabled for e in self.endpoints):
            raise ValueError("minimal satu endpoint harus enabled")
        extracted = {v for e in self.endpoints for v in e.extract}
        for e in self.endpoints:
            unknown = e.used_vars() - e.payload.variable_names() - BUILTINS - extracted
            if unknown:
                raise ValueError(f"endpoint '{e.name}' memakai variabel yang tidak didefinisikan: {sorted(unknown)}"
                                 " (definisikan di payload, atau ambil dari respons endpoint lain lewat extract)")
        for label, items in (("endpoint", self.endpoints), ("check", self.checks)):
            names = [i.name for i in items]
            dup = {n for n in names if names.count(n) > 1}
            if dup:
                raise ValueError(f"nama {label} duplikat: {sorted(dup)}")
        return self


def _format(err: ValidationError) -> str:
    lines = []
    for e in err.errors():
        loc = ".".join(str(p) for p in e["loc"])
        msg = e["msg"].removeprefix("Value error, ")  # awalan bawaan pydantic, tidak berguna bagi pengguna
        lines.append(f"{loc}: {msg}" if loc else msg)
    return "\n".join(lines)


class _Loader(yaml.SafeLoader):
    pass


def _mapping_no_duplicates(loader: _Loader, node: yaml.MappingNode, deep: bool = False) -> dict:
    # PyYAML diam-diam memakai nilai terakhir bila key ditulis dua kali; saat scenario diedit tangan,
    # ini menyembunyikan salah ketik (dua 'host:', dua 'payload:'). Key dari merge '<<' boleh ditimpa.
    seen: set = set()
    for key_node, _ in node.value:
        if key_node.tag == "tag:yaml.org,2002:merge":
            continue
        key = loader.construct_object(key_node, deep=True)
        try:
            dup = key in seen
        except TypeError:  # key tidak hashable; biar construct_mapping yang menolak
            continue
        if dup:
            raise yaml.constructor.ConstructorError(
                None, None, f"key '{key}' ditulis lebih dari sekali (baris {key_node.start_mark.line + 1})", key_node.start_mark)
        seen.add(key)
    return loader.construct_mapping(node, deep=deep)


_Loader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _mapping_no_duplicates)


def _plain(value: Any) -> Any:
    """Tanggal/waktu tanpa kutip (booking_date: 2026-12-10) dibaca YAML sebagai objek date,
    yang tidak bisa dikirim sebagai JSON; kembalikan ke teks seperti yang ditulis."""
    if isinstance(value, dt.datetime):
        return value.isoformat(sep=" ")
    if isinstance(value, dt.date):
        return value.isoformat()
    if isinstance(value, list):
        return [_plain(v) for v in value]
    if isinstance(value, dict):
        return {_plain(k): _plain(v) for k, v in value.items()}
    return value


def load_yaml(text: str) -> Any:
    """yaml.safe_load + tolak key ganda + tanggal jadi teks. Dipakai validasi dan Form Scenario."""
    return _plain(yaml.load(text, Loader=_Loader))  # _Loader turunan SafeLoader, tetap aman


def parse_scenario(text: str) -> Scenario:
    try:
        data = load_yaml(text)
    except yaml.YAMLError as exc:
        raise ScenarioError(f"YAML/JSON tidak valid: {exc}") from exc
    if not isinstance(data, dict):
        raise ScenarioError("scenario harus berupa objek (mapping)")
    try:
        return Scenario.model_validate(data)
    except ValidationError as exc:
        raise ScenarioError(_format(exc)) from exc


def load_scenario(path: str | Path) -> Scenario:
    return parse_scenario(Path(path).read_text(encoding="utf-8"))
