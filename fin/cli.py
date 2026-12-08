"""Management commands.

    python -m fin.cli add-klant praevisio "Praevisio BV"
    python -m fin.cli add-user naam@klant.be --klant praevisio [--rol klant|admin] [--password-stdin]
    python -m fin.cli sync praevisio          # one client, login from the secrets file
    python -m fin.cli sync-all                # every client in the secrets file (nightly timer)
    python -m fin.cli import-db praevisio <file>  # client database synced on the PC (tools/pc_sync.py)
    python -m fin.cli opties praevisio 618_personeel   # client-specific account mapping (no options = standard)
    python -m fin.cli make-demo               # fictitious client 'demo' for previews
    python -m fin.cli 2fa-uit naam@klant.be   # lost phone: set up two-step login again at next login
    python -m fin.cli backup                  # app database (users, clients) to the backup folder
"""
from __future__ import annotations

import argparse
import datetime as dt
import getpass
import gzip
import json
import os
import re
import shutil
import sqlite3
import sys

from . import accounts, config, demo
from .db import connect, init_db, log
from .exact import kpi, sync


def _klant(conn, slug: str):
    row = conn.execute("SELECT * FROM klanten WHERE slug = ?", (slug,)).fetchone()
    if not row:
        sys.exit(f"Onbekende klant: {slug}. Maak hem aan met add-klant.")
    return row


def cmd_add_klant(a):
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,40}", a.slug):
        sys.exit("Korte naam: kleine letters, cijfers en '-'")
    with connect() as conn:
        conn.execute("INSERT INTO klanten (slug, naam) VALUES (?, ?) ON CONFLICT (slug) DO UPDATE SET naam = excluded.naam",
                     (a.slug, a.naam))
    print(f"Klant {a.slug} ({a.naam}) opgeslagen.")


def cmd_add_user(a):
    with connect() as conn:
        klant_id = None
        if a.rol != "admin":
            if not a.klant:
                sys.exit("--klant is verplicht voor rol klant")
            klant_id = _klant(conn, a.klant)["id"]
        pw = sys.stdin.readline().lstrip("﻿").rstrip("\r\n") if a.password_stdin else getpass.getpass("Wachtwoord: ")
        try:
            accounts.check_password(pw, a.email)
        except accounts.Fout as e:
            sys.exit(e.tekst)
        naam = " ".join(x for x in (a.voornaam, a.achternaam) if x) or None
        conn.execute(
            "INSERT INTO users (email, naam, voornaam, achternaam, pw_hash, klant_id, rol) VALUES (?,?,?,?,?,?,?) "
            "ON CONFLICT (email) DO UPDATE SET pw_hash=excluded.pw_hash, klant_id=excluded.klant_id, rol=excluded.rol, "
            "naam=COALESCE(excluded.naam, naam), voornaam=COALESCE(excluded.voornaam, voornaam), "
            "achternaam=COALESCE(excluded.achternaam, achternaam)",
            (a.email, naam, a.voornaam, a.achternaam, accounts.hash_password(pw), klant_id, a.rol))
        log(conn, klant_id, "cli", "gebruiker opgeslagen", f"{a.email} ({a.rol})")
    print(f"Gebruiker {a.email} ({a.rol}) opgeslagen. Bij de eerste aanmelding stelt hij tweestapsverificatie in.")


def _secrets() -> dict:
    if not config.SECRETS_FILE.exists():
        return {}
    return json.loads(config.SECRETS_FILE.read_text(encoding="utf-8"))


def _env_login() -> dict | None:
    """Local development: one Invantive login in .env (INVANTIVE_ODATA_URL, _USER, _PASSWORD)."""
    s = {"odata_url": os.environ.get("INVANTIVE_ODATA_URL"), "user": os.environ.get("INVANTIVE_USER"),
         "password": os.environ.get("INVANTIVE_PASSWORD")}
    return s if all(s.values()) else None


def _sync_one(slug: str, s: dict) -> bool:
    for key in ("odata_url", "user", "password"):
        if not s.get(key):
            print(f"{slug}: '{key}' ontbreekt in {config.SECRETS_FILE}", file=sys.stderr)
            return False
    t0 = dt.datetime.now()
    ok, detail = sync.run(str(config.client_db(slug)), s["odata_url"], s["user"], s["password"])
    secs = (dt.datetime.now() - t0).total_seconds()
    print(f"{slug}: {'ok' if ok else 'MISLUKT'} in {secs:.0f} s: {detail}", file=sys.stdout if ok else sys.stderr)
    return ok


def cmd_sync(a):
    with connect() as conn:
        _klant(conn, a.slug)
    s = _secrets().get(a.slug) or _env_login()
    if not s:
        sys.exit(f"Geen Invantive-login voor {a.slug} in {config.SECRETS_FILE} of in .env (INVANTIVE_...)")
    sys.exit(0 if _sync_one(a.slug, s) else 1)


def cmd_sync_all(a):
    secrets = _secrets()  # server: every client in the secrets file (.env holds at most one local login)
    with connect() as conn:
        slugs = [r["slug"] for r in conn.execute("SELECT slug FROM klanten WHERE slug <> ?", (demo.SLUG,))]
    results = [_sync_one(slug, secrets[slug]) for slug in slugs if slug in secrets]
    missing = [slug for slug in slugs if slug not in secrets]
    if missing:
        print("Zonder login in het secrets-bestand (niet gesynchroniseerd): " + ", ".join(missing), file=sys.stderr)
    sys.exit(0 if all(results) else 1)  # a failure shows in journalctl, the dashboard and /health


def cmd_import_db(a):
    with connect() as conn:
        k = _klant(conn, a.slug)
    try:
        summary = sync.install_copy(a.file, config.client_db(a.slug))
    except (ValueError, sqlite3.DatabaseError) as e:
        sys.exit(f"{a.slug}: niet ingelezen: {e}")
    with connect() as conn:
        log(conn, k["id"], "pc", "gegevens ingelezen", summary)
    print(f"{a.slug}: ingelezen, {summary}")


def cmd_opties(a):
    bad = [o for o in a.opties if o not in kpi.OPTIONAL_OVERRIDES]
    if bad:
        sys.exit(f"Onbekende optie(s): {', '.join(bad)}. Mogelijk: {', '.join(kpi.OPTIONAL_OVERRIDES)}")
    with connect() as conn:
        k = _klant(conn, a.slug)
        conn.execute("UPDATE klanten SET opties = ? WHERE id = ?", (json.dumps(sorted(set(a.opties))), k["id"]))
        log(conn, k["id"], "cli", "rekeningindeling gewijzigd", ", ".join(a.opties) or "standaard (MAR)")
    print(f"{a.slug}: {', '.join(a.opties) or 'standaard indeling (MAR)'}")


def cmd_make_demo(a):
    with connect() as conn:
        conn.execute("INSERT INTO klanten (slug, naam) VALUES (?, ?) ON CONFLICT (slug) DO NOTHING", (demo.SLUG, demo.NAAM))
    print("Demo: " + demo.make())


def cmd_2fa_uit(a):
    with connect() as conn:
        row = conn.execute("SELECT id, klant_id FROM users WHERE email = ?", (a.email,)).fetchone()
        if not row:
            sys.exit(f"Onbekende gebruiker: {a.email}")
        conn.execute("UPDATE users SET totp_secret = NULL, totp_laatste = NULL WHERE id = ?", (row["id"],))
        log(conn, row["klant_id"], "cli", "tweestapsverificatie uitgezet (opnieuw instellen)", a.email)
    print(f"Tweestapsverificatie van {a.email} staat uit; bij de volgende aanmelding stelt hij ze opnieuw in.")


def cmd_backup(a):
    """App database only: client databases are rebuilt from Exact by the next sync."""
    config.BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    tmp = config.BACKUP_DIR / "fin-tmp.db"
    src, dst = sqlite3.connect(config.DB_PATH), sqlite3.connect(tmp)
    try:
        src.backup(dst)
        if dst.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            sys.exit("Backup mislukt: integriteitscontrole")
    finally:
        src.close()
        dst.close()
    out = config.BACKUP_DIR / f"fin-{dt.date.today().isoformat()}.db.gz"
    with open(tmp, "rb") as f, gzip.open(out, "wb") as g:
        shutil.copyfileobj(f, g)
    tmp.unlink()
    for old in sorted(config.BACKUP_DIR.glob("fin-*.db.gz"))[:-config.BACKUP_DAYS]:
        old.unlink()
    print(f"Backup: {out}")


def main() -> None:
    init_db()
    p = argparse.ArgumentParser(prog="fin")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("add-klant"); s.add_argument("slug"); s.add_argument("naam"); s.set_defaults(fn=cmd_add_klant)
    s = sub.add_parser("add-user")
    s.add_argument("email"); s.add_argument("--klant"); s.add_argument("--voornaam"); s.add_argument("--achternaam")
    s.add_argument("--rol", choices=["admin", "klant"], default="klant")
    s.add_argument("--password-stdin", action="store_true", help="lees het wachtwoord van stdin")
    s.set_defaults(fn=cmd_add_user)
    s = sub.add_parser("sync"); s.add_argument("slug"); s.set_defaults(fn=cmd_sync)
    s = sub.add_parser("sync-all"); s.set_defaults(fn=cmd_sync_all)
    s = sub.add_parser("import-db"); s.add_argument("slug"); s.add_argument("file"); s.set_defaults(fn=cmd_import_db)
    s = sub.add_parser("opties"); s.add_argument("slug"); s.add_argument("opties", nargs="*"); s.set_defaults(fn=cmd_opties)
    s = sub.add_parser("make-demo"); s.set_defaults(fn=cmd_make_demo)
    s = sub.add_parser("2fa-uit"); s.add_argument("email"); s.set_defaults(fn=cmd_2fa_uit)
    s = sub.add_parser("backup"); s.set_defaults(fn=cmd_backup)
    a = p.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
