"""Nightly sync: Exact Online (through Invantive Bridge Online OData4) into a local SQLite store per client.

The app calls run() with the client's credentials from the secrets file (see fin/cli.py).
Run on its own (for testing), with configuration from environment variables only:
    INVANTIVE_ODATA_URL   e.g. https://bridge-online.invantive.com/<database-segment>/odata4
    INVANTIVE_USER        Invantive Cloud user (email)
    INVANTIVE_PASSWORD    its password
    DASHBOARD_DB          path of the SQLite file (default: dashboard.sqlite)

    python -m fin.exact.sync

Each run reloads every table inside one transaction, so a failed run leaves the previous data intact.
"""
from __future__ import annotations

import base64
import datetime as dt
import json
import os
import shutil
import sqlite3
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent

# Entity sets and the columns we keep. The loader asks Invantive only for these columns.
TABLES = {
    "divisions": ("ExactOnlineREST.System.SystemDivisions@eol", ["Code", "Description", "Currency"]),
    "gl_accounts": ("ExactOnlineREST.Incremental.GLAccountsIncremental@eol",
                    ["ID", "Division", "Code", "Description", "BalanceType"]),
    "relations": ("ExactOnlineREST.Incremental.AccountsIncremental@eol",
                  ["ID", "Division", "Code", "Name", "IsSupplier"]),
    "transaction_lines": ("ExactOnlineREST.Incremental.TransactionLinesIncremental@eol",
                          ["ID", "Division", "Date", "FinancialYear", "FinancialPeriod", "GLAccount", "Account",
                           "JournalCode", "Type", "AmountDC", "InvoiceNumber", "DueDate"]),
    "ar_open": ("ExactOnlineXML.XML.AROutstandingItems@eol",
                ["OUTSTANDINGITEMS_AR_ACCOUNT_CODE_ATTR", "OUTSTANDINGITEMS_AR_ACCOUNT_NAME", "INVOICEDATE", "DUEDATE",
                 "INVOICEAMTDC", "OUTSTANDINGAMTDC", "DAYS_OVERDUE", "DIVISION_CODE"]),
    "ap_open": ("ExactOnlineXML.XML.APOutstandingItems@eol",
                ["OUTSTANDINGITEMS_AP_ACCOUNT_CODE_ATTR", "OUTSTANDINGITEMS_AP_ACCOUNT_NAME", "INVOICEDATE", "DUEDATE",
                 "INVOICEAMTDC", "OUTSTANDINGAMTDC", "DAYS_OVERDUE", "DIVISION_CODE"]),
}

# Exact drops its authorisation after 30 days without use; Invantive then answers with this code.
EXACT_AUTH_EXPIRED = "itgeneor559"
# Invantive Bridge Online refuses requests from outside its service area (e.g. a US server): HTTP 451.
GEO_BLOCKED = "itgenwed010"


class ODataClient:
    def __init__(self, base_url: str, user: str, password: str, pause: float = 1.0, retries: int = 3):
        self.base = base_url.rstrip("/") + "/"
        self.auth = "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()
        self.pause = pause
        self.retries = retries

    def _get(self, url: str) -> dict:
        last = None
        for attempt in range(self.retries):
            req = urllib.request.Request(url, headers={"Authorization": self.auth, "Accept": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=900) as r:
                    return json.load(r)
            except urllib.error.HTTPError as e:
                body = e.read()[:2000].decode("utf8", "replace")
                # 4xx other than 429 will not get better by retrying (bad login, expired Exact authorisation).
                if e.code != 429 and e.code < 500:
                    raise RuntimeError(f"HTTP {e.code} on {url.split('?')[0]}: {body}") from None
                last = f"HTTP {e.code}: {body}"
            except urllib.error.URLError as e:
                last = str(e)
            time.sleep(self.pause * (2 ** attempt) * 5)
        raise RuntimeError(f"giving up on {url.split('?')[0]}: {last}")

    def rows(self, entity: str, select: list[str] | None = None) -> list[dict]:
        query = ("?$select=" + ",".join(select)) if select else ""
        url = self.base + urllib.parse.quote(entity) + query
        out: list[dict] = []
        while url:
            page = self._get(url)
            out.extend(page.get("value", []))
            url = page.get("@odata.nextLink")
            time.sleep(self.pause)
        return out


def _date(value) -> str | None:
    return value[:10] if value else None


def transform(raw: dict[str, list[dict]]) -> dict[str, list[tuple]]:
    """Turn raw OData rows into rows for schema.sql. Pure function, tested offline."""
    out: dict[str, list[tuple]] = {}
    out["divisions"] = [(r["Code"], r.get("Description"), r.get("Currency")) for r in raw["divisions"]]
    out["gl_accounts"] = [(r["ID"], r.get("Division"), (r.get("Code") or "").strip(), r.get("Description"),
                           r.get("BalanceType")) for r in raw["gl_accounts"]]
    out["relations"] = [(r["ID"], r.get("Division"), (r.get("Code") or "").strip(), r.get("Name"),
                         1 if r.get("IsSupplier") else 0) for r in raw["relations"]]
    out["transaction_lines"] = [(
        r["ID"], r.get("Division"), _date(r.get("Date")), r.get("FinancialYear"), r.get("FinancialPeriod"),
        r.get("GLAccount"), r.get("Account"), r.get("JournalCode"), r.get("Type"), r.get("AmountDC") or 0.0,
        r.get("InvoiceNumber"), _date(r.get("DueDate"))) for r in raw["transaction_lines"]]
    items = []
    for kind, key in (("AR", "ar_open"), ("AP", "ap_open")):
        p = f"OUTSTANDINGITEMS_{kind}_ACCOUNT_"
        for r in raw[key]:
            # OUTSTANDINGAMTDC is filled for a partly paid invoice; otherwise INVOICEAMTDC holds the open amount.
            amount = r.get("OUTSTANDINGAMTDC")
            if amount is None:
                amount = r.get("INVOICEAMTDC") or 0.0
            items.append((kind, r.get("DIVISION_CODE"), (r.get(p + "CODE_ATTR") or "").strip(), r.get(p + "NAME"),
                          _date(r.get("INVOICEDATE")), _date(r.get("DUEDATE")), amount, r.get("DAYS_OVERDUE")))
    out["open_items"] = items
    return out


INSERTS = {
    "divisions": "INSERT INTO divisions VALUES (?,?,?)",
    "gl_accounts": "INSERT INTO gl_accounts VALUES (?,?,?,?,?)",
    "relations": "INSERT INTO relations VALUES (?,?,?,?,?)",
    "transaction_lines": "INSERT INTO transaction_lines VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
    "open_items": "INSERT INTO open_items VALUES (?,?,?,?,?,?,?,?)",
}


def store(db_path: str, rows: dict[str, list[tuple]]) -> None:
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(db_path)
    try:
        con.executescript((HERE / "schema.sql").read_text())
        with con:  # one transaction: all tables replaced, or none
            for table, sql in INSERTS.items():
                con.execute(f"DELETE FROM {table}")
                con.executemany(sql, rows[table])
    finally:
        con.close()


def log(db_path: str, started: str, status: str, detail: str) -> None:
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(db_path)
    try:
        con.executescript((HERE / "schema.sql").read_text())
        with con:
            con.execute("INSERT INTO sync_log VALUES (?,?,?,?)", (started, _now(), status, detail))
    finally:
        con.close()


def _now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def explain(error: str) -> str:
    """A readable first line for the dashboard and the log; the raw error follows it."""
    if EXACT_AUTH_EXPIRED in error:
        return ("Exact-autorisatie verlopen (30 dagen niet gebruikt). Invantive Cloud > database > datacontainer 'eol' "
                "> Refresh Authorization, daarna aanmelden bij Exact. | " + error)
    if "HTTP 401" in error:
        return "Invantive weigert de login (gebruiker of wachtwoord). | " + error
    if GEO_BLOCKED in error:
        return ("Invantive levert niet in dit land (IP-adres buiten het servicegebied): synchroniseer vanaf de pc "
                "(tools/pc_sync.py) of een server in de EU. | " + error)
    return error


REQUIRED_TABLES = {"divisions", "gl_accounts", "relations", "transaction_lines", "open_items", "sync_log"}


def install_copy(src: str | Path, dst: str | Path) -> str:
    """Replace a client database with a copy synced elsewhere (the PC), after checking it.

    The copy is checked first (SQLite integrity, all tables present, at least one sync logged) and then swapped in
    atomically: a request that is reading the old file keeps reading it, the next one opens the new one.
    Returns a summary of the last sync in the copy.
    """
    src, dst = Path(src), Path(dst)
    con = sqlite3.connect(f"file:{src}?mode=ro", uri=True)
    try:
        if con.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("bestand is beschadigd (integriteitscontrole)")
        tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        if REQUIRED_TABLES - tables:
            raise ValueError("geen klantdatabase: ontbrekende tabellen " + ", ".join(sorted(REQUIRED_TABLES - tables)))
        last = con.execute("SELECT finished_at, status FROM sync_log ORDER BY rowid DESC LIMIT 1").fetchone()
        if not last:
            raise ValueError("geen synchronisatie in het bestand")
        lines = con.execute("SELECT COUNT(*) FROM transaction_lines").fetchone()[0]
    finally:
        con.close()
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.name + ".nieuw")
    shutil.copyfile(src, tmp)
    os.replace(tmp, dst)
    return f"laatste synchronisatie {last[0]} ({last[1]}), {lines} boekingslijnen"


def run(db_path: str, url: str, user: str, password: str, client: ODataClient | None = None) -> tuple[bool, str]:
    """One full sync. Always writes a sync_log row; returns (ok, detail)."""
    started = _now()
    try:
        client = client or ODataClient(url, user, password)
        raw = {key: client.rows(entity, cols) for key, (entity, cols) in TABLES.items()}
        rows = transform(raw)
        store(db_path, rows)
        detail = ", ".join(f"{k} {len(v)}" for k, v in rows.items())
        log(db_path, started, "ok", detail)
        return True, detail
    except Exception as e:  # noqa: BLE001  the log line is what the dashboard shows as "last sync failed"
        detail = explain(str(e))[:2000]
        log(db_path, started, "error", detail)
        return False, detail


def main() -> int:
    ok, detail = run(os.environ.get("DASHBOARD_DB", "dashboard.sqlite"), os.environ["INVANTIVE_ODATA_URL"],
                     os.environ["INVANTIVE_USER"], os.environ["INVANTIVE_PASSWORD"])
    print(("sync ok: " if ok else "sync failed: ") + detail, file=sys.stdout if ok else sys.stderr)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
