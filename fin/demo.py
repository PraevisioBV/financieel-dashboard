"""Fictitious demo client for previews and screenshots: 'Demo BV' (plus a small second company).

Every customer, supplier and amount is made up. The rows have the shape Invantive returns and go through
the same sync.transform/store as real data, so the demo exercises the real loader and KPI code.
"""
from __future__ import annotations

import datetime as dt
import random

from . import config
from .exact import sync

SLUG, NAAM = "demo", "Demo BV"


def _raw(today: dt.date, seed: int = 7) -> dict:
    rnd = random.Random(seed)
    raw: dict[str, list] = {k: [] for k in sync.TABLES}
    raw["divisions"] = [{"Code": 101, "Description": "Demo BV", "Currency": "EUR"},
                        {"Code": 102, "Description": "Demo Vastgoed BV", "Currency": "EUR"}]
    gl = {}

    def acc(div, code, desc, bt):
        gid = f"gl-{div}-{code}"
        gl[(div, code)] = gid
        raw["gl_accounts"].append({"ID": gid, "Division": div, "Code": f"  {code}", "Description": desc, "BalanceType": bt})

    for div in (101, 102):
        for code, desc, bt in [
            ("100000", "Geplaatst kapitaal", "B"), ("240900", "Afschrijvingen materieel", "B"),
            ("400000", "Handelsdebiteuren", "B"), ("440000", "Leveranciers", "B"),
            ("550000", "Bank zichtrekening", "B"), ("551000", "Bank spaarrekening", "B"),
            ("700000", "Omzet advies", "W"), ("700100", "Omzet opleidingen", "W"),
            ("610000", "Huur kantoor", "W"), ("611000", "Onderhoud en herstellingen", "W"),
            ("612500", "Software en licenties", "W"), ("613000", "Erelonen boekhouder", "W"),
            ("614000", "Publiciteit", "W"), ("615000", "Reis- en verplaatsingskosten", "W"),
            ("618000", "Bezoldiging bestuurders", "W"), ("620000", "Bezoldigingen bedienden", "W"),
            ("621000", "Sociale lasten", "W"), ("630000", "Afschrijvingen", "W"),
            ("640000", "Andere bedrijfskosten", "W"), ("657000", "Bankkosten", "W"),
        ]:
            acc(div, code, desc, bt)

    rel = {}

    def relation(div, name, supplier):
        rid = f"rel-{div}-{len(rel)}"
        rel[(div, name)] = rid
        raw["relations"].append({"ID": rid, "Division": div, "Code": f"   {len(rel)}", "Name": name, "IsSupplier": supplier})
        return rid

    customers = [("Klant Alfa", 5600), ("Klant Bravo", 2600), ("Klant Charlie", 1900), ("Klant Delta", 1400),
                 ("Klant Echo", 900), ("Klant Foxtrot", 650), ("Klant Golf", 480), ("Klant Hotel", 360),
                 ("Klant India", 270), ("Klant Juliet", 180), ("Klant Kilo", 120)]
    for name, _ in customers:
        relation(101, name, False)
    suppliers = ["Verhuurder kantoor", "Softwareleverancier", "Boekhoudkantoor", "Drukkerij (fictief)",
                 "Reisbureau (fictief)", "Onderhoudsfirma"]
    for name in suppliers:
        relation(101, name, True)
    relation(102, "Huurder Lima", False)

    n = [0]
    open_items = {"AR": [], "AP": []}

    def line(div, date, code, amount, relname=None, typ=90, due=None):
        n[0] += 1
        raw["transaction_lines"].append({
            "ID": f"tl-{n[0]}", "Division": div, "Date": f"{date.isoformat()}T00:00:00Z", "FinancialYear": date.year,
            "FinancialPeriod": 0 if typ == 10 else date.month, "GLAccount": gl[(div, code)],
            "Account": rel.get((div, relname)) if relname else None, "JournalCode": str(typ), "Type": typ,
            "AmountDC": round(amount, 2), "InvoiceNumber": n[0] if typ in (20, 30) else None,
            "DueDate": f"{due.isoformat()}T00:00:00Z" if due else None})

    def invoice(div, kind, date, code, amount, relname, pay_after, term=30):
        """Sales (AR) or purchase (AP) invoice, paid pay_after days later (or still open today)."""
        due = date + dt.timedelta(days=term)
        ledger, sign = ("400000", 1) if kind == "AR" else ("440000", -1)
        line(div, date, code, -sign * amount, relname, typ=20 if kind == "AR" else 30, due=due)
        line(div, date, ledger, sign * amount, relname, typ=20 if kind == "AR" else 30, due=due)
        paid = date + dt.timedelta(days=pay_after)
        if paid <= today:
            line(div, paid, ledger, -sign * amount, relname, typ=40)
            line(div, paid, "550000", sign * amount, typ=40)
        else:
            open_items[kind].append((div, relname, date, due, amount, (today - due).days))

    start = dt.date(2025, 1, 1)
    line(101, start, "550000", 38000, typ=10)
    line(101, start, "551000", 25000, typ=10)
    line(101, start, "100000", -63000, typ=10)
    line(102, start, "550000", 12000, typ=10)
    line(102, start, "100000", -12000, typ=10)

    month = start
    while month <= today:
        y, m = month.year, month.month
        growth = 1.0 + 0.12 * (y - 2025) + 0.01 * m
        season = 0.55 if m == 8 else 0.8 if m in (7, 12) else 1.0
        last_day = (dt.date(y + (m == 12), m % 12 + 1, 1) - dt.timedelta(days=1))
        for i, (name, base) in enumerate(customers):
            if i >= 9 and rnd.random() < 0.5:
                continue
            date = dt.date(y, m, min(last_day.day, 24 + i % 4))
            if date > today:
                continue
            amount = base * growth * season * rnd.uniform(0.75, 1.25)
            code = "700100" if i % 3 == 2 else "700000"
            late = 75 if name == "Klant Delta" and (y, m) >= (2026, 8) else 0   # one customer pays slowly lately
            invoice(101, "AR", date, code, amount, name, rnd.choice([18, 25, 30, 35, 45]) + late)

        def cost(day, code, amount, supplier=None, pay=20):
            date = dt.date(y, m, min(day, last_day.day))
            if date > today:
                return
            if supplier:
                invoice(101, "AP", date, code, amount, supplier, pay)
            else:
                line(101, date, code, amount)
                line(101, date, "550000", -amount, typ=40)

        cost(1, "610000", 1650, "Verhuurder kantoor", 5)
        cost(3, "612500", 420 * rnd.uniform(0.9, 1.1), "Softwareleverancier", 14)
        if m % 3 == 0:
            cost(10, "613000", 1350, "Boekhoudkantoor", 30)
        if rnd.random() < 0.6:
            # the printer is a slow case: some invoices stay open for months
            cost(12, "614000", rnd.uniform(300, 1600), "Drukkerij (fictief)", 120 if (y, m) >= (2026, 6) else 30)
        cost(15, "615000", rnd.uniform(200, 700), "Reisbureau (fictief)", 25)
        if rnd.random() < 0.3:
            cost(18, "611000", rnd.uniform(150, 900), "Onderhoudsfirma", 30)
        cost(25, "618000", 4200)
        cost(28, "620000", 3600 * (1.03 if y > 2025 else 1))
        cost(28, "621000", 1050 * (1.03 if y > 2025 else 1))
        if (y, m) >= (2026, 3):                             # a second employee from March 2026
            cost(28, "620000", 2500)
            cost(28, "621000", 720)
        cost(28, "640000", rnd.uniform(60, 220))
        cost(28, "657000", 18)
        dep = dt.date(y, m, last_day.day)
        if dep <= today:
            line(101, dep, "630000", 310)
            line(101, dep, "240900", -310)
        if m in (3, 9) and dt.date(y, m, 20) <= today:     # move money to the savings account
            line(101, dt.date(y, m, 20), "551000", 5000, typ=40)
            line(101, dt.date(y, m, 20), "550000", -5000, typ=40)
        rent = dt.date(y, m, 5)
        if rent <= today:                                   # second company: one tenant, little else
            invoice(102, "AR", rent, "700000", 1450, "Huurder Lima", 7 if m != 11 else 40)
            line(102, rent, "640000", 140)
            line(102, rent, "550000", -140, typ=40)
        month = dt.date(y + (m == 12), m % 12 + 1, 1)

    for kind in ("AR", "AP"):
        p = f"OUTSTANDINGITEMS_{kind}_ACCOUNT_"
        for div, relname, date, due, amount, days in open_items[kind]:
            code = next(r["Code"] for r in raw["relations"] if r["ID"] == rel[(div, relname)])
            raw["ar_open" if kind == "AR" else "ap_open"].append({
                p + "CODE_ATTR": code, p + "NAME": relname, "INVOICEDATE": f"{date.isoformat()}T00:00:00Z",
                "DUEDATE": f"{due.isoformat()}T00:00:00Z", "INVOICEAMTDC": round(amount, 2), "OUTSTANDINGAMTDC": None,
                "DAYS_OVERDUE": days, "DIVISION_CODE": div})
    return raw


class _DemoClient:
    def __init__(self, raw):
        self.by_entity = {entity: raw[key] for key, (entity, _) in sync.TABLES.items()}

    def rows(self, entity, select=None):
        return self.by_entity[entity]


def make(today: dt.date | None = None) -> str:
    """(Re)build the demo client's database. Returns the sync detail."""
    path = config.client_db(SLUG)
    ok, detail = sync.run(str(path), "", "", "", client=_DemoClient(_raw(today or dt.date.today())))
    if not ok:
        raise RuntimeError(detail)
    return detail
