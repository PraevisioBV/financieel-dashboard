"""Offline tests for the loader and KPI module, on made-up data.

Run: python tests/test_loader.py   (or python -m pytest tests)
Never put real client figures in here: this file is in the repository.
"""
import copy
import datetime as dt
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fin.exact import kpi, sync  # noqa: E402


def fixture_raw():
    gl = [("g700", "700000"), ("g610", "610000"), ("g618", "618000"), ("g630", "630000"), ("g550", "550000"),
          ("g400", "400000"), ("g440", "440000"), ("g690", "690000")]
    lines = []

    def add(i, year, period, gl_id, amount, rel=None):
        lines.append({"ID": f"t{i}", "Division": 1, "Date": f"{year}-{period:02d}-15T00:00:00Z", "FinancialYear": year,
                      "FinancialPeriod": period, "GLAccount": gl_id, "Account": rel, "JournalCode": "700", "Type": 20,
                      "AmountDC": amount, "InvoiceNumber": None, "DueDate": None})

    add(1, 2026, 1, "g700", -1000.0, "c1")   # revenue 1000 customer A
    add(2, 2026, 1, "g400", 1000.0, "c1")
    add(3, 2026, 2, "g700", -500.0, "c2")    # revenue 500 customer B
    add(4, 2026, 2, "g610", 300.0)           # services
    add(5, 2026, 2, "g630", 100.0)           # depreciation
    add(6, 2026, 2, "g550", 200.0)           # bank
    add(7, 2026, 2, "g440", -300.0, "s1")
    add(8, 2026, 2, "g690", 50.0)            # appropriation: excluded from P&L
    add(9, 2025, 1, "g700", -400.0, "c1")
    return {
        "divisions": [{"Code": 1, "Description": "TEST BV", "Currency": "EUR"}],
        "gl_accounts": [{"ID": i, "Division": 1, "Code": c, "Description": c, "BalanceType": "W"} for i, c in gl],
        "relations": [{"ID": "c1", "Division": 1, "Code": " 1", "Name": "Klant A", "IsSupplier": False},
                      {"ID": "c2", "Division": 1, "Code": " 2", "Name": "Klant B", "IsSupplier": False},
                      {"ID": "s1", "Division": 1, "Code": " 3", "Name": "Leverancier", "IsSupplier": True}],
        "transaction_lines": lines,
        "ar_open": [{"OUTSTANDINGITEMS_AR_ACCOUNT_CODE_ATTR": "1", "OUTSTANDINGITEMS_AR_ACCOUNT_NAME": "Klant A",
                     "INVOICEDATE": "2026-01-15T00:00:00Z", "DUEDATE": "2026-02-14T00:00:00Z", "INVOICEAMTDC": 1000.0,
                     "OUTSTANDINGAMTDC": None, "DAYS_OVERDUE": 45, "DIVISION_CODE": 1}],
        "ap_open": [{"OUTSTANDINGITEMS_AP_ACCOUNT_CODE_ATTR": "3", "OUTSTANDINGITEMS_AP_ACCOUNT_NAME": "Leverancier",
                     "INVOICEDATE": "2026-02-15T00:00:00Z", "DUEDATE": "2026-03-15T00:00:00Z", "INVOICEAMTDC": 500.0,
                     "OUTSTANDINGAMTDC": 300.0, "DAYS_OVERDUE": -5, "DIVISION_CODE": 1}],
    }


def build_db(raw=None):
    path = os.path.join(tempfile.mkdtemp(), "t.sqlite")
    sync.store(path, sync.transform(raw or fixture_raw()))
    return path


def line(i, div, year, period, gl_id, amount, typ=20, rel=None):
    return {"ID": f"x{i}", "Division": div, "Date": f"{year}-{period:02d}-15T00:00:00Z", "FinancialYear": year,
            "FinancialPeriod": period, "GLAccount": gl_id, "Account": rel, "JournalCode": "90", "Type": typ,
            "AmountDC": amount, "InvoiceNumber": None, "DueDate": None}


# ---------------------------------------------------------------- from the original brief
def test_pl_and_subtotals():
    d = kpi.payload(build_db(), 2026, 2)
    assert d["ytd"]["revenue"] == 1500.0
    assert d["ytd"]["services"] == 300.0
    assert d["ytd"]["ebitda"] == 1200.0
    assert d["ytd"]["result"] == 1100.0          # 690 appropriation is not a cost
    assert d["ytd_previous_year"]["revenue"] == 400.0


def test_open_items_prefer_outstanding_amount():
    d = kpi.payload(build_db(), 2026, 2)
    assert d["payables"]["total"] == 300.0       # partially paid: outstanding 300, not invoice 500
    assert d["payables"]["ledger_440"] == 300.0
    assert d["receivables"]["d31_60"] == 1000.0
    assert d["receivables"]["overdue"] == 1000.0


def test_customers_and_cash():
    d = kpi.payload(build_db(), 2026, 2)
    assert [c["name"] for c in d["customers"]] == ["Klant A", "Klant B"]
    assert abs(d["customers"][0]["share"] - 0.6667) < 1e-4
    assert d["cash"]["total"] == 200.0


def test_mapping_override():
    d = kpi.payload(build_db(), 2026, 2, mapping={"618": "personnel"})
    assert d["ytd"].get("personnel") is None     # fixture has no 618 bookings; override must not invent any
    assert kpi.line_for("618000", {**kpi.DEFAULT_MAPPING, "618": "personnel"}) == "personnel"
    assert kpi.line_for("618000", kpi.DEFAULT_MAPPING) == "services"


# ---------------------------------------------------------------- added with the dashboard
def test_override_moves_618_to_personnel():
    raw = fixture_raw()
    raw["transaction_lines"].append(line(1, 1, 2026, 2, "g618", 250.0))
    d = kpi.payload(build_db(raw), 2026, 2, mapping={"618": "personnel"})
    assert d["ytd"]["personnel"] == 250.0 and d["ytd"]["services"] == 300.0
    d = kpi.payload(build_db(raw), 2026, 2)
    assert d["ytd"]["services"] == 550.0 and d["ytd"].get("personnel") is None


def test_divisions_are_kept_apart():
    raw = fixture_raw()
    raw["divisions"].append({"Code": 2, "Description": "ANDERE BV", "Currency": "EUR"})
    raw["gl_accounts"] += [{"ID": "h700", "Division": 2, "Code": "700000", "Description": "Omzet", "BalanceType": "W"},
                           {"ID": "h550", "Division": 2, "Code": "550000", "Description": "Bank", "BalanceType": "B"}]
    raw["transaction_lines"] += [line(1, 2, 2026, 1, "h700", -9000.0), line(2, 2, 2026, 1, "h550", 9000.0)]
    raw["ar_open"].append({**raw["ar_open"][0], "DIVISION_CODE": 2, "INVOICEAMTDC": 77.0})
    db = build_db(raw)
    one = kpi.payload(db, 2026, 2, division=1)
    two = kpi.payload(db, 2026, 2, division=2)
    assert one["ytd"]["revenue"] == 1500.0 and one["cash"]["total"] == 200.0 and one["receivables"]["total"] == 1000.0
    assert two["ytd"]["revenue"] == 9000.0 and two["cash"]["total"] == 9000.0 and two["receivables"]["total"] == 77.0
    assert [d["code"] for d in one["divisions"]] == [1, 2] and two["division"]["name"] == "ANDERE BV"


def test_balances_at_period_end_and_opening_balance_every_year():
    raw = fixture_raw()
    # 2025 starts with an opening balance of 1000 on the bank, 2026 again (Exact books it per year): 1000 + 500 = 1500
    raw["transaction_lines"] += [line(1, 1, 2025, 0, "g550", 1000.0, typ=10), line(2, 1, 2025, 6, "g550", 500.0),
                                 line(3, 1, 2026, 0, "g550", 1500.0, typ=10)]
    d = kpi.payload(build_db(raw), 2026, 2)
    assert d["cash"]["total"] == 1700.0                  # 1500 opening + 200 in period 2, not 1000 + 500 + 1500 + 200
    assert d["cash"]["total_start_of_year"] == 1500.0
    assert d["cash"]["total_previous_year"] == 1000.0    # end of period 2 of 2025
    assert kpi.payload(build_db(raw), 2026, 1)["cash"]["total"] == 1500.0


def test_opening_balance_only_once():
    raw = fixture_raw()
    raw["transaction_lines"] += [line(1, 1, 2025, 0, "g550", 1000.0, typ=10), line(2, 1, 2025, 6, "g550", 500.0)]
    assert kpi.payload(build_db(raw), 2026, 2)["cash"]["total"] == 1700.0  # 1000 + 500 carried into 2026, + 200


def test_no_balance_before_the_first_booking():
    d = kpi.payload(build_db(), 2026, 2)                 # first booking: 2025 period 1
    pts = [(p["year"], p["period"]) for p in d["cash"]["series"]["points"]]
    assert d["cash"]["series"]["total"][pts.index((2024, 12))] is None
    assert d["cash"]["series"]["total"][pts.index((2025, 1))] == 0.0
    assert d["cash"]["total_previous_year"] == 0.0 and d["receivables"]["ledger_400_previous_year"] == 0.0
    d = kpi.payload(build_db(), 2025, 1)
    assert d["cash"]["total_start_of_year"] is None and d["receivables"]["ledger_400_previous_year"] is None


def test_balances_today_when_the_most_recent_month_is_chosen():
    raw = fixture_raw()
    raw["transaction_lines"] += [{**line(1, 1, 2026, 3, "g550", 50.0), "Date": "2026-03-05T00:00:00Z"},
                                 {**line(2, 1, 2026, 3, "g550", 999.0), "Date": "2026-03-20T00:00:00Z"}]  # after today
    db, today = build_db(raw), dt.date(2026, 3, 10)
    d = kpi.payload(db, today=today)                     # default: up to February, the last complete month
    assert d["up_to_period"] == 2 and d["balances_date"] == "2026-03-10"
    assert d["cash"]["total"] == 250.0 and d["cash"]["accounts"][0]["balance"] == 250.0
    assert d["cash"]["series"]["total"][-1] == 200.0     # the chart stays at month ends
    assert d["cash"]["total_previous_year"] == 0.0       # 10 March 2025: books exist, no bank yet
    assert d["receivables"]["ledger_400"] == 1000.0 and d["payables"]["ledger_440"] == 300.0
    d = kpi.payload(db, 2026, 1, today=today)            # an older month: end of that month
    assert d["balances_date"] is None and d["cash"]["total"] == 0.0
    assert kpi.payload(db, 2025, 2, today=today)["balances_date"] is None


def test_year_with_only_future_bookings_is_not_offered():
    raw = fixture_raw()
    raw["transaction_lines"].append(line(1, 1, 2027, 3, "g610", 50.0, typ=86))   # accrual spread booked ahead
    d = kpi.payload(build_db(raw), today=dt.date(2026, 12, 8))
    assert d["years"] == [2026, 2025] and d["year"] == 2026


def test_comparison_only_with_a_complete_previous_period():
    d = kpi.payload(build_db(), 2026, 2)                 # books start 2025 period 1
    assert d["comparison"]["ytd_complete"] and not d["comparison"]["r12_complete"]
    assert not kpi.payload(build_db(), 2025, 2)["comparison"]["ytd_complete"]


def test_rolling_12_months_cross_the_year():
    raw = fixture_raw()
    raw["transaction_lines"].append(line(1, 1, 2025, 12, "g700", -600.0))
    d = kpi.payload(build_db(raw), 2026, 2)
    assert [(m["year"], m["period"]) for m in d["rolling12"]][:2] == [(2025, 3), (2025, 4)]
    assert d["rolling12_total"]["revenue"] == 2100.0     # 2025-12 (600) + 2026-1/2 (1500); 2025-1 is outside
    assert d["rolling12_previous_total"]["revenue"] == 400.0


def test_overdue_items_per_relation():
    d = kpi.payload(build_db(), 2026, 2)
    rel = d["receivables"]["relations"]
    assert rel[0]["name"] == "Klant A" and rel[0]["overdue"] == 1000.0 and rel[0]["max_days"] == 45
    assert d["receivables"]["overdue_items"][0]["days"] == 45
    assert d["payables"]["overdue_items"] == []          # not yet due


def test_customer_concentration_and_months():
    d = kpi.payload(build_db(), 2026, 2)
    s = d["customer_stats"]
    assert s["count"] == 2 and s["top5_share"] == 1.0 and abs(s["top1_share"] - 0.6667) < 1e-4
    assert d["customers_monthly"][0]["months"][:2] == [1000.0, 0.0]


def test_default_period_is_last_complete_month():
    d = kpi.payload(build_db(), today=dt.date(2026, 3, 10))
    assert d["year"] == 2026 and d["up_to_period"] == 2
    d = kpi.payload(build_db(), today=dt.date(2026, 2, 10))
    assert d["up_to_period"] == 1


class _FailingClient:
    def rows(self, entity, select=None):
        raise RuntimeError("HTTP 400 on https://example/odata4/x: itgeneor559 refresh token expired")


class _FakeClient:
    def __init__(self, raw):
        self.by_entity = {entity: raw[key] for key, (entity, _) in sync.TABLES.items()}

    def rows(self, entity, select=None):
        return self.by_entity[entity]


def test_failed_sync_keeps_data_and_explains_expired_exact_authorisation():
    db = os.path.join(tempfile.mkdtemp(), "t.sqlite")
    assert sync.run(db, "", "", "", client=_FakeClient(fixture_raw()))[0]
    ok, detail = sync.run(db, "", "", "", client=_FailingClient())
    assert not ok and detail.startswith("Exact-autorisatie verlopen")
    con = sqlite3.connect(db)
    assert con.execute("SELECT COUNT(*) FROM transaction_lines").fetchone()[0] == 9   # previous data intact
    st = kpi.sync_status(con)
    con.close()
    assert st["stale"] and st["last_status"] == "error" and st["last_ok"]


def test_sync_status_fresh_and_stale():
    db = os.path.join(tempfile.mkdtemp(), "t.sqlite")
    sync.run(db, "", "", "", client=_FakeClient(copy.deepcopy(fixture_raw())))
    con = sqlite3.connect(db)
    now = dt.datetime.now(dt.timezone.utc)
    assert not kpi.sync_status(con, now)["stale"]
    assert kpi.sync_status(con, now + dt.timedelta(hours=kpi.STALE_HOURS + 1))["stale"]
    con.close()


def test_copy_from_the_pc_is_checked_before_it_replaces_the_client_database():
    d = tempfile.mkdtemp()
    live, synced, other = (os.path.join(d, n) for n in ("live.sqlite", "pc.sqlite", "other.sqlite"))
    sync.run(live, "", "", "", client=_FakeClient(copy.deepcopy(fixture_raw())))
    raw = fixture_raw()
    raw["transaction_lines"].append(line(1, 1, 2026, 2, "g700", -100.0))
    sync.run(synced, "", "", "", client=_FakeClient(raw))
    assert "10 boekingslijnen" in sync.install_copy(synced, live)
    assert kpi.payload(live, 2026, 2)["ytd"]["revenue"] == 1600.0
    con = sqlite3.connect(other)
    con.execute("CREATE TABLE x (a)")
    con.close()
    for bad in (other, __file__):                         # not a client database / not SQLite at all
        try:
            sync.install_copy(bad, live)
            raise AssertionError("accepted " + bad)
        except (ValueError, sqlite3.DatabaseError):
            pass
    assert kpi.payload(live, 2026, 2)["ytd"]["revenue"] == 1600.0    # untouched by the refused copies
    assert not os.path.exists(live + ".nieuw")


def test_geo_block_is_explained():
    assert sync.explain("HTTP 451 ... itgenwed010 ...").startswith("Invantive levert niet in dit land")


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
