"""Scenario YAML diedit bebas oleh tim: isian yang salah harus ditolak dengan pesan jelas saat validasi,
bukan lolos lalu gagal saat run, dan API tidak boleh membalas 500."""
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from stresstest.app import app
from stresstest.config import ScenarioError, load_scenario, parse_scenario
from stresstest.runtime import build_request

ROOT = Path(__file__).resolve().parent.parent
BASE = "host: http://x.test\nendpoints:\n  - {name: a, path: /}\n"


@pytest.mark.parametrize("path", sorted((ROOT / "scenarios").glob("*.yaml")), ids=lambda p: p.name)
def test_semua_scenario_di_repo_valid(path):
    load_scenario(path)


def test_tanggal_tanpa_kutip_jadi_string_dan_body_bisa_dikirim():
    s = parse_scenario("host: http://x.test\nendpoints: [{name: a, method: POST, path: /, "
                       "payload: {body: {tgl: 2026-12-09, jam: 2026-12-09 10:00:00}}}]")
    assert s.endpoints[0].payload.body == {"tgl": "2026-12-09", "jam": "2026-12-09 10:00:00"}
    _, kw = build_request(s, s.endpoints[0], {})
    json.dumps(kw["json"])


def test_key_ganda_ditolak_dengan_nomor_baris():
    with pytest.raises(ScenarioError, match=r"key 'host' ditulis lebih dari sekali.*baris 4"):
        parse_scenario(BASE + "host: http://y.test")


def test_merge_key_yaml_boleh_ditimpa():
    s = parse_scenario("host: http://x.test\nendpoints: [&ep {name: a, path: /}, {<<: *ep, name: b, path: /b}]")
    assert [(e.name, e.path) for e in s.endpoints] == [("a", "/"), ("b", "/b")]


def test_inf_ditolak():
    with pytest.raises(ScenarioError, match="wait_max"):
        parse_scenario(BASE + "wait_max: .inf")


def test_cek_db_tulis_dan_perintah_redis_berbahaya_ditolak_saat_validasi():
    with pytest.raises(ScenarioError, match="checks.0"):
        parse_scenario(BASE + "checks: [{type: db, name: c, connection: d, query: 'DELETE FROM a'}]")
    with pytest.raises(ScenarioError, match="FLUSHALL"):
        parse_scenario(BASE + "checks: [{type: redis, name: c, connection: r, command: FLUSHALL}]")


RUSAK = [
    "", "- a", "42", "host: [unclosed", "host: x\n\tendpoints: 1",
    "host: http://x.test\nendpoints:", "host: http://x.test\nendpoints: {a: 1}", "host: http://x.test\nendpoints: [a]",
    BASE + "headers: abc", BASE + "1: x", BASE + "~: x", BASE + "host: http://y.test",
    "host: http://x.test\nendpoints: [{name: a, path: /, payload: {mode: items, items: [1]}}]",
    BASE + "auth: {type: login, login: {path: /l, credentials: [a]}}",
    BASE + "shape: {type: custom, stages: [1]}", BASE + "checks: [abc]", BASE + "watch: abc",
    BASE + "watch_db: {connection: d, queries: [abc]}", BASE + "thresholds: {max_p95_ms: .nan}",
]


@pytest.mark.parametrize("yaml_text", RUSAK)
def test_api_tidak_pernah_500_untuk_yaml_rusak(yaml_text):
    c = TestClient(app, raise_server_exceptions=False)
    assert c.post("/api/scenario/validate", json={"scenario": yaml_text}).status_code == 400
    assert c.post("/api/scenario/parse", json={"scenario": yaml_text}).status_code in (200, 400)
