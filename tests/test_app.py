"""Access tests for the web app: two-step login is required, and a client sees only its own data.

Run: python tests/test_app.py   (uses a temporary data folder; needs httpx for FastAPI's TestClient)
"""
import os
import sqlite3
import sys
import tempfile
import time
from pathlib import Path

TMP = tempfile.mkdtemp()
os.environ.update({"FIN_DATA_DIR": TMP, "FIN_DB": os.path.join(TMP, "fin.db"), "FIN_CLIENT_DIR": os.path.join(TMP, "klanten"),
                   "FIN_SESSION_SECRET": "test", "FIN_COOKIE_SECURE": "0"})
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402

from fin import accounts, config, totp  # noqa: E402
from fin.app import app  # noqa: E402
from fin.db import connect, init_db  # noqa: E402
from test_loader import build_db, fixture_raw  # noqa: E402

PW = "een lang testwachtwoord"
ORIGIN = {"origin": "http://testserver"}


def setup():
    init_db()
    with connect() as conn:
        for slug, naam in (("a", "Klant A BV"), ("b", "Klant B BV")):
            conn.execute("INSERT OR IGNORE INTO klanten (slug, naam) VALUES (?, ?)", (slug, naam))
        ids = {r["slug"]: r["id"] for r in conn.execute("SELECT id, slug FROM klanten")}
        for email, rol, klant, secret in (("a@a.test", "klant", ids["a"], totp.new_secret()),
                                          ("nieuw@a.test", "klant", ids["a"], None),
                                          ("admin@p.test", "admin", None, totp.new_secret())):
            conn.execute("INSERT OR REPLACE INTO users (email, pw_hash, klant_id, rol, totp_secret) VALUES (?,?,?,?,?)",
                         (email, accounts.hash_password(PW), klant, rol, secret))
    for slug in ("a", "b"):
        config.CLIENT_DIR.mkdir(parents=True, exist_ok=True)
        src = build_db(fixture_raw())
        Path(src).replace(config.client_db(slug))
        con = sqlite3.connect(config.client_db(slug))      # last successful sync long ago: stale
        with con:
            con.execute("INSERT INTO sync_log VALUES ('2026-01-01T00:00:00+00:00', '2026-01-01T00:01:00+00:00', 'ok', 'test')")
        con.close()


def secret_of(email):
    with connect() as conn:
        return conn.execute("SELECT totp_secret FROM users WHERE email = ?", (email,)).fetchone()[0]


def login(email, with_code=True):
    c = TestClient(app)
    r = c.post("/login", data={"email": email, "password": PW}, follow_redirects=False)
    if with_code and "stap=code" in r.headers["location"]:
        code = totp._code(secret_of(email), int(time.time() // totp.STAP))
        r = c.post("/login/code", data={"code": code}, follow_redirects=False)
        assert r.headers["location"] == "/", r.headers["location"]
    return c


def test_wrong_password():
    c = TestClient(app)
    r = c.post("/login", data={"email": "a@a.test", "password": "fout fout fout"}, follow_redirects=False)
    assert "fout=1" in r.headers["location"]
    assert c.get("/api/me").status_code == 401


def test_password_alone_is_not_enough():
    c = login("a@a.test", with_code=False)
    assert c.get("/api/me").status_code == 401          # only the second step is pending


def test_two_step_setup_required_before_data():
    c = login("nieuw@a.test")
    assert c.get("/api/me").json()["tweestap"] is False
    assert c.get("/api/dashboard?klant=a").status_code == 403


def test_client_sees_only_own_data():
    c = login("a@a.test")
    assert [k["slug"] for k in c.get("/api/me").json()["klanten"]] == ["a"]
    r = c.get("/api/dashboard?klant=a&jaar=2026&tot=2")
    assert r.status_code == 200 and r.json()["ytd"]["revenue"] == 1500.0
    assert c.get("/api/dashboard?klant=b").status_code == 403
    assert c.get("/api/admin/klanten").status_code == 403


def test_admin_sees_all_and_changes_options():
    c = login("admin@p.test")
    assert {k["slug"] for k in c.get("/api/me").json()["klanten"]} == {"a", "b"}
    assert c.get("/api/dashboard?klant=b").status_code == 200
    assert c.put("/api/admin/klanten/a/opties", json={"opties": ["618_personeel"]}).status_code == 403  # no origin
    assert c.put("/api/admin/klanten/a/opties", json={"opties": ["618_personeel"]}, headers=ORIGIN).status_code == 200
    assert c.get("/api/dashboard?klant=a").json()["meta"]["opties"]
    assert c.put("/api/admin/klanten/a/opties", json={"opties": []}, headers=ORIGIN).status_code == 200


def test_health_reports_stale_sync():
    r = TestClient(app).get("/health")
    assert r.status_code == 503 and r.json()["klanten_verouderd"] == 2   # the test syncs are from 2026-01-01
    assert "Klant A BV" not in r.text and '"a"' not in r.text                # counts only, no client names


if __name__ == "__main__":
    setup()
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
