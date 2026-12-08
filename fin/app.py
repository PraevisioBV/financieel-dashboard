"""Web app: login, access per client, dashboard API and static frontend.

Run locally:  uvicorn fin.app:app --reload --port 8810

Access: a 'klant' user sees only their own client; an 'admin' (Praevisio) sees every client.
Two-step login is required for everyone: the dashboard shows confidential financial data.
"""
from __future__ import annotations

import datetime as dt
import json
import secrets
import sqlite3
import time
from collections import defaultdict, deque
from urllib.parse import urlparse

import bcrypt
from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from . import accounts, config, qr, totp
from .db import connect, init_db, log
from .exact import kpi

WEB = config.BASE_DIR / "web"
SESSION_MAX_AGE = 12 * 3600

if not config.SESSION_SECRET:
    print("WAARSCHUWING: FIN_SESSION_SECRET niet gezet; tijdelijke sleutel gebruikt (sessies vervallen bij herstart).")

app = FastAPI(title=config.APP_NAME, docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(GZipMiddleware, minimum_size=1000)
app.add_middleware(SessionMiddleware, secret_key=config.SESSION_SECRET or secrets.token_urlsafe(32),
                   session_cookie="fin", max_age=SESSION_MAX_AGE, same_site="lax", https_only=config.COOKIE_SECURE)

CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
       "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")


@app.middleware("http")
async def security_headers(request: Request, call_next):
    resp = await call_next(request)
    resp.headers["Content-Security-Policy"] = CSP
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "same-origin"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Cache-Control"] = "no-store" if request.url.path.startswith("/api/") else "no-cache"
    return resp


@app.on_event("startup")
def _startup():
    init_db()


app.mount("/static", StaticFiles(directory=WEB), name="static")


# ---------------------------------------------------------------- auth
_failures: dict[str, deque] = defaultdict(deque)
MAX_FAILURES, WINDOW = 5, 15 * 60
_DUMMY_HASH = bcrypt.hashpw(b"dummy-password", bcrypt.gensalt()).decode()
STAP2_GELDIG = 5 * 60  # seconds to enter the code after the password


def _client_ip(request: Request) -> str:
    # Behind nginx the real client IP is in X-Real-IP (set by our own proxy config).
    return request.headers.get("x-real-ip") or (request.client.host if request.client else "?")


def _blocked(ip: str) -> bool:
    q = _failures[ip]
    while q and q[0] < time.time() - WINDOW:
        q.popleft()
    return len(q) >= MAX_FAILURES


def _pw_version(pw_hash: str) -> str:
    return pw_hash[-12:]  # part of the bcrypt hash: changes with every new password


def current_user(request: Request):
    uid = request.session.get("uid")
    if not uid:
        return None
    with connect() as conn:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
    # a password change (here or via the CLI) ends every other session of that user
    if not row or request.session.get("pwv") != _pw_version(row["pw_hash"]):
        request.session.clear()
        return None
    return dict(row)


def require_user(request: Request, account_only: bool = False) -> dict:
    """account_only=True: endpoints of the user's own account, also reachable before two-step login is set up."""
    u = current_user(request)
    if not u:
        raise HTTPException(401, "Niet aangemeld")
    if not account_only and not u.get("totp_secret"):
        raise HTTPException(403, "Stel eerst tweestapsverificatie in via Mijn account: dat is verplicht.")
    return u


def _same_origin(request: Request) -> None:
    """Refuse state-changing requests sent from another website (CSRF)."""
    origin = request.headers.get("origin")
    if not origin or urlparse(origin).netloc != request.headers.get("host"):
        raise HTTPException(403, "Ongeldige herkomst van het verzoek")


async def _body(request: Request) -> dict:
    try:
        body = await request.json()
    except ValueError:
        raise HTTPException(400, "Ongeldige gegevens")
    if not isinstance(body, dict):
        raise HTTPException(400, "Ongeldige gegevens")
    return body


def _sign_in(request: Request, uid: int, pw_hash: str) -> None:
    request.session.clear()
    request.session["uid"] = uid
    request.session["pwv"] = _pw_version(pw_hash)
    with connect() as conn:
        conn.execute("UPDATE users SET laatste_login = CURRENT_TIMESTAMP WHERE id = ?", (uid,))


@app.get("/login")
def login_page(request: Request):
    if current_user(request):
        return RedirectResponse("/", 303)
    return FileResponse(WEB / "login.html")


@app.post("/login")
def login(request: Request, email: str = Form(...), password: str = Form(...)):
    ip = _client_ip(request)
    if _blocked(ip):
        return RedirectResponse("/login?fout=geblokkeerd", 303)
    with connect() as conn:
        row = conn.execute("SELECT id, pw_hash, totp_secret FROM users WHERE email = ?", (email.strip(),)).fetchone()
    # Always run bcrypt so response time does not reveal whether the e-mail exists.
    ok = bcrypt.checkpw(password.encode(), (row["pw_hash"] if row else _DUMMY_HASH).encode())
    if not (row and ok):
        _failures[ip].append(time.time())
        return RedirectResponse("/login?fout=1", 303)
    if row["totp_secret"]:
        # password correct, second step still to do: remember only who, and since when (signed session cookie)
        request.session.clear()
        request.session.update({"stap2_uid": row["id"], "stap2_t": time.time(), "stap2_pwv": _pw_version(row["pw_hash"])})
        return RedirectResponse("/login?stap=code", 303)
    _failures.pop(ip, None)
    _sign_in(request, row["id"], row["pw_hash"])  # first login: the app shows only the two-step setup
    return RedirectResponse("/", 303)


@app.post("/login/code")
def login_code(request: Request, code: str = Form(...)):
    ip = _client_ip(request)
    if _blocked(ip):
        request.session.clear()
        return RedirectResponse("/login?fout=geblokkeerd", 303)
    uid, t0 = request.session.get("stap2_uid"), request.session.get("stap2_t") or 0
    if not uid or time.time() - t0 > STAP2_GELDIG:
        request.session.clear()
        return RedirectResponse("/login?fout=verlopen", 303)
    with connect() as conn:
        row = conn.execute("SELECT id, pw_hash, totp_secret, totp_laatste FROM users WHERE id = ?", (uid,)).fetchone()
        if not row or not row["totp_secret"] or request.session.get("stap2_pwv") != _pw_version(row["pw_hash"]):
            request.session.clear()
            return RedirectResponse("/login?fout=verlopen", 303)
        stap = totp.verify(row["totp_secret"], code, row["totp_laatste"])
        if stap is None:
            _failures[ip].append(time.time())
            return RedirectResponse("/login?stap=code&fout=code", 303)
        # only the request that records this step wins (no reuse of the same code in parallel)
        if conn.execute("UPDATE users SET totp_laatste = ? WHERE id = ? AND COALESCE(totp_laatste, -1) < ?",
                        (stap, uid, stap)).rowcount != 1:
            return RedirectResponse("/login?stap=code&fout=code", 303)
    _failures.pop(ip, None)
    _sign_in(request, row["id"], row["pw_hash"])
    return RedirectResponse("/", 303)


@app.post("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/login", 303)


# ---------------------------------------------------------------- own account
@app.post("/api/wachtwoord")
async def api_change_password(request: Request):
    u = require_user(request, account_only=True)
    _same_origin(request)
    ip = _client_ip(request)
    if _blocked(ip):
        raise HTTPException(429, "Te veel mislukte pogingen. Probeer het over 15 minuten opnieuw.")
    b = await _body(request)
    huidig, nieuw = str(b.get("huidig") or ""), str(b.get("nieuw") or "")
    if not bcrypt.checkpw(huidig.encode(), u["pw_hash"].encode()):
        _failures[ip].append(time.time())
        raise HTTPException(400, "Je huidige wachtwoord klopt niet")
    if nieuw == huidig:
        raise HTTPException(400, "Kies een ander wachtwoord dan het huidige")
    try:
        accounts.check_password(nieuw, u["email"])
    except accounts.Fout as e:
        raise HTTPException(e.status, e.tekst)
    pw_hash = accounts.hash_password(nieuw)
    with connect() as conn:
        conn.execute("UPDATE users SET pw_hash = ? WHERE id = ?", (pw_hash, u["id"]))
        log(conn, u["klant_id"], u["email"], "eigen wachtwoord gewijzigd", u["email"])
    request.session["pwv"] = _pw_version(pw_hash)  # this session stays signed in, all others end
    return {"ok": True}


@app.put("/api/naam")
async def api_eigen_naam(request: Request):
    u = require_user(request, account_only=True)
    _same_origin(request)
    b = await _body(request)
    try:
        vn, an = accounts.naamdeel(b.get("voornaam")), accounts.naamdeel(b.get("achternaam"))
    except accounts.Fout as e:
        raise HTTPException(e.status, e.tekst)
    if not (vn and an):
        raise HTTPException(400, "Vul je voornaam en achternaam in")
    with connect() as conn:
        conn.execute("UPDATE users SET voornaam = ?, achternaam = ?, naam = ? WHERE id = ?", (vn, an, f"{vn} {an}", u["id"]))
    return {"voornaam": vn, "achternaam": an, "naam": f"{vn} {an}"}


@app.post("/api/2fa/start")
def api_2fa_start(request: Request):
    """New key, kept in the session until the user proves the app works with a first code."""
    u = require_user(request, account_only=True)
    _same_origin(request)
    if u.get("totp_secret"):
        raise HTTPException(400, "Tweestapsverificatie staat al aan")
    s = totp.new_secret()
    request.session["2fa_nieuw"] = s
    link = totp.uri(s, u["email"])
    return {"sleutel": totp.groepen(s), "uri": link, "qr": qr.svg_data_uri(link)}


@app.post("/api/2fa/aan")
async def api_2fa_aan(request: Request):
    u = require_user(request, account_only=True)
    _same_origin(request)
    b = await _body(request)
    s = request.session.get("2fa_nieuw")
    if not s:
        raise HTTPException(400, "Begin opnieuw met 'Instellen'")
    stap = totp.verify(s, b.get("code"))
    if stap is None:
        raise HTTPException(400, "Deze code klopt niet. Controleer of de tijd op je telefoon juist staat en probeer de volgende code.")
    with connect() as conn:
        conn.execute("UPDATE users SET totp_secret = ?, totp_laatste = ? WHERE id = ?", (s, stap, u["id"]))
        log(conn, u["klant_id"], u["email"], "tweestapsverificatie aangezet", u["email"])
    request.session.pop("2fa_nieuw", None)
    return {"ok": True}


# ---------------------------------------------------------------- pages & data
@app.get("/")
def index(request: Request):
    if not current_user(request):
        return RedirectResponse("/login", 303)
    return FileResponse(WEB / "index.html")


def _allowed_clients(conn, user: dict) -> list[dict]:
    if user["rol"] == "admin":
        rows = conn.execute("SELECT * FROM klanten ORDER BY naam").fetchall()
    else:
        rows = conn.execute("SELECT * FROM klanten WHERE id = ?", (user["klant_id"],)).fetchall()
    return [dict(r) for r in rows]


def _opties(k: dict) -> list[str]:
    try:
        return [o for o in json.loads(k.get("opties") or "[]") if o in kpi.OPTIONAL_OVERRIDES]
    except ValueError:
        return []


def mapping_for(k: dict) -> dict[str, str]:
    m: dict[str, str] = {}
    for o in _opties(k):
        m.update(kpi.OPTIONAL_OVERRIDES[o][0])
    return m


@app.get("/api/me")
def me(request: Request):
    u = require_user(request, account_only=True)
    with connect() as conn:
        klanten = _allowed_clients(conn, u)
    return {"email": u["email"], "naam": u["naam"], "voornaam": u.get("voornaam"), "achternaam": u.get("achternaam"),
            "rol": u["rol"], "min_pw": accounts.MIN_PW, "tweestap": bool(u.get("totp_secret")), "app": config.APP_NAME,
            "klanten": [{"slug": k["slug"], "naam": k["naam"]} for k in klanten]}


@app.get("/api/dashboard")
def api_dashboard(request: Request, klant: str, jaar: int | None = None, tot: int | None = None,
                  bedrijf: int | None = None):
    u = require_user(request)
    with connect() as conn:
        allowed = {k["slug"]: k for k in _allowed_clients(conn, u)}
    if klant not in allowed:
        raise HTTPException(403, "Geen toegang tot deze klant")
    k = allowed[klant]
    if tot is not None and not 1 <= tot <= kpi.PERIODS:
        raise HTTPException(400, "Ongeldige periode")
    path = config.client_db(k["slug"])
    meta = {"klant": k["naam"], "slug": k["slug"], "opties": [kpi.OPTIONAL_OVERRIDES[o][1] for o in _opties(k)]}
    if not path.exists():
        return {"empty": True, "meta": meta, "sync": None}
    data = kpi.payload(str(path), jaar, tot, mapping_for(k), bedrijf)
    data["meta"] = meta
    return JSONResponse(data)


# ---------------------------------------------------------------- admin (Praevisio)
def _admin(request: Request) -> dict:
    u = require_user(request)
    if u["rol"] != "admin":
        raise HTTPException(403, "Enkel voor Praevisio")
    return u


def _client_status(k: dict) -> dict:
    path = config.client_db(k["slug"])
    if not path.exists():
        return {"sync": None, "bedrijven": 0, "jaren": []}
    con = sqlite3.connect(path)
    try:
        return {"sync": kpi.sync_status(con),
                "bedrijven": con.execute("SELECT COUNT(*) FROM divisions").fetchone()[0],
                "jaren": [y for (y,) in con.execute("SELECT DISTINCT financial_year FROM transaction_lines "
                                                    "WHERE financial_year IS NOT NULL ORDER BY 1")]}
    finally:
        con.close()


@app.get("/api/admin/klanten")
def api_admin_klanten(request: Request):
    _admin(request)
    with connect() as conn:
        klanten = [dict(r) for r in conn.execute("SELECT * FROM klanten ORDER BY naam")]
        users = [dict(r) for r in conn.execute("SELECT email, naam, rol, klant_id, totp_secret IS NOT NULL tweestap, "
                                               "laatste_login FROM users ORDER BY email")]
        logboek = [dict(r) for r in conn.execute(
            "SELECT l.tijdstip, k.naam klant, l.door, l.actie, l.betreft FROM logboek l "
            "LEFT JOIN klanten k ON k.id = l.klant_id ORDER BY l.id DESC LIMIT 50")]
    out = []
    for k in klanten:
        mine = [x for x in users if x["klant_id"] == k["id"]]
        out.append({"slug": k["slug"], "naam": k["naam"], "opties": _opties(k), **_client_status(k),
                    "gebruikers": [{"email": x["email"], "naam": x["naam"], "tweestap": bool(x["tweestap"]),
                                    "laatste_login": x["laatste_login"]} for x in mine]})
    return {"klanten": out,
            "opties": [{"key": key, "label": label} for key, (_, label) in kpi.OPTIONAL_OVERRIDES.items()],
            "admins": [{"email": x["email"], "naam": x["naam"], "tweestap": bool(x["tweestap"]),
                        "laatste_login": x["laatste_login"]} for x in users if x["rol"] == "admin"],
            "logboek": logboek}


@app.put("/api/admin/klanten/{slug}/opties")
async def api_admin_opties(request: Request, slug: str):
    u = _admin(request)
    _same_origin(request)
    b = await _body(request)
    opties = b.get("opties")
    if not isinstance(opties, list) or any(o not in kpi.OPTIONAL_OVERRIDES for o in opties):
        raise HTTPException(400, "Ongeldige opties")
    with connect() as conn:
        k = conn.execute("SELECT id FROM klanten WHERE slug = ?", (slug,)).fetchone()
        if not k:
            raise HTTPException(404, "Onbekende klant")
        conn.execute("UPDATE klanten SET opties = ? WHERE id = ?", (json.dumps(sorted(set(opties))), k["id"]))
        log(conn, k["id"], u["email"], "rekeningindeling gewijzigd",
            ", ".join(kpi.OPTIONAL_OVERRIDES[o][1] for o in opties) or "standaard (MAR)")
    return {"ok": True}


# ---------------------------------------------------------------- monitoring
@app.get("/health")
def health():
    """For an uptime monitor: 200 when the site works and every client's last sync succeeded within
    kpi.STALE_HOURS, 503 otherwise. Reveals only counts, never client names."""
    try:
        with connect() as conn:
            klanten = [dict(r) for r in conn.execute("SELECT slug FROM klanten WHERE slug <> 'demo'")]
        oud = sum(1 for k in klanten if (_client_status(k)["sync"] or {"stale": True})["stale"])
    except Exception:  # noqa: BLE001
        return JSONResponse({"status": "fout", "reden": "database"}, 503)
    if oud:
        return JSONResponse({"status": "verouderd", "klanten_verouderd": oud, "klanten": len(klanten)}, 503)
    return {"status": "ok", "klanten": len(klanten), "tijd": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")}
