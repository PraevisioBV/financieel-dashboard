"""KPI calculations on the local store filled by sync.py.

Account mapping follows the Belgian minimum chart of accounts (MAR/PCMN) by account-code prefix.
A client-specific override can be passed as {prefix: line} and wins over the default (longest prefix first).

Every figure is for one Exact company (division): an Exact account can hold several companies.
Balances (cash, ledgers 40 and 44) are taken at the end of the chosen period, or today when the most recent month
is chosen (balances_date). Open items (ageing) exist only
as they stand today: Exact does not keep a history of them.

Usage: python -m fin.exact.kpi <db> [year] [up_to_period]  ->  prints the dashboard payload as JSON
"""
from __future__ import annotations

import datetime as dt
import json
import sqlite3
import sys
from collections import defaultdict

# Report lines of the P&L, in display order. sign = +1 means "credit is positive" (income).
PL_LINES = [
    ("revenue", "Omzet", +1),
    ("other_operating_income", "Andere bedrijfsopbrengsten", +1),
    ("goods", "Handelsgoederen en grondstoffen", -1),
    ("services", "Diensten en diverse goederen", -1),
    ("personnel", "Personeelskosten", -1),
    ("depreciation", "Afschrijvingen en waardeverminderingen", -1),
    ("other_operating_costs", "Andere bedrijfskosten", -1),
    ("financial_income", "Financiële opbrengsten", +1),
    ("financial_costs", "Financiële kosten", -1),
    ("nonrecurring_income", "Niet-recurrente opbrengsten", +1),
    ("nonrecurring_costs", "Niet-recurrente kosten", -1),
    ("taxes", "Belastingen op het resultaat", -1),
]
SIGN = {k: s for k, _, s in PL_LINES}
COST_LINES = ("goods", "services", "personnel", "depreciation", "other_operating_costs")

DEFAULT_MAPPING = {
    "70": "revenue", "71": "other_operating_income", "72": "other_operating_income",
    "73": "other_operating_income", "74": "other_operating_income",
    "60": "goods", "61": "services", "62": "personnel", "63": "depreciation", "64": "other_operating_costs",
    "65": "financial_costs", "66": "nonrecurring_costs", "75": "financial_income", "76": "nonrecurring_income",
    "67": "taxes", "77": "taxes",
    # 68/78 (untaxed reserves) and 69/79 (appropriation of result) stay out of the operating P&L.
}

# Overrides a client can switch on (stored per client in the app database).
OPTIONAL_OVERRIDES = {
    "618_personeel": ({"618": "personnel"}, "Bezoldiging bestuurders (618) onder personeelskosten"),
}

BUCKETS = [("not_due", "Niet vervallen", None, 0), ("d1_30", "1 tot 30 dagen", 1, 30),
           ("d31_60", "31 tot 60 dagen", 31, 60), ("d61_90", "61 tot 90 dagen", 61, 90),
           ("d90p", "Meer dan 90 dagen", 91, None)]

OPENING_BALANCE = 10  # Exact transaction type of an opening-balance entry
PERIODS = 12
STALE_HOURS = 25      # nightly sync: older than this (or failed) shows a warning


def line_for(code: str, mapping: dict[str, str]) -> str | None:
    for prefix in sorted(mapping, key=len, reverse=True):
        if code.startswith(prefix):
            return mapping[prefix]
    return None


def subtotals(p: dict[str, float]) -> dict[str, float]:
    g = lambda k: p.get(k, 0.0)  # noqa: E731
    operating_income = g("revenue") + g("other_operating_income")
    ebitda = operating_income - g("goods") - g("services") - g("personnel") - g("other_operating_costs")
    ebit = ebitda - g("depreciation")
    before_tax = ebit + g("financial_income") - g("financial_costs") + g("nonrecurring_income") - g("nonrecurring_costs")
    return {
        "gross_margin": g("revenue") - g("goods"),
        "operating_costs": sum(g(k) for k in COST_LINES),
        "ebitda": ebitda, "ebit": ebit, "result_before_tax": before_tax, "result": before_tax - g("taxes"),
    }


def _r(d: dict[str, float]) -> dict[str, float]:
    return {k: round(v, 2) for k, v in d.items()}


def with_subtotals(p: dict[str, float]) -> dict[str, float]:
    return {**_r(p), **_r(subtotals(p))}


def periods_back(year: int, period: int, n: int) -> list[tuple[int, int]]:
    """The n periods ending at (year, period), oldest first."""
    out, y, p = [], year, period
    for _ in range(n):
        out.append((y, p))
        y, p = (y, p - 1) if p > 1 else (y - 1, PERIODS)
    return out[::-1]


# ---------------------------------------------------------------- queries (all per division)
def divisions(con) -> list[dict]:
    return [{"code": c, "name": n, "currency": cur} for c, n, cur in
            con.execute("SELECT division, name, currency FROM divisions ORDER BY division")]


def years(con, division: int, today: dt.date) -> list[int]:
    """Financial years with at least one booking dated up to today. Exact books some entries ahead (e.g. accrual
    spreads, type 86): a year that holds only those is not offered."""
    return [y for (y,) in con.execute("SELECT DISTINCT financial_year FROM transaction_lines WHERE division = ? "
                                      "AND financial_year IS NOT NULL AND entry_date <= ? ORDER BY 1 DESC",
                                      (division, today.isoformat()))]


def last_period(con, division: int, year: int) -> int | None:
    return con.execute("SELECT MAX(financial_period) FROM transaction_lines WHERE division = ? AND financial_year = ? "
                       "AND COALESCE(entry_type, 0) <> ?", (division, year, OPENING_BALANCE)).fetchone()[0]


def pl_by_period(con, division: int, year: int, mapping: dict[str, str]) -> dict[int, dict[str, float]]:
    """{period: {line: amount}} with income and costs both as positive numbers."""
    out: dict[int, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    q = """SELECT t.financial_period, g.code, SUM(t.amount_dc) FROM transaction_lines t
           JOIN gl_accounts g ON g.id = t.gl_account WHERE t.division = ? AND t.financial_year = ? GROUP BY 1, 2"""
    for period, code, amount in con.execute(q, (division, year)):
        line = line_for(code, mapping)
        if line:
            out[period][line] += -amount if SIGN[line] > 0 else amount
    return out


def first_period(con, division: int) -> int | None:
    """year * 100 + period of the company's first booking."""
    return con.execute("SELECT MIN(financial_year * 100 + financial_period) FROM transaction_lines WHERE division = ?",
                       (division,)).fetchone()[0]


def before_first(con, division: int, year: int, period: int) -> bool:
    """True when (year, period) lies before the company's first booking (or it has none)."""
    first = first_period(con, division)
    return first is None or year * 100 + period < first


def balance_series(con, division: int, prefix: str, points: list[tuple[int, int]]) -> list[dict]:
    """Balance of every account starting with prefix at the end of each (year, period) in points.

    Debit positive. A financial year that holds opening-balance entries (type 10) starts from those entries,
    so balances are right whether Exact books an opening balance once or again every year.
    """
    opening_years = {y for (y,) in con.execute(
        "SELECT DISTINCT financial_year FROM transaction_lines WHERE division = ? AND entry_type = ?",
        (division, OPENING_BALANCE))}
    q = """SELECT g.code, MAX(g.description), t.financial_year, t.financial_period, SUM(t.amount_dc)
           FROM transaction_lines t JOIN gl_accounts g ON g.id = t.gl_account
           WHERE t.division = ? AND g.code LIKE ? GROUP BY 1, 3, 4"""
    per_account: dict[str, dict] = {}
    for code, name, fy, fp, amount in con.execute(q, (division, prefix + "%")):
        a = per_account.setdefault(code, {"code": code, "name": name, "lines": []})
        a["lines"].append((fy or 0, fp or 0, amount or 0.0))
    empty = [before_first(con, division, y, p) for y, p in points]  # no balance yet (None), not a balance of 0
    out = []
    for a in sorted(per_account.values(), key=lambda x: x["code"]):
        values = []
        for (y, p), no_data in zip(points, empty):
            if no_data:
                values.append(None)
                continue
            start = max((oy for oy in opening_years if oy <= y), default=None)
            values.append(round(sum(amt for fy, fp, amt in a["lines"]
                                    if (start is None or fy >= start) and (fy, fp) <= (y, p)), 2))
        out.append({"code": a["code"], "name": a["name"], "values": values})
    return out


def balances_on(con, division: int, prefix: str, date: dt.date) -> list[dict] | None:
    """Balance of every account starting with prefix on a date (bookings dated up to and including it).

    Same opening-balance rule as balance_series. None when the company has no booking on or before the date.
    """
    day = date.isoformat()
    if con.execute("SELECT 1 FROM transaction_lines WHERE division = ? AND entry_date <= ? LIMIT 1",
                   (division, day)).fetchone() is None:
        return None
    start = con.execute("""SELECT MAX(financial_year) FROM transaction_lines
                           WHERE division = ? AND entry_type = ? AND entry_date <= ?""",
                        (division, OPENING_BALANCE, day)).fetchone()[0]
    q = """SELECT g.code, MAX(g.description), SUM(t.amount_dc) FROM transaction_lines t
           JOIN gl_accounts g ON g.id = t.gl_account
           WHERE t.division = ? AND g.code LIKE ? AND t.entry_date <= ? AND t.financial_year >= ?
           GROUP BY 1 ORDER BY 1"""
    return [{"code": c, "name": n, "balance": round(a or 0.0, 2)}
            for c, n, a in con.execute(q, (division, prefix + "%", day, start if start is not None else -1))]


def _total(accounts: list[dict] | None) -> float | None:
    return None if accounts is None else round(sum(a["balance"] for a in accounts), 2)


def year_before(date: dt.date) -> dt.date:
    try:
        return date.replace(year=date.year - 1)
    except ValueError:  # 29 February
        return date.replace(year=date.year - 1, day=28)


def _neg(v: float | None) -> float | None:
    return None if v is None else -v


def ledger_balance(con, division: int, prefix: str, year: int, period: int) -> float | None:
    """Balance of all accounts starting with prefix; None before the company's first booking."""
    if before_first(con, division, year, period):
        return None
    return round(sum(a["values"][0] for a in balance_series(con, division, prefix, [(year, period)])), 2)


def ageing(con, division: int, kind: str) -> dict:
    rows = con.execute("SELECT amount_dc, days_overdue FROM open_items WHERE division = ? AND kind = ?",
                       (division, kind)).fetchall()
    out = {k: 0.0 for k, *_ in BUCKETS}
    for amount, overdue in rows:
        overdue = overdue or 0
        for key, _, lo, hi in BUCKETS:
            if (lo is None or overdue >= lo) and (hi is None or overdue <= hi):
                out[key] += amount or 0.0
                break
    out = _r(out)
    out["total"] = round(sum(r[0] or 0.0 for r in rows), 2)
    out["overdue"] = round(out["total"] - out["not_due"], 2)
    out["items"] = len(rows)
    return out


def open_by_relation(con, division: int, kind: str) -> dict:
    """Open items per relation, and the overdue items themselves (most overdue first)."""
    rows = con.execute("""SELECT relation_code, relation_name, invoice_date, due_date, amount_dc, days_overdue
                          FROM open_items WHERE division = ? AND kind = ?""", (division, kind)).fetchall()
    rel: dict[str, dict] = {}
    overdue_items = []
    for code, name, inv, due, amount, days in rows:
        days, amount = days or 0, amount or 0.0
        r = rel.setdefault(code or name or "?", {"code": code, "name": name or "(onbekend)", "total": 0.0,
                                                 "overdue": 0.0, "items": 0, "max_days": 0})
        r["total"] += amount
        r["items"] += 1
        if days > 0:
            r["overdue"] += amount
            r["max_days"] = max(r["max_days"], days)
            overdue_items.append({"code": code, "name": name or "(onbekend)", "invoice_date": inv, "due_date": due,
                                  "amount": round(amount, 2), "days": days})
    relations = sorted(({**r, "total": round(r["total"], 2), "overdue": round(r["overdue"], 2)} for r in rel.values()),
                       key=lambda r: -r["total"])
    return {"relations": relations, "overdue_items": sorted(overdue_items, key=lambda x: -x["days"])}


def _lines_of(con, division: int, year: int, up_to: int, mapping: dict, wanted: set[str]):
    """Rows (period, gl code, gl description, relation name, amount as positive figure) of the wanted P&L lines."""
    q = """SELECT t.financial_period, g.code, g.description, r.name, SUM(t.amount_dc) FROM transaction_lines t
           JOIN gl_accounts g ON g.id = t.gl_account LEFT JOIN relations r ON r.id = t.relation
           WHERE t.division = ? AND t.financial_year = ? AND t.financial_period <= ? GROUP BY 1, 2, 3, 4"""
    for period, code, desc, rel, amount in con.execute(q, (division, year, up_to)):
        line = line_for(code, mapping)
        if line in wanted:
            yield period, code, desc, rel, (-amount if SIGN[line] > 0 else amount)


def customers(con, division: int, year: int, up_to: int, mapping: dict, n_monthly: int = 8) -> dict:
    per: dict[str, list[float]] = defaultdict(lambda: [0.0] * PERIODS)
    for period, _, _, rel, amount in _lines_of(con, division, year, up_to, mapping, {"revenue"}):
        if period and 1 <= period <= PERIODS:
            per[rel or "(zonder klant)"][period - 1] += amount
    rows = sorted(((name, sum(m), m) for name, m in per.items()), key=lambda x: -x[1])
    total = sum(v for _, v, _ in rows)
    base = total or 1.0
    ranked = [{"name": name, "revenue": round(v, 2), "share": round(v / base, 4),
               "months": [round(x, 2) for x in m]} for name, v, m in rows]
    paying = [r for r in ranked if r["revenue"] > 0]
    monthly = ranked[:n_monthly]
    rest = ranked[n_monthly:]
    if rest:
        monthly = monthly + [{"name": "Overige", "other": True, "revenue": round(sum(r["revenue"] for r in rest), 2),
                              "months": [round(sum(r["months"][i] for r in rest), 2) for i in range(PERIODS)]}]
    return {
        "ranked": ranked,
        "monthly": monthly,
        "total": round(total, 2),
        "count": len(paying),
        "top1_share": round(paying[0]["revenue"] / base, 4) if paying and total > 0 else None,
        "top5_share": round(sum(r["revenue"] for r in paying[:5]) / base, 4) if paying and total > 0 else None,
    }


def top_costs(con, division: int, year: int, up_to: int, mapping: dict, n: int = 10) -> list[dict]:
    labels = {k: label for k, label, _ in PL_LINES}
    acc: dict[str, dict] = {}
    for _, code, desc, _, amount in _lines_of(con, division, year, up_to, mapping, set(COST_LINES)):
        a = acc.setdefault(code, {"code": code, "name": desc, "line": labels[line_for(code, mapping)], "amount": 0.0})
        a["amount"] += amount
    rows = sorted(acc.values(), key=lambda a: -a["amount"])
    return [{**a, "amount": round(a["amount"], 2)} for a in rows[:n]]


def sync_status(con, now: dt.datetime | None = None) -> dict:
    now = now or dt.datetime.now(dt.timezone.utc)
    last = con.execute("SELECT finished_at, status, detail FROM sync_log ORDER BY rowid DESC LIMIT 1").fetchone()
    ok = con.execute("SELECT MAX(finished_at) FROM sync_log WHERE status = 'ok'").fetchone()[0]
    age = (now - dt.datetime.fromisoformat(ok)).total_seconds() / 3600 if ok else None
    return {
        "last_ok": ok,
        "last_attempt": last[0] if last else None,
        "last_status": last[1] if last else None,
        "last_error": last[2] if last and last[1] != "ok" else None,
        "age_hours": round(age, 1) if age is not None else None,
        "stale": ok is None or age > STALE_HOURS or (last is not None and last[1] != "ok"),
    }


def _sync_tables_exist(con) -> bool:
    return con.execute("SELECT 1 FROM sqlite_master WHERE name = 'sync_log'").fetchone() is not None


# ---------------------------------------------------------------- the dashboard payload
def payload(db_path: str, year: int | None = None, up_to: int | None = None, mapping: dict[str, str] | None = None,
            division: int | None = None, today: dt.date | None = None) -> dict:
    mapping = {**DEFAULT_MAPPING, **(mapping or {})}
    today = today or dt.date.today()
    con = sqlite3.connect(db_path)
    try:
        divs = divisions(con)
        status = sync_status(con) if _sync_tables_exist(con) else None
        if not divs:
            return {"empty": True, "divisions": [], "sync": status}
        codes = [d["code"] for d in divs]
        division = division if division in codes else codes[0]
        div = next(d for d in divs if d["code"] == division)
        yrs = years(con, division, today)
        if not yrs:
            return {"empty": True, "divisions": divs, "division": div, "sync": status}
        if year is None:
            year = max([y for y in yrs if y <= today.year] or yrs)
        lp = last_period(con, division, year) or 1
        if up_to is None:
            # the running month is not complete: by default show up to the last complete month
            up_to = min(lp, today.month - 1) if year == today.year and today.month > 1 else lp
        up_to = max(1, min(PERIODS, int(up_to)))

        pl = {y: pl_by_period(con, division, y, mapping) for y in (year, year - 1, year - 2)}

        def aggregate(points):
            agg: dict[str, float] = defaultdict(float)
            for y, p in points:
                for k, v in pl[y].get(p, {}).items():
                    agg[k] += v
            return agg

        ytd = aggregate([(year, p) for p in range(1, up_to + 1)])
        ytd_prev = aggregate([(year - 1, p) for p in range(1, up_to + 1)])
        months = [{"period": p, **with_subtotals(pl[year].get(p, {}))} for p in range(1, PERIODS + 1)]
        months_prev = [{"period": p, **with_subtotals(pl[year - 1].get(p, {}))} for p in range(1, PERIODS + 1)]

        r12_points = periods_back(year, up_to, 12)
        rolling = [{"year": y, "period": p, **with_subtotals(pl[y].get(p, {}))} for y, p in r12_points]
        r12 = aggregate(r12_points)
        r12_prev = aggregate([(y - 1, p) for y, p in r12_points])

        # cash: 24 period ends, so the chart shows two years and the tile can compare with a year earlier
        c_points = periods_back(year, up_to, 24)
        bank = [a for a in balance_series(con, division, "55", c_points) if any(v for v in a["values"])]
        empty = [before_first(con, division, y, p) for y, p in c_points]
        totals = [None if empty[i] else round(sum(a["values"][i] for a in bank), 2) for i in range(len(c_points))]
        changes = [None] + [round(totals[i] - totals[i - 1], 2) if totals[i] is not None and totals[i - 1] is not None
                            else None for i in range(1, len(totals))]
        last3 = rolling[-3:]
        burn = -sum(m["result"] for m in last3) / len(last3)  # positive = losing money (result, not cash)
        recent = [c for c in changes[-3:] if c is not None]
        cash_change_3 = sum(recent) / len(recent) if recent else None
        cash_total = totals[-1]
        cash_accounts = [{"code": a["code"], "name": a["name"], "balance": a["values"][-1]} for a in bank]
        cash_prev = totals[11]

        ar_ledger = ledger_balance(con, division, "40", year, up_to)
        ap_ledger = _neg(ledger_balance(con, division, "44", year, up_to))
        ar_prev = ledger_balance(con, division, "40", year - 1, up_to)
        ap_prev = _neg(ledger_balance(con, division, "44", year - 1, up_to))

        # The most recent month chosen: balances as they stand today (the bookings of the running month included),
        # like the open-item lists, which only exist as of today. Older months: end of that month.
        current_year = max([y for y in yrs if y <= today.year] or yrs)
        balances_today = year == current_year == today.year and up_to >= today.month - 1
        if balances_today:
            ago = year_before(today)
            now55 = balances_on(con, division, "55", today) or []
            cash_accounts = [a for a in now55 if a["balance"] or a["code"] in {b["code"] for b in bank}]
            cash_total = _total(now55)
            cash_prev = _total(balances_on(con, division, "55", ago))
            ar_ledger = _total(balances_on(con, division, "40", today))
            ap_ledger = _neg(_total(balances_on(con, division, "44", today)))
            ar_prev = _total(balances_on(con, division, "40", ago))
            ap_prev = _neg(_total(balances_on(con, division, "44", ago)))
        revenue_12 = r12.get("revenue", 0.0)
        cust = customers(con, division, year, up_to, mapping)
        latest_year = max(yrs)
        first = first_period(con, division)
        r12_start = (r12_points[0][0] - 1) * 100 + r12_points[0][1]
        return {
            "division": div, "divisions": divs, "years": yrs,
            "year": year, "up_to_period": up_to, "last_period": lp,
            "is_latest": year == latest_year and up_to >= (last_period(con, division, latest_year) or 1) - 1,
            "sync": status,
            # a comparison with a period the books do not fully cover (company started later) is not meaningful
            "comparison": {"ytd_complete": first <= (year - 1) * 100 + 1, "r12_complete": first <= r12_start,
                           "first": {"year": first // 100, "period": first % 100}},
            "ytd": with_subtotals(ytd), "ytd_previous_year": with_subtotals(ytd_prev),
            "months": months, "months_previous_year": months_prev,
            "rolling12": rolling, "rolling12_total": with_subtotals(r12),
            "rolling12_previous_total": with_subtotals(r12_prev),
            "pl_lines": [{"key": k, "label": label, "sign": s} for k, label, s in PL_LINES],
            "uses_goods": any(m.get("goods") for m in months + months_prev),
            # date of the balances (cash, ledger 40 and 44) when they are today's; None = end of the chosen month
            "balances_date": today.isoformat() if balances_today else None,
            "cash": {
                "accounts": cash_accounts,
                "total": cash_total,
                "total_previous_year": cash_prev,
                "total_start_of_year": totals[-1 - up_to],  # end of the previous financial year
                "series": {"points": [{"year": y, "period": p} for y, p in c_points],
                           "accounts": bank, "total": totals, "change": changes},
            },
            "burn_per_month": round(burn, 2),
            "cash_change_per_month": round(cash_change_3, 2) if cash_change_3 is not None else None,
            "runway_months": round(cash_total / burn, 1) if burn > 0 and (cash_total or 0) > 0 else None,
            "receivables": {**ageing(con, division, "AR"), "ledger_400": ar_ledger,
                            "ledger_400_previous_year": ar_prev,
                            "dso_days": round(ar_ledger / revenue_12 * 365, 1) if revenue_12 > 0 and ar_ledger is not None else None,
                            **open_by_relation(con, division, "AR")},
            "payables": {**ageing(con, division, "AP"), "ledger_440": ap_ledger,
                         "ledger_440_previous_year": ap_prev,
                         **open_by_relation(con, division, "AP")},
            "buckets": [{"key": k, "label": label} for k, label, *_ in BUCKETS],
            "customers": cust["ranked"][:10],
            "customer_stats": {k: cust[k] for k in ("total", "count", "top1_share", "top5_share")},
            "customers_monthly": cust["monthly"],
            "customers_all": cust["ranked"],
            "costs": top_costs(con, division, year, up_to, mapping),
        }
    finally:
        con.close()


if __name__ == "__main__":
    today = dt.date.today()
    db = sys.argv[1] if len(sys.argv) > 1 else "dashboard.sqlite"
    y = int(sys.argv[2]) if len(sys.argv) > 2 else None
    p = int(sys.argv[3]) if len(sys.argv) > 3 else None
    print(json.dumps(payload(db, y, p), indent=1, ensure_ascii=False))
