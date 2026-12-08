"""Sync Exact Online on this PC (Belgian IP) and push each client database to the server.

Invantive Bridge Online refuses requests from the US server (HTTP 451, itgenwed010), so for now this PC does the
sync, like AmbuMetric does for Ambuweb. Started by Windows Task Scheduler at logon and every 2 hours; does the real
work at most once per MIN_INTERVAL, other runs exit immediately.

    python tools/pc_sync.py           # normal run (skips if recently synced)
    python tools/pc_sync.py --force   # sync now regardless

Logins: secrets/invantive.json (one entry per client) and/or the INVANTIVE_* lines in .env, which belong to the
client named in INVANTIVE_KLANT (default: praevisio). Logins never leave this PC; only the synced data does.
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import traceback
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fin import config  # noqa: E402  (also loads .env)
from fin.exact import sync  # noqa: E402

SSH_HOST = "vps"                      # alias in ~/.ssh/config
REMOTE_TMP = "/var/lib/fin/import-tmp"
REMOTE_BACKUPS = "/var/lib/fin/backups"
MIN_INTERVAL = timedelta(hours=12)
LOCAL_BACKUPS = config.DATA_DIR / "server-backups"   # off-site copy of the server's app database (accounts)
KEEP_LOCAL = 7
STATE = config.DATA_DIR / "pc_sync_laatste.txt"
LOG = config.DATA_DIR / "logs" / "pc_sync.log"
SSH_OPTS = ["-o", "BatchMode=yes", "-o", "ConnectTimeout=20"]
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def log(msg: str) -> None:
    LOG.parent.mkdir(parents=True, exist_ok=True)
    line = f"{datetime.now():%Y-%m-%d %H:%M:%S} {msg}"
    with LOG.open("a", encoding="utf-8") as f:
        f.write(line + "\n")
    if sys.stdout:
        print(line)


def run(cmd: list[str]) -> str:
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=600, creationflags=NO_WINDOW)
    if r.returncode != 0:
        raise RuntimeError(f"{' '.join(cmd[:2])} mislukt ({r.returncode}): {(r.stderr or r.stdout).strip()[-500:]}")
    return r.stdout.strip()


def logins() -> dict[str, dict]:
    out = json.loads(config.SECRETS_FILE.read_text(encoding="utf-8")) if config.SECRETS_FILE.exists() else {}
    env = {"odata_url": os.environ.get("INVANTIVE_ODATA_URL"), "user": os.environ.get("INVANTIVE_USER"),
           "password": os.environ.get("INVANTIVE_PASSWORD")}
    if all(env.values()):
        out.setdefault(os.environ.get("INVANTIVE_KLANT", "praevisio"), env)
    return out


def recently_synced() -> bool:
    try:
        last = datetime.fromisoformat(STATE.read_text().strip())
    except (OSError, ValueError):
        return False
    return datetime.now() - last < MIN_INTERVAL


def snapshot(db: Path, dest: Path) -> None:
    src, dst = sqlite3.connect(db), sqlite3.connect(dest)
    try:
        src.backup(dst)
    finally:
        src.close()
        dst.close()


def push_to_server(slug: str, db: Path) -> str:
    """Upload a consistent copy; the server checks it and swaps it in (fin import-db)."""
    remote = f"{REMOTE_TMP}/{slug}.sqlite"
    with tempfile.TemporaryDirectory(prefix=f"fin-{slug}-") as tmp:
        copy = Path(tmp) / f"{slug}.sqlite"
        snapshot(db, copy)
        run(["ssh", *SSH_OPTS, SSH_HOST, f"install -d -o fin -g fin -m 700 {REMOTE_TMP} && rm -f {remote}"])
        run(["scp", "-q", *SSH_OPTS, str(copy), f"{SSH_HOST}:{remote}"])
    try:
        return run(["ssh", *SSH_OPTS, SSH_HOST, f"chown fin:fin {remote} && fin import-db {slug} {remote}"])
    finally:
        run(["ssh", *SSH_OPTS, SSH_HOST, f"rm -f {remote}"])


def sync_all() -> bool:
    ok = True
    accounts = logins()
    if not accounts:
        log("geen Invantive-login in .env of secrets/invantive.json")
        return False
    for slug, s in accounts.items():
        try:
            db = config.client_db(slug)
            good, detail = sync.run(str(db), s["odata_url"], s["user"], s["password"])
            log(f"[{slug}] exact: {'ok' if good else 'MISLUKT'}: {detail[:300]}")
            ok = ok and good
            # pushed even after a failed sync: the server then shows the failure and keeps the previous data
            log(f"[{slug}] server: {push_to_server(slug, db)}")
        except Exception as e:  # noqa: BLE001 - log every failure, continue with the next client
            ok = False
            log(f"[{slug}] FOUT: {type(e).__name__}: {e}")
            log(traceback.format_exc().strip().replace("\n", " | ")[-1500:])
    return ok


def pull_backup() -> None:
    """Copy the newest server backup of the app database to this PC, so a lost server does not mean lost accounts."""
    newest = run(["ssh", *SSH_OPTS, SSH_HOST, f"ls -1t {REMOTE_BACKUPS}/fin-*.db.gz 2>/dev/null | head -1"])
    if not newest:
        log("backup: nog geen backup op de server")
        return
    LOCAL_BACKUPS.mkdir(parents=True, exist_ok=True)
    dest = LOCAL_BACKUPS / Path(newest).name
    if not dest.exists():
        run(["scp", "-q", *SSH_OPTS, f"{SSH_HOST}:{newest}", str(dest)])
        log(f"backup: {dest.name} gekopieerd")
    for old in sorted(LOCAL_BACKUPS.glob("fin-*.db.gz"))[:-KEEP_LOCAL]:
        old.unlink()


def main() -> None:
    a = argparse.ArgumentParser()
    a.add_argument("--force", action="store_true")
    args = a.parse_args()
    if not args.force and recently_synced():
        return
    log("sync gestart")
    if sync_all():
        STATE.parent.mkdir(parents=True, exist_ok=True)
        STATE.write_text(datetime.now().isoformat(timespec="seconds"))
        log("sync klaar")
    else:
        log("sync niet volledig gelukt; volgende poging bij de volgende trigger")
    try:
        pull_backup()
    except Exception as e:  # noqa: BLE001
        log(f"backup: FOUT: {type(e).__name__}: {e}")


if __name__ == "__main__":
    main()
