"""Locustfile dinamis: seluruh perilaku dibaca dari scenario (env STRESS_SCENARIO).

Dijalankan oleh runner, atau manual:
  STRESS_SCENARIO=scenarios/demo.yaml locust -f stresstest/locustfile.py
"""
import itertools
import os
import time

import gevent
from locust import HttpUser, LoadTestShape, SequentialTaskSet, between, events
from locust.contrib.fasthttp import FastHttpSession, FastHttpUser
from locust.runners import WorkerRunner

from stresstest import livestats
from stresstest.config import expand_env, load_scenario
from stresstest.payloads import PayloadSource, shard_seq
from stresstest.runtime import (auth_headers, build_login_request, build_request, check_login_response,
                                check_response, extract_values, is_throttled, missing_vars, pick_credential,
                                pick_route, proxy_parts, to_fast_kwargs)

SCENARIO = load_scenario(os.environ["STRESS_SCENARIO"])

ENDPOINTS = [e for e in SCENARIO.endpoints if e.enabled]
SOURCES = {e.name: PayloadSource(e.payload) for e in ENDPOINTS}
PROXY_URLS = [expand_env(u) for u in SCENARIO.proxy.urls]
AUTH = SCENARIO.auth
USE_AUTH = AUTH.type == "login"
STAGES = SCENARIO.shape.expand()
FAST = SCENARIO.http_client == "fast"
PROCESSES = max(1, int(os.environ.get("STRESS_PROCESSES", "1")))
# batas waktu tunggu terlama di level client; timeout per endpoint dipasang lewat gevent.Timeout
_MAX_TIMEOUT = max([e.timeout for e in SCENARIO.endpoints] + ([AUTH.login.timeout] if AUTH.login else []))
_user_counter = itertools.count()
_proxy_rr = itertools.count()
# variabel hasil extract yang dibutuhkan tiap endpoint (dipenuhi dari respons endpoint lain milik user yang sama)
_EXTRACTED = {v for e in ENDPOINTS for v in e.extract}
NEEDS = {e.name: sorted(e.used_vars() & _EXTRACTED) for e in ENDPOINTS}
THROTTLE: dict[str, dict] = {}  # nama stats -> hitungan throttle (429) per endpoint/rute
AUTH_STATS = {"logins": 0, "login_failures": 0, "refreshes": 0}


@events.test_start.add_listener
def _shard(environment, **_):
    """Multi-proses: tiap worker memakai nomor user, akun, data payload, dan {{seq}} yang tidak bertabrakan."""
    global _user_counter, _proxy_rr
    if not isinstance(environment.runner, WorkerRunner):
        return
    i = environment.runner.worker_index
    _user_counter, _proxy_rr = itertools.count(i, PROCESSES), itertools.count(i, PROCESSES)
    shard_seq(i, PROCESSES)
    for src in SOURCES.values():
        src.shard(i, PROCESSES)


def _request(user, method, path, name, kwargs):
    """Kirim request lewat client user (FastHttpSession atau requests) dengan catch_response."""
    if not FAST:
        return user.client.request(method, path, name=name, catch_response=True, **kwargs)
    kw, timeout = to_fast_kwargs(kwargs, user.client.cookiejar)
    if timeout:
        # gevent.Timeout ditangkap FastHttpSession dan dicatat sebagai request gagal (status 0)
        with gevent.Timeout(timeout):
            return user.client.request(method, path, name=name, catch_response=True, **kw)
    return user.client.request(method, path, name=name, catch_response=True, **kw)


def _name(base, user):
    return f"{base} [{user.route}]" if SCENARIO.proxy.mode == "mixed" else base


# ---------- autentikasi ----------
def _login(user) -> bool:
    """Login dengan akun milik user; coba sampai 3 kali. Token disimpan di user dan dipakai ulang."""
    lg = AUTH.login
    path, kwargs = build_login_request(SCENARIO, user.cred)
    for _ in range(3):
        with _request(user, lg.method, path, _name("auth_login", user), kwargs) as resp:
            if resp.status_code == 0:
                token, problem = None, str(getattr(resp, "error", None) or "koneksi gagal")
                resp.failure(problem)
            else:
                token, problem = check_login_response(lg, resp)
                resp.failure(problem) if problem else resp.success()
        if not problem:
            user.token, user.logged, user.token_at = token, True, time.time()
            AUTH_STATS["logins"] += 1
            return True
        gevent.sleep(1)
    AUTH_STATS["login_failures"] += 1
    user.next_login = time.time() + 5  # jangan menghajar endpoint login terus-menerus
    return False


def _ensure_login(user):
    if time.time() < user.next_login:
        return
    every = AUTH.refresh_every_seconds
    stale = bool(every) and user.logged and time.time() - user.token_at >= every
    if not user.logged or stale:
        _login(user)


# ---------- request ----------
def _send(user, ep, name, path, kwargs, retry):
    use_auth = USE_AUTH and ep.auth
    kw = {**kwargs, "headers": {**kwargs["headers"], **auth_headers(AUTH, user.token)}} if use_auth else kwargs
    stat = THROTTLE.setdefault(name, {"throttled": 0, "ok": 0, "first_at": None, "retry_after": None})
    relogin = False
    with _request(user, ep.method, path, name, kw) as resp:
        if resp.status_code == 0:  # koneksi gagal / timeout
            resp.failure(str(getattr(resp, "error", None) or "koneksi gagal"))
            return
        if retry and use_auth and resp.status_code in AUTH.refresh_on_status and resp.status_code not in ep.expect_status:
            AUTH_STATS["refreshes"] += 1  # token kedaluwarsa itu wajar: bukan error, login ulang lalu ulangi sekali
            resp.success()
            relogin = True
        elif is_throttled(ep, resp):  # kena kuota: bukan error, tetapi dicatat
            stat["throttled"] += 1
            if stat["first_at"] is None:
                stat["first_at"] = stat["ok"]
            stat["retry_after"] = resp.headers.get("Retry-After") or stat["retry_after"]
            resp.success()
        else:
            problem = check_response(ep, resp)
            if not problem:
                values, problem = extract_values(ep, resp)
                user.vars.update(values)
            if problem:
                resp.failure(problem)
            else:
                stat["ok"] += 1
                resp.success()
    if relogin:
        user.logged = False
        if _login(user):
            _send(user, ep, name, path, kwargs, retry=False)


def _make_task(ep):
    source = SOURCES[ep.name]

    def task_fn(user):
        user = getattr(user, "user", user)  # di dalam TaskSet (flow: sequence) argumennya TaskSet, bukan user
        if USE_AUTH and ep.auth:
            _ensure_login(user)
        name = _name(ep.name, user)
        missing = missing_vars(NEEDS[ep.name], user.vars)
        if missing:
            # request tidak dikirim karena URL/body akan rusak; dicatat sebagai kegagalan agar terlihat di laporan
            user.environment.events.request.fire(
                request_type=ep.method, name=name, response_time=0, response_length=0, response=None, context={},
                exception=RuntimeError(f"variabel {missing} belum ada (extract dari endpoint sebelumnya gagal/belum jalan)"))
            return
        path, kwargs = build_request(SCENARIO, ep, {**source.next(), **user.vars})
        _send(user, ep, name, path, kwargs, retry=True)

    task_fn.__name__ = f"task_{ep.name}"
    return task_fn


if SCENARIO.flow == "sequence":
    class Journey(SequentialTaskSet):
        """Tiap user menjalankan semua endpoint aktif berurutan sesuai daftar, lalu mengulang dari awal."""
        tasks = [_make_task(e) for e in ENDPOINTS]

    _TASKS = [Journey]
else:
    _TASKS = {_make_task(e): e.weight for e in ENDPOINTS}


class DynamicUser(FastHttpUser if FAST else HttpUser):
    host = SCENARIO.host
    wait_time = between(SCENARIO.wait_min, SCENARIO.wait_max)
    tasks = _TASKS
    # atribut FastHttpUser (diabaikan HttpUser)
    insecure = not SCENARIO.verify_tls
    network_timeout = connection_timeout = _MAX_TIMEOUT

    def on_start(self):
        n = next(_user_counter)
        self.route, proxies = pick_route(SCENARIO.proxy, n, PROXY_URLS, _proxy_rr)
        if FAST:
            if proxies:  # proxy FastHttpSession diatur per client, jadi client dibuat ulang untuk user ini
                self.client = FastHttpSession(
                    base_url=self.host, request_event=self.environment.events.request, user=self,
                    insecure=self.insecure, network_timeout=_MAX_TIMEOUT, connection_timeout=_MAX_TIMEOUT,
                    **proxy_parts(proxies["https"]))
        else:
            # trust_env=False: "tanpa proxy" benar-benar direct, env HTTP(S)_PROXY diabaikan
            self.client.trust_env = False
            self.client.proxies = proxies or {}
            self.client.verify = SCENARIO.verify_tls
        self.token, self.logged, self.token_at, self.next_login = None, False, 0.0, 0.0
        self.vars = {}  # nilai hasil extract milik user ini
        self.cred = pick_credential(AUTH.login, n) if USE_AUTH else {}
        if USE_AUTH:
            _login(self)  # login sekali di awal; token dipakai ulang oleh semua task


if STAGES:
    class StagesShape(LoadTestShape):
        """Pola beban bertahap dari scenario.shape (step/ramp/spike/custom)."""

        def tick(self):
            t, acc = self.get_run_time(), 0.0
            for st in STAGES:
                acc += st.duration
                if t < acc:
                    return st.users, st.spawn_rate or SCENARIO.shape.spawn_rate
            return None


# ---------- statistik live ----------
livestats.install(throttle=THROTTLE, auth=AUTH_STATS if USE_AUTH else None)
