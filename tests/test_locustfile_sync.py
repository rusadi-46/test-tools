"""Update locustfile dari sumber tetap: penyamaran nilai internal, penolakan, backup, dan API."""
import json

import pytest
from fastapi.testclient import TestClient

from stresstest import app as app_mod
from stresstest import custom, locustfile_sync as sync
from stresstest.__main__ import _update_locustfiles

SRC = '''"""Uji. Contoh TICKET_ID_LAIN="sukha:7002"."""
import os
from locust import HttpUser, tag, task

HOST = os.getenv("LOCUST_HOST", "http://api.internal.test")
PROXY_URL = os.getenv("PROXY_URL", "http://10.1.2.3:3128")
REDIS_HOST = os.getenv("REDIS_HOST", "10.1.2.4")
REDIS_PASSWORD = os.getenv("REDIS_PASSWORD", "")
LOKAL = "127.0.0.1"
CH = {"pwa": {"ticket_id": 7001}, "sukha": {"ticket_id": 7002}}


class U(HttpUser):
    @tag("baru")
    @task
    def one(self):
        pass
'''
OLD = SRC.replace('"baru"', '"lama"')


@pytest.fixture
def lf(tmp_path, monkeypatch):
    folder = tmp_path / "locustfiles"
    folder.mkdir()
    (tmp_path / "asal.py").write_text(SRC, encoding="utf-8")
    (folder / "a.py").write_text(OLD, encoding="utf-8")
    (folder / "sources.json").write_text(json.dumps({"a.py": "asal.py"}), encoding="utf-8")
    monkeypatch.setattr(custom, "LOCUSTFILE_DIR", folder)
    monkeypatch.setenv("STRESS_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("STRESS_API_TOKEN", raising=False)
    return tmp_path


def test_update_overwrites_sanitized_and_keeps_backup(lf):
    r = sync.update("a.py")
    text = (lf / "locustfiles/a.py").read_text(encoding="utf-8")
    assert (r["changed"], r["tags_added"], r["tags_removed"]) == (True, ["baru"], ["lama"])
    for secret in ("internal.test", "10.1.2", "7001", "7002"):
        assert secret not in text
    assert '"ticket_id": 1002' in text and "sukha:1002" in text and "127.0.0.1" in text
    assert (lf / "data/locustfile-backup/a.py.bak").read_text(encoding="utf-8") == OLD
    assert sync.update("a.py")["changed"] is False
    assert sorted(p.name for p in (lf / "locustfiles").iterdir()) == ["a.py", "sources.json"]


@pytest.mark.parametrize("src,msg", [
    ("def rusak(:\n", "tidak valid"),
    ("print('x')\n", "bukan locustfile"),
    ("", "bukan locustfile"),
    (SRC + 'X = "10.9.9.9"\n', "alamat internal"),
    (SRC + 'X = "http://api.internal.test/x"\n', "alamat internal"),
    (SRC.replace('"REDIS_PASSWORD", ""', '"REDIS_PASSWORD", "isi"'), "REDIS_PASSWORD"),
])
def test_bad_source_leaves_old_file(lf, src, msg):
    (lf / "asal.py").write_text(src, encoding="utf-8")
    with pytest.raises(custom.CustomError, match=msg):
        sync.update("a.py")
    assert (lf / "locustfiles/a.py").read_text(encoding="utf-8") == OLD


def test_missing_or_unregistered_source(lf):
    (lf / "asal.py").unlink()
    with pytest.raises(custom.CustomError, match="tidak ditemukan"):
        sync.update("a.py")
    with pytest.raises(custom.CustomError, match="belum diatur"):
        sync.update("b.py")
    with pytest.raises(custom.CustomError, match="nama file"):
        sync.update("../a.py")


def test_broken_old_file_can_be_replaced(lf):
    (lf / "locustfiles/a.py").write_text("def rusak(:\n", encoding="utf-8")
    assert sync.update("a.py")["changed"] is True


def test_api_update(lf, monkeypatch):
    c = TestClient(app_mod.app)
    assert c.get("/api/locustfiles").json()[0]["updatable"] is True
    monkeypatch.setattr(app_mod.manager, "_active", "abc")
    assert c.post("/api/locustfiles/a.py/update").status_code == 409
    assert (lf / "locustfiles/a.py").read_text(encoding="utf-8") == OLD
    monkeypatch.setattr(app_mod.manager, "_active", None)
    assert c.post("/api/locustfiles/a.py/update").json()["changed"] is True
    assert c.post("/api/locustfiles/b.py/update").status_code == 400
    monkeypatch.setenv("STRESS_API_TOKEN", "t")
    assert c.post("/api/locustfiles/a.py/update").status_code == 401


def test_cli(lf, capsys):
    assert _update_locustfiles(None) == 0
    assert "tag baru: baru" in capsys.readouterr().out
    assert _update_locustfiles("b.py") == 1
