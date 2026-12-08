"use strict";
/* Financial dashboard (Exact Online). Same structure and building blocks as AmbuMetric's app.js. */

/* ================================================================ state & constants */
const S = { me: null, klant: null, data: null, jaar: null, tot: null, bedrijf: null, charts: [], tables: {} };
const C = {
  teal: "#00857f", teal2: "#4fb3ad", ink: "#14262b", ink2: "#4a5d62", muted: "#7b8b8f", line: "#e2e8e8",
  good: "#23855a", warn: "#c47a12", bad: "#c2413a",
  rev: "#2f78c4", cost: "#e0782a",            // revenue and costs: validated pair (colour-blind safe, 3:1 contrast)
  other: "#b7c2c4",                            // "Overige" in a stacked chart
  // categorical order for several customers or bank accounts: fixed, never cycled (validated reference palette)
  cat: ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"],
};
const PAGES = [
  { id: "overzicht", label: "Overzicht" },
  { id: "resultaat", label: "Omzet en kosten" },
  { id: "cash", label: "Cash" },
  { id: "posten", label: "Debiteuren en crediteuren" },
  { id: "klanten", label: "Klanten" },
  { sep: true },
  { id: "uitleg", label: "Uitleg" },
  { sep: true, admin: true },
  { id: "beheer", label: "Alle klanten", admin: true },
  { id: "rapport", label: "Rapport", hidden: true },
  { id: "account", label: "Mijn account", hidden: true },
];
const MAANDEN = ["jan", "feb", "mrt", "apr", "mei", "jun", "jul", "aug", "sep", "okt", "nov", "dec"];
const MAANDEN_LANG = ["januari", "februari", "maart", "april", "mei", "juni", "juli", "augustus", "september", "oktober", "november", "december"];

/* ================================================================ formatting */
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const nf = (n, d = 0) => (n == null ? "–" : Number(n).toLocaleString("nl-BE", { minimumFractionDigits: d, maximumFractionDigits: d }));
const pctf = (n, d = 0) => (n == null ? "–" : nf(n, d) + "%");
const eur = (n, d = 0) => (n == null ? "–" : (n < -0.004 ? "−" : "") + "€ " + nf(Math.abs(n), d));
const eurK = (v) => (Math.abs(v) >= 1000 ? `${v < 0 ? "−" : ""}€ ${nf(Math.abs(v) / 1000)}k` : eur(v));
const dmy = (iso) => (iso ? iso.slice(0, 10).split("-").reverse().join("/") : "–");
const tijd = (iso) => (iso ? new Date(iso).toLocaleString("nl-BE", { day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit" }) : "–");
const utcTijd = (ts) => (ts ? tijd(ts.replace(" ", "T") + "Z") : "–");  // SQLite CURRENT_TIMESTAMP is UTC
const mnd = (p) => MAANDEN[p - 1];
const plus = (n) => (n == null ? "–" : (n >= 0 ? "+" : "") + eur(n));
const aantal = (n, een, meer) => `${nf(n)} ${n === 1 ? een : meer}`;
const mndJ = (y, p) => `${MAANDEN[p - 1]} ${String(y).slice(2)}`;

/* "jan – nov 2026" */
const periodeTekst = (d, jaar = d.year) => d.up_to_period === 1 ? `${MAANDEN_LANG[0]} ${jaar}` : `${mnd(1)} – ${mnd(d.up_to_period)} ${jaar}`;
const startTekst = (d) => `De boekhouding in Exact begint in ${MAANDEN_LANG[d.comparison.first.period - 1] || "periode " + d.comparison.first.period} ${d.comparison.first.year}: vergelijken met een periode daarvoor zegt niets.`;
const vglPeriode = () => (S.data ? `Vergeleken met dezelfde periode een jaar eerder: ${periodeTekst(S.data, S.data.year - 1)}` : "");

/* ================================================================ charts */
function baseOption() {
  return {
    color: C.cat,
    textStyle: { fontFamily: getComputedStyle(document.documentElement).fontFamily, color: C.ink2 },
    grid: { left: 8, right: 16, top: 30, bottom: 8, containLabel: true },
    tooltip: { trigger: "axis", backgroundColor: "#fff", borderColor: C.line, textStyle: { color: C.ink, fontSize: 12 }, confine: true },
    legend: { top: 0, right: 0, icon: "roundRect", itemWidth: 10, itemHeight: 10, textStyle: { fontSize: 12 } },
  };
}
const axisCat = (data, extra = {}) => ({ type: "category", data, axisLine: { lineStyle: { color: C.line } }, axisTick: { show: false }, axisLabel: { color: C.ink2, fontSize: 11.5 }, ...extra });
const axisEur = (extra = {}) => ({ type: "value", splitLine: { lineStyle: { color: "#edf1f1" } }, axisLabel: { color: C.muted, fontSize: 11, formatter: eurK }, ...extra });
const moneyTip = (ps) => `<b>${esc(ps[0].axisValue)}</b><br>` + ps.filter((p) => p.value != null).map((p) => `${p.marker}${esc(p.seriesName)}: <b>${eur(p.value)}</b>`).join("<br>");
const barTop = { borderRadius: [4, 4, 0, 0] };
const signColor = (p) => (p.value < 0 ? C.bad : C.good);

function chart(id, option) {
  const el = $(id);
  if (!el) return null;
  // in the report: SVG (sharp in PDF) and no animation (charts must be complete when printing)
  const inst = echarts.init(el, null, { renderer: S.rapport ? "svg" : "canvas" });
  const base = baseOption();
  const opt = { ...base, ...option, tooltip: { ...base.tooltip, ...(option.tooltip || {}) }, ...(S.rapport ? { animation: false } : {}) };
  // phone: the legend on one swipeable row, with the chart below it instead of underneath it
  if (!S.rapport && el.clientWidth < 520 && opt.legend && opt.legend.show !== false && !opt.legend.type) {
    opt.legend = { ...base.legend, ...opt.legend, type: "scroll", left: 0, right: 0, pageIconSize: 10 };
    const g = opt.grid || base.grid;
    opt.grid = { ...g, top: (g.top || 30) + 22 };
  }
  inst.setOption(opt);
  S.charts.push(inst);
  return inst;
}
function disposeCharts() { S.charts.forEach((c) => c.dispose()); S.charts = []; }
window.addEventListener("resize", () => S.charts.forEach((c) => c.resize()));

/* horizontal bars with euro values; items [{naam, v, extra}] */
function hbar(id, items, { color = C.teal, top = 10, label } = {}) {
  const rows = items.slice(0, top).reverse();
  if (!rows.length) { $(id).innerHTML = `<div class="empty">Geen gegevens in deze periode</div>`; return; }
  $(id).style.height = `${Math.max(140, rows.length * (S.rapport ? 22 : 30) + 20)}px`;
  chart(id, {
    legend: { show: false },
    grid: { left: 8, right: 92, top: 4, bottom: 4, containLabel: true },
    tooltip: { trigger: "item", formatter: (p) => `${esc(rows[p.dataIndex].naam)}<br><b>${eur(p.value)}</b>${rows[p.dataIndex].extra ? ` · ${esc(rows[p.dataIndex].extra)}` : ""}` },
    xAxis: { type: "value", show: false },
    yAxis: axisCat(rows.map((r) => r.naam), { axisLabel: { color: C.ink2, fontSize: 11.5, width: 180, overflow: "truncate", ellipsis: "…" } }),
    series: [{
      type: "bar", data: rows.map((r) => r.v), barMaxWidth: 16, itemStyle: { color, borderRadius: [0, 4, 4, 0] },
      label: { show: true, position: "right", color: C.ink2, fontSize: 11.5, formatter: (p) => label ? label(rows[p.dataIndex]) : eur(p.value) },
    }],
  });
}

/* ================================================================ building blocks */
/* KPI tile. better: "up" | "down" | null (neutral). delta: "pct" (default) or "abs" (for figures that can be negative).
   vgl: "ytd" or "r12" for period figures: no comparison when the books do not cover that period a year earlier. */
function kpi({ label, value, cur, prev, better, delta = "pct", foot = "", neg = false, vgl, saldo = false }) {
  let d = "";
  const vglTitle = () => (saldo ? saldoVgl(S.data) : vglPeriode());
  if (vgl && S.data && !S.data.comparison[`${vgl}_complete`]) {
    d = `<span title="${esc(startTekst(S.data))}">geen volledig jaar eerder</span>`;
  } else if (cur != null && prev != null && S.data) {
    const diff = cur - prev, vj = S.data.year - 1;
    if (Math.abs(diff) > 0.5) {
      const cls = !better ? "neutral" : (better === "up" ? diff > 0 : diff < 0) ? "good" : "bad";
      const arrow = diff > 0 ? "▲" : "▼";
      const txt = delta === "abs" || !prev || prev <= 0 ? eur(Math.abs(diff)) : pctf(Math.abs(100 * diff / prev));
      d = `<span class="delta ${cls}" title="${esc(vglTitle())}">${arrow} ${txt}</span><span title="${esc(vglTitle())}">vs ${vj}</span>`;
    } else if (prev != null) d = `<span title="${esc(vglTitle())}">gelijk aan ${S.data.year - 1}</span>`;
  }
  return `<div class="kpi"><div class="label">${esc(label)}</div><div class="value${neg ? " neg" : ""}">${value}</div><div class="foot">${d}${foot ? `<span>${foot}</span>` : ""}</div></div>`;
}

function card(title, sub, body, cls = "") {
  return `<section class="card ${cls}"><div class="card-head"><div><h3>${title}</h3>${sub ? `<div class="sub">${sub}</div>` : ""}</div></div>${body}</section>`;
}
const box = (id, cls = "") => `<div id="${id}" class="chart ${cls}"></div>`;
const head = (title, text) => `<div class="page-head"><h2>${esc(title)}</h2><p>${text}</p></div>`;
/* balances (cash, ledgers 40 and 44): today's when the most recent month is chosen, else end of that month */
const saldoDatum = (d) => dmy((d.sync || {}).last_ok || d.balances_date);
const saldoKort = (d, jaar = false) => d.balances_date ? `stand ${saldoDatum(d)}` : `eind ${mnd(d.up_to_period)}${jaar ? " " + d.year : ""}`;
const saldoLang = (d) => d.balances_date ? `de stand van vandaag (laatste synchronisatie ${saldoDatum(d)})` : `de stand op het einde van ${MAANDEN_LANG[d.up_to_period - 1]} ${d.year}`;
const saldoVgl = (d) => d.balances_date
  ? `Vergeleken met de stand op ${d.balances_date.slice(8, 10)}/${d.balances_date.slice(5, 7)}/${d.year - 1}`
  : `Vergeleken met de stand op het einde van ${MAANDEN_LANG[d.up_to_period - 1]} ${d.year - 1}`;
const vandaag = () => `<span class="tag-today" title="Exact bewaart geen historiek van openstaande posten: dit is de stand bij de laatste synchronisatie">stand ${dmy((S.data.sync || {}).last_ok)}</span>`;

/* sortable table: cols = [{key, label, num, fmt}] */
function table(id, cols, rows, sortKey, dir = -1) {
  S.tables[id] = { cols, rows, sortKey, dir };
  return `<div class="table-wrap"><table id="${id}"><thead><tr>${cols.map((c) => `<th data-k="${c.key}" class="${c.num ? "num" : ""}">${esc(c.label)}</th>`).join("")}</tr></thead><tbody></tbody></table></div>`;
}
function renderTable(id) {
  const t = S.tables[id], el = $(id);
  if (!t || !el) return;
  const rows = [...t.rows];
  if (t.sortKey) rows.sort((a, b) => {
    const x = a[t.sortKey], y = b[t.sortKey];
    if (x == null) return 1; if (y == null) return -1;
    return (typeof x === "number" ? x - y : String(x).localeCompare(String(y), "nl")) * t.dir;
  });
  el.querySelector("tbody").innerHTML = rows.length
    ? rows.map((r) => `<tr>${t.cols.map((c) => `<td class="${c.num ? "num" : ""}">${c.fmt ? c.fmt(r[c.key], r) : esc(r[c.key] ?? "–")}</td>`).join("")}</tr>`).join("")
    : `<tr><td colspan="${t.cols.length}" class="empty">Niets te tonen</td></tr>`;
  el.querySelectorAll("th").forEach((th) => { th.textContent = t.cols.find((c) => c.key === th.dataset.k).label + (th.dataset.k === t.sortKey ? (t.dir > 0 ? " ▲" : " ▼") : ""); });
}
const renderTables = () => Object.keys(S.tables).forEach(renderTable);
document.addEventListener("click", (e) => {
  const th = e.target.closest("th[data-k]");
  if (!th || S.rapport) return;
  const id = th.closest("table").id, t = S.tables[id];
  // first click: numbers high → low, text A → Z
  if (t.sortKey === th.dataset.k) t.dir *= -1; else { t.sortKey = th.dataset.k; t.dir = t.cols.find((c) => c.key === th.dataset.k).num ? -1 : 1; }
  renderTable(id);
});

/* ================================================================ pages */
const R = {};
const ytd = (d, k) => d.ytd[k] || 0;
const vj = (d, k) => d.ytd_previous_year[k] || 0;

R.overzicht = (d) => {
  const ar = d.receivables, ap = d.payables;
  const html = head("Overzicht", `De belangrijkste cijfers van ${esc(d.division.name)} voor ${periodeTekst(d)}, ${d.comparison.ytd_complete ? `vergeleken met dezelfde periode in ${d.year - 1}` : `zonder vergelijking met ${d.year - 1}: de boekhouding in Exact begint pas in ${MAANDEN_LANG[d.comparison.first.period - 1] || ""} ${d.comparison.first.year}`}. ` +
      `Saldi (cash, debiteuren, crediteuren) zijn ${saldoLang(d)}.`) +
    `<div class="kpis c6">
      ${kpi({ label: "Omzet", value: eur(ytd(d, "revenue")), cur: ytd(d, "revenue"), prev: vj(d, "revenue"), better: "up", vgl: "ytd" })}
      ${kpi({ label: "Bedrijfskosten", value: eur(ytd(d, "operating_costs")), cur: ytd(d, "operating_costs"), prev: vj(d, "operating_costs"), better: "down", vgl: "ytd" })}
      ${kpi({ label: "Resultaat", value: eur(ytd(d, "result")), neg: ytd(d, "result") < 0, cur: ytd(d, "result"), prev: vj(d, "result"), better: "up", delta: "abs", vgl: "ytd" })}
      ${kpi({ label: "Liquide middelen", value: eur(d.cash.total), cur: d.cash.total, prev: d.cash.total_previous_year, better: "up", foot: saldoKort(d), saldo: true })}
      ${kpi({ label: "Openstaande debiteuren", value: eur(ar.ledger_400), cur: ar.ledger_400, prev: ar.ledger_400_previous_year, foot: saldoKort(d), saldo: true })}
      ${kpi({ label: "Openstaande crediteuren", value: eur(ap.ledger_440), cur: ap.ledger_440, prev: ap.ledger_440_previous_year, foot: saldoKort(d), saldo: true })}
    </div>
    ${card("Omzet en bedrijfskosten per maand", `${periodeTekst(d)}. De stippellijn is de omzet in dezelfde maand van ${d.year - 1}.`, box("c-maand"))}
    <div class="grid g2 mt">
      ${card("Banksaldi", `${d.balances_date ? `Stand ${saldoDatum(d)}` : `Stand eind ${MAANDEN_LANG[d.up_to_period - 1]} ${d.year}`}, rekeningen 55`, bankTabel(d))}
      ${card(`Ouderdom openstaande posten ${vandaag()}`, "Volgens het aantal dagen na de vervaldag", ageingTabel(d))}
      ${card("Klanten volgens omzet", `${periodeTekst(d)}, met hun aandeel in de omzet`, box("c-klanten"))}
      ${card("Grootste kostenrekeningen", `${periodeTekst(d)}, rekeningen 60 tot 64`, box("c-kosten"))}
    </div>`;
  return {
    html, after: () => {
      maandChart("c-maand", d);
      hbar("c-klanten", d.customers.map((c) => ({ naam: c.name, v: c.revenue, share: c.share })), { color: C.rev, label: (r) => `${eurK(r.v)} · ${pctf(100 * r.share)}` });
      hbar("c-kosten", d.costs.map((c) => ({ naam: `${c.code} ${c.name || ""}`, v: c.amount, extra: c.line })), { color: C.cost, label: (r) => eurK(r.v) });
    },
  };
};

function maandChart(id, d) {
  const ps = d.months.filter((m) => m.period <= d.up_to_period);
  chart(id, {
    tooltip: { formatter: moneyTip },
    xAxis: axisCat(ps.map((m) => mnd(m.period))),
    yAxis: axisEur(),
    series: [
      { name: "Omzet", type: "bar", data: ps.map((m) => m.revenue || 0), itemStyle: { color: C.rev, ...barTop }, barMaxWidth: 20, barGap: "12%" },
      { name: "Bedrijfskosten", type: "bar", data: ps.map((m) => m.operating_costs || 0), itemStyle: { color: C.cost, ...barTop }, barMaxWidth: 20 },
      { name: `Omzet ${d.year - 1}`, type: "line", data: d.months_previous_year.filter((m) => m.period <= d.up_to_period).map((m) => m.revenue || 0),
        symbol: "circle", symbolSize: 5, lineStyle: { width: 2, type: "dashed", color: C.muted }, itemStyle: { color: C.muted } },
    ],
  });
}

function bankTabel(d) {
  if (!d.cash.accounts.length) return `<div class="empty">Geen bankrekeningen (55) met een saldo</div>`;
  return `<div class="table-wrap"><table><thead><tr><th>Rekening</th><th class="num">Saldo</th></tr></thead><tbody>
    ${d.cash.accounts.map((a) => `<tr><td>${esc(a.code)} ${esc(a.name || "")}</td><td class="num">${eur(a.balance, 2)}</td></tr>`).join("")}
    <tr class="sum"><td><b>Totaal</b></td><td class="num"><b>${eur(d.cash.total, 2)}</b></td></tr></tbody></table></div>`;
}

function ageingTabel(d) {
  const ar = d.receivables, ap = d.payables;
  return `<div class="table-wrap"><table class="ageing"><thead><tr><th></th><th class="num">Debiteuren</th><th class="num">Crediteuren</th></tr></thead><tbody>
    ${d.buckets.map((b) => `<tr><td>${esc(b.label)}</td><td class="num">${eur(ar[b.key])}</td><td class="num">${eur(ap[b.key])}</td></tr>`).join("")}
    <tr class="sum"><td>Totaal open</td><td class="num">${eur(ar.total)}</td><td class="num">${eur(ap.total)}</td></tr>
    <tr><td>waarvan vervallen</td><td class="num">${eur(ar.overdue)}</td><td class="num">${eur(ap.overdue)}</td></tr></tbody></table></div>`;
}

/* ---------------------------------------------------------------- Omzet en kosten */
R.resultaat = (d) => {
  const t12 = d.rolling12_total, v12 = d.rolling12_previous_total;
  const r12 = d.rolling12, eind = mndJ(r12[11].year, r12[11].period), begin = mndJ(r12[0].year, r12[0].period);
  const html = head("Omzet en kosten", `Resultatenrekening per maand volgens het Belgisch minimumrekeningenstelsel, ${periodeTekst(d)}. ` +
      `Kosten staan met een minteken. De laatste kolommen vergelijken het totaal met dezelfde periode in ${d.year - 1}.` +
      (d.meta.opties.length ? ` Aangepaste indeling voor deze klant: ${esc(d.meta.opties.join(", "))}.` : "")) +
    `<div class="kpis c4">
      ${kpi({ label: "EBITDA", value: eur(ytd(d, "ebitda")), neg: ytd(d, "ebitda") < 0, cur: ytd(d, "ebitda"), prev: vj(d, "ebitda"), better: "up", delta: "abs", vgl: "ytd", foot: periodeTekst(d) })}
      ${kpi({ label: "Bedrijfsresultaat (EBIT)", value: eur(ytd(d, "ebit")), neg: ytd(d, "ebit") < 0, cur: ytd(d, "ebit"), prev: vj(d, "ebit"), better: "up", delta: "abs", vgl: "ytd", foot: periodeTekst(d) })}
      ${kpi({ label: "Omzet laatste 12 maanden", value: eur(t12.revenue || 0), cur: t12.revenue || 0, prev: v12.revenue || 0, better: "up", vgl: "r12", foot: `${begin} – ${eind}` })}
      ${kpi({ label: "Resultaat laatste 12 maanden", value: eur(t12.result || 0), neg: (t12.result || 0) < 0, cur: t12.result || 0, prev: v12.result || 0, better: "up", delta: "abs", vgl: "r12", foot: `${begin} – ${eind}` })}
    </div>
    ${card("Resultatenrekening", `${periodeTekst(d)}. Vetgedrukt: subtotalen.${d.comparison.ytd_complete ? "" : ` * ${esc(startTekst(d))}`}`, plTabel(d))}
    <div class="grid g2 mt">
      ${card("Resultaat per maand", `Groen = winst, rood = verlies. De lijn is het resultaat sinds het begin van ${d.year}.`, box("c-res"))}
      ${card("Laatste 12 maanden", `Omzet en bedrijfskosten per maand, ${begin} – ${eind}, los van het boekjaar`, box("c-r12"))}
    </div>`;
  return {
    html, after: () => {
      const ps = d.months.filter((m) => m.period <= d.up_to_period);
      let cum = 0;
      chart("c-res", {
        tooltip: { formatter: moneyTip },
        xAxis: axisCat(ps.map((m) => mnd(m.period))),
        yAxis: axisEur(),
        series: [
          { name: "Resultaat van de maand", type: "bar", data: ps.map((m) => m.result || 0), itemStyle: { color: signColor, ...barTop }, barMaxWidth: 22 },
          { name: "Sinds begin boekjaar", type: "line", data: ps.map((m) => (cum += m.result || 0)), symbolSize: 6, lineStyle: { width: 2, color: C.ink }, itemStyle: { color: C.ink } },
        ],
      });
      chart("c-r12", {
        tooltip: { formatter: moneyTip },
        xAxis: axisCat(r12.map((m) => mndJ(m.year, m.period))),
        yAxis: axisEur(),
        series: [
          { name: "Omzet", type: "bar", data: r12.map((m) => m.revenue || 0), itemStyle: { color: C.rev, ...barTop }, barMaxWidth: 16, barGap: "12%" },
          { name: "Bedrijfskosten", type: "bar", data: r12.map((m) => m.operating_costs || 0), itemStyle: { color: C.cost, ...barTop }, barMaxWidth: 16 },
        ],
      });
    },
  };
};

/* rows of the P&L: [key, label, kind]; kind: line (sign from pl_lines) or sub (subtotal) */
function plRijen(d) {
  const rows = [["revenue", "Omzet", "line"], ["other_operating_income", "Andere bedrijfsopbrengsten", "line"]];
  if (d.uses_goods) rows.push(["goods", "Handelsgoederen en grondstoffen", "line"], ["gross_margin", "Brutomarge", "sub"]);
  rows.push(["services", "Diensten en diverse goederen", "line"], ["personnel", "Personeelskosten", "line"],
    ["other_operating_costs", "Andere bedrijfskosten", "line"], ["ebitda", "EBITDA", "sub"],
    ["depreciation", "Afschrijvingen en waardeverminderingen", "line"], ["ebit", "Bedrijfsresultaat (EBIT)", "sub"],
    ["financial_income", "Financiële opbrengsten", "line"], ["financial_costs", "Financiële kosten", "line"],
    ["nonrecurring_income", "Niet-recurrente opbrengsten", "line"], ["nonrecurring_costs", "Niet-recurrente kosten", "line"],
    ["result_before_tax", "Resultaat voor belastingen", "sub"], ["taxes", "Belastingen op het resultaat", "line"],
    ["result", "Resultaat", "main"]);
  const sign = Object.fromEntries(d.pl_lines.map((l) => [l.key, l.sign]));
  // costs with a minus sign, so every column adds up to its subtotal
  const val = (obj, k) => (obj[k] || 0) * (sign[k] < 0 ? -1 : 1);
  const ps = d.months.filter((m) => m.period <= d.up_to_period);
  const always = new Set(["revenue", "ebitda", "ebit", "result", "gross_margin", "result_before_tax"]);
  return rows
    .map(([k, label, kind]) => ({ k, label, kind, maanden: ps.map((m) => val(m, k)), ytd: val(d.ytd, k), vj: val(d.ytd_previous_year, k) }))
    .filter((r) => always.has(r.k) || r.ytd || r.vj || r.maanden.some((x) => x));
}

function plTabel(d) {
  const ps = d.months.filter((m) => m.period <= d.up_to_period);
  const cel = (v, cls = "") => `<td class="num ${cls}${v < -0.004 ? " neg" : ""}">${Math.abs(v) < 0.5 ? "–" : (v < 0 ? "−" : "") + nf(Math.abs(v))}</td>`;
  const rijen = plRijen(d).map((r) => {
    const diff = r.ytd - r.vj;
    return `<tr class="${r.kind === "line" ? "lijn" : r.kind}"><td>${esc(r.label)}</td>${r.maanden.map((v) => cel(v)).join("")}
      ${cel(r.ytd, "tot")}${cel(r.vj)}${cel(diff)}</tr>`;
  }).join("");
  return `<div class="table-wrap"><table class="pl"><thead><tr><th>€</th>${ps.map((m) => `<th class="num">${mnd(m.period)}</th>`).join("")}
    <th class="num tot">${d.year}</th><th class="num">${d.year - 1}${d.comparison.ytd_complete ? "" : "*"}</th><th class="num">Verschil</th></tr></thead><tbody>${rijen}</tbody></table></div>`;
}

/* ---------------------------------------------------------------- Cash */
R.cash = (d) => {
  const c = d.cash, s = c.series, last12 = s.points.slice(-12), ch12 = s.change.slice(-12);
  const sinds = c.total != null && c.total_start_of_year != null ? c.total - c.total_start_of_year : null;
  const runway = d.runway_months;
  const html = head("Cash", `Saldo van de bankrekeningen (rekeningen 55) op het einde van elke maand${d.balances_date ? `; de tegels en de tabel Bankrekeningen tonen ${saldoLang(d)}` : ""}. ` +
      `De verandering per maand is wat er werkelijk op en af de rekeningen ging, ook btw, investeringen, leningen en kapitaal.`) +
    `<div class="kpis c4">
      ${kpi({ label: "Liquide middelen", value: eur(c.total), cur: c.total, prev: c.total_previous_year, better: "up", foot: saldoKort(d, true), saldo: true })}
      ${kpi({ label: `Verschil sinds begin ${d.year}`, value: plus(sinds), neg: sinds < 0, foot: sinds == null ? "geen saldo van vorig boekjaar" : `begin: ${eur(c.total_start_of_year)}` })}
      ${kpi({ label: "Verandering per maand", value: plus(d.cash_change_per_month), neg: d.cash_change_per_month < 0, foot: "gemiddeld, laatste 3 maanden" })}
      ${kpi({ label: "Runway (indicatief)", value: runway == null ? "–" : `${nf(runway, 1)} <small>maanden</small>`,
        foot: d.burn_per_month > 0 ? `bij ${eur(d.burn_per_month)} verlies per maand` : "geen verlies in de laatste 3 maanden" })}
    </div>
    <div class="note">De <b>runway</b> deelt de liquide middelen door het gemiddelde verlies (resultaat) van de laatste 3 maanden.
      Het resultaat is geen kasstroom: afschrijvingen kosten geen cash, btw, investeringen en aflossingen wel. Gebruik het als ruwe indicatie.</div>
    ${card("Saldo per bankrekening", `Einde van elke maand, ${mndJ(s.points[0].year, s.points[0].period)} – ${mndJ(d.year, d.up_to_period)}`, box("c-saldo", "tall"))}
    <div class="grid g2 mt">
      ${card("Verandering van de banksaldi per maand", "Groen = meer geld op de bank dan een maand eerder, rood = minder", box("c-verandering"))}
      ${card("Bankrekeningen", d.balances_date ? `Stand ${saldoDatum(d)}` : `Stand eind ${MAANDEN_LANG[d.up_to_period - 1]} ${d.year}`, bankTabel(d))}
    </div>`;
  return {
    html, after: () => {
      const labels = s.points.map((p) => mndJ(p.year, p.period));
      const series = s.accounts.map((a, i) => ({ name: `${a.code} ${a.name || ""}`, type: "line", data: a.values, symbolSize: 5,
        lineStyle: { width: 2, color: C.cat[i % C.cat.length] }, itemStyle: { color: C.cat[i % C.cat.length] } }));
      if (s.accounts.length > 1) series.push({ name: "Totaal", type: "line", data: s.total, symbolSize: 6, lineStyle: { width: 3, color: C.ink }, itemStyle: { color: C.ink } });
      chart("c-saldo", { tooltip: { formatter: moneyTip }, xAxis: axisCat(labels), yAxis: axisEur(), series });
      chart("c-verandering", {
        legend: { show: false },
        tooltip: { formatter: moneyTip },
        xAxis: axisCat(last12.map((p) => mndJ(p.year, p.period))),
        yAxis: axisEur(),
        series: [{ name: "Verandering", type: "bar", data: ch12, itemStyle: { color: signColor, ...barTop }, barMaxWidth: 22 }],
      });
    },
  };
};

/* ---------------------------------------------------------------- Debiteuren en crediteuren */
R.posten = (d) => {
  const ar = d.receivables, ap = d.payables;
  const relCols = [
    { key: "name", label: "Relatie" }, { key: "items", label: "Posten", num: true },
    { key: "total", label: "Open", num: true, fmt: (v) => eur(v, 2) }, { key: "overdue", label: "Vervallen", num: true, fmt: (v) => eur(v, 2) },
    { key: "max_days", label: "Langst vervallen", num: true, fmt: (v) => (v ? `${nf(v)} d` : "–") },
  ];
  const itemCols = [
    { key: "name", label: "Relatie" }, { key: "invoice_date", label: "Factuur", fmt: dmy }, { key: "due_date", label: "Vervalt", fmt: dmy },
    { key: "days", label: "Dagen", num: true, fmt: (v) => `<span class="pill ${v > 90 ? "bad" : v > 30 ? "warn" : "muted"}">${nf(v)} d</span>` },
    { key: "amount", label: "Open", num: true, fmt: (v) => eur(v, 2) },
  ];
  const html = head("Debiteuren en crediteuren", `Openstaande facturen ${vandaag()} van klanten (debiteuren) en leveranciers (crediteuren). ` +
      `Exact bewaart geen historiek van openstaande posten, dus deze pagina toont altijd de stand van vandaag, ook als je een vroeger jaar kiest.`) +
    `<div class="kpis c4">
      ${kpi({ label: "Debiteuren open", value: eur(ar.total), foot: aantal(ar.items, "factuur", "facturen") })}
      ${kpi({ label: "Debiteuren vervallen", value: eur(ar.overdue), foot: ar.total ? `${pctf(100 * ar.overdue / ar.total)} van het openstaande` : "" })}
      ${kpi({ label: "DSO", value: ar.dso_days == null ? "–" : `${nf(ar.dso_days)} <small>dagen</small>`, foot: "gemiddelde betaaltermijn klanten (zie Uitleg)" })}
      ${kpi({ label: "Crediteuren open", value: eur(ap.total), foot: `${eur(ap.d90p)} meer dan 90 dagen vervallen` })}
    </div>
    <div class="grid g2">
      ${card("Ouderdom", "Openstaand bedrag volgens het aantal dagen na de vervaldag", box("c-ageing"))}
      ${card("Ouderdom in cijfers", `Ter controle: grootboek 40 ${saldoKort(d, true)} ${eur(ar.ledger_400)}, grootboek 44 ${eur(ap.ledger_440)}`, ageingTabel(d))}
      ${card("Debiteuren per klant", "Klik op een kolom om te sorteren", table("t-ar-rel", relCols, ar.relations, "overdue"))}
      ${card("Crediteuren per leverancier", "Klik op een kolom om te sorteren", table("t-ap-rel", relCols, ap.relations, "overdue"))}
      ${card("Vervallen facturen van klanten", `${aantal(ar.overdue_items.length, "factuur", "facturen")}, langst vervallen eerst`, table("t-ar-items", itemCols, ar.overdue_items, "days"))}
      ${card("Vervallen facturen van leveranciers", `${aantal(ap.overdue_items.length, "factuur", "facturen")}, langst vervallen eerst`, table("t-ap-items", itemCols, ap.overdue_items, "days"))}
    </div>`;
  return {
    html, after: () => {
      renderTables();
      chart("c-ageing", {
        tooltip: { formatter: moneyTip },
        xAxis: axisCat(d.buckets.map((b) => b.label.replace(" tot ", "–").replace("Meer dan ", "> ").replace(" dagen", " d")), { axisLabel: { color: C.ink2, fontSize: 11.5, interval: 0 } }),
        yAxis: axisEur(),
        series: [
          { name: "Debiteuren", type: "bar", data: d.buckets.map((b) => ar[b.key]), itemStyle: { color: C.rev, ...barTop }, barMaxWidth: 26, barGap: "12%" },
          { name: "Crediteuren", type: "bar", data: d.buckets.map((b) => ap[b.key]), itemStyle: { color: C.cost, ...barTop }, barMaxWidth: 26 },
        ],
      });
    },
  };
};

/* ---------------------------------------------------------------- Klanten */
R.klanten = (d) => {
  const st = d.customer_stats, ps = d.months.filter((m) => m.period <= d.up_to_period).map((m) => m.period);
  const cols = [{ key: "name", label: "Klant" },
    ...ps.map((p) => ({ key: `m${p}`, label: mnd(p), num: true, fmt: (v) => (v ? nf(v) : "–") })),
    { key: "revenue", label: "Totaal", num: true, fmt: (v) => eur(v) }, { key: "share", label: "Aandeel", num: true, fmt: (v) => pctf(100 * v, 1) }];
  const rows = d.customers_all.map((c) => ({ ...c, ...Object.fromEntries(ps.map((p) => [`m${p}`, c.months[p - 1]])) }));
  const html = head("Klanten", `Omzet (rekeningen 70) per klant, ${periodeTekst(d)}. Een hoge concentratie bij één klant is een risico: valt die weg, dan valt een groot deel van de omzet weg.`) +
    `<div class="kpis c4">
      ${kpi({ label: "Klanten met omzet", value: nf(st.count), foot: periodeTekst(d) })}
      ${kpi({ label: "Aandeel grootste klant", value: st.top1_share == null ? "–" : pctf(100 * st.top1_share), foot: d.customers[0] ? esc(d.customers[0].name) : "" })}
      ${kpi({ label: "Aandeel top 5", value: st.top5_share == null ? "–" : pctf(100 * st.top5_share), foot: "van de omzet" })}
      ${kpi({ label: "Omzet", value: eur(st.total), cur: st.total, prev: vj(d, "revenue"), better: "up", vgl: "ytd" })}
    </div>
    ${card("Omzet per klant per maand", `De ${Math.min(8, d.customers_all.length)} grootste klanten${d.customers_all.length > 8 ? ", de rest samen als Overige" : ""}`, box("c-kl-maand", "tall"))}
    <div class="mt">${card("Alle klanten", "Klik op een kolom om te sorteren", table("t-klanten", cols, rows, "revenue"))}</div>`;
  return {
    html, after: () => {
      renderTables();
      chart("c-kl-maand", {
        tooltip: { formatter: (pp) => { const q = pp.filter((p) => p.value); return q.length ? moneyTip(q) + `<br>Totaal: <b>${eur(q.reduce((a, p) => a + p.value, 0))}</b>` : ""; } },
        xAxis: axisCat(ps.map(mnd)),
        yAxis: axisEur(),
        series: d.customers_monthly.map((c, i) => ({
          name: c.name, type: "bar", stack: "k", data: ps.map((p) => c.months[p - 1]), barMaxWidth: 30,
          itemStyle: { color: c.other ? C.other : C.cat[i % C.cat.length], borderColor: "#fff", borderWidth: 1 },
        })),
      });
    },
  };
};

/* ---------------------------------------------------------------- Uitleg (same text as in the report) */
const DEFINITIES = [
  ["Omzet", "rekeningen 70"], ["Bedrijfskosten", "rekeningen 60 tot 64: handelsgoederen, diensten, personeel, afschrijvingen, andere"],
  ["EBITDA", "bedrijfsopbrengsten (70–74) min bedrijfskosten zonder afschrijvingen (60, 61, 62, 64)"],
  ["Bedrijfsresultaat (EBIT)", "EBITDA min afschrijvingen en waardeverminderingen (63)"],
  ["Resultaat", "bedrijfsresultaat + financiële en niet-recurrente opbrengsten (75, 76) − kosten (65, 66) − belastingen (67, 77)"],
  ["Brutomarge", "omzet min handelsgoederen en grondstoffen (60); enkel getoond als rekeningen 60 gebruikt worden"],
  ["Liquide middelen", "saldo van de bankrekeningen (55) op het einde van de gekozen maand; bij de meest recente maand de stand van vandaag"],
  ["Debiteuren, crediteuren", "tegels: saldo van grootboek 40 en 44 op het einde van de gekozen maand (bij de meest recente maand: vandaag); ouderdom en lijsten: openstaande facturen vandaag"],
  ["DSO", "openstaande debiteuren ÷ omzet van de laatste 12 maanden × 365. Debiteuren zijn inclusief btw, omzet niet: de werkelijke betaaltermijn is dus wat korter"],
  ["Runway", "liquide middelen ÷ gemiddeld verlies van de laatste 3 maanden. Indicatief: resultaat is geen kasstroom"],
  ["Vergelijking", "dezelfde maanden van het vorige boekjaar"],
];
const WAT_TELT_MEE = `<ul class="r-list">
  <li>De indeling volgt het Belgisch minimumrekeningenstelsel (MAR/PCMN) volgens het begin van het rekeningnummer.</li>
  <li>Rekeningen 68/78 (belastingvrije reserves) en 69/79 (resultaatverwerking) tellen niet mee in het resultaat.</li>
  <li>Bezoldiging van bestuurders (618) valt volgens het rekeningenstelsel onder diensten en diverse goederen (61). Per klant kan Praevisio ze onder personeelskosten tonen.</li>
  <li>De lopende maand is nog niet afgesloten: standaard toont het dashboard tot en met de vorige maand. Kies rechtsboven een andere maand.</li>
  <li>Bedragen in de munt van het bedrijf in Exact, zonder btw (behalve debiteuren en crediteuren).</li>
</ul>`;

R.uitleg = (d) => {
  const html = head("Uitleg", "Wat betekenen de cijfers, waar komen ze vandaan en hoe gebruik je het dashboard?") +
    `<div class="grid g2">
      ${card("Begrippen", "", `<table class="r-def">${DEFINITIES.map(([a, b]) => `<tr><td><b>${esc(a)}</b></td><td>${esc(b)}</td></tr>`).join("")}</table>`)}
      ${card("Wat telt mee?", "", WAT_TELT_MEE)}
      ${card("Waar komen de cijfers vandaan?", "", `<ul class="r-list">
        <li>Uit de boekhouding in <b>Exact Online</b>, elke nacht automatisch opgehaald via Invantive. Bovenaan staat wanneer dat het laatst gebeurde.</li>
        <li>Wat vandaag in Exact geboekt wordt, staat morgen in het dashboard.</li>
        <li>Enkel wat het dashboard nodig heeft wordt bewaard: boekingen per rekening, namen van klanten en leveranciers, openstaande facturen. Geen contactgegevens en geen omschrijvingen van banklijnen.</li>
      </ul>`)}
      ${card("Zo gebruik je het dashboard", "", `<ul class="r-list">
        <li><b>Boekjaar en maand</b> kies je rechtsboven. Alle cijfers lopen van het begin van het boekjaar tot en met die maand.${d.divisions && d.divisions.length > 1 ? " Met de bedrijfskeuze bekijk je een ander bedrijf uit Exact." : ""}</li>
        <li><b>Pijltjes</b> vergelijken met dezelfde periode een jaar eerder. Groen = beter, rood = slechter.</li>
        <li><b>Beweeg met de muis</b> over een grafiek voor de exacte bedragen. Klik op een kolomtitel om een tabel te sorteren.</li>
        <li><b>PDF-rapport</b>: alle pagina's met uitleg, klaar voor een vergadering of de boekhouder.</li>
      </ul>`)}
      ${card("Vragen of een fout gezien?", "", `<p>Neem contact op met Praevisio: <a href="mailto:info@praevisio.be">info@praevisio.be</a>.
        Klopt een bedrag niet met Exact, vermeld dan de pagina, de rekening en de maand.</p>`)}
    </div>`;
  return { html, after: () => {} };
};

/* ================================================================ PDF report
   Every page in an A4-landscape print layout with a cover page and definitions.
   The browser's print dialog saves it as PDF (same approach as AmbuMetric). */
const RAPPORT = [
  ["overzicht", "Groen pijltje = beter, rood = slechter, vergeleken met dezelfde periode een jaar eerder."],
  ["resultaat", "Kosten staan met een minteken, zodat elke kolom optelt tot het subtotaal."],
  ["cash", ""],
  ["posten", ""],
  ["klanten", ""],
];

R.rapport = (d) => {
  const titel = PAGES.reduce((o, p) => ({ ...o, [p.id]: p.label }), {});
  const parts = RAPPORT.map(([id, uitleg]) => {
    const p = R[id](d);
    return { id, uitleg, after: p.after, html: p.html.replaceAll("Klik op een kolom om te sorteren", "") };
  });
  const kop = `<div class="r-kop"><span>${esc(S.me.app)} · ${esc(d.division.name)}</span><span>${periodeTekst(d)}</span></div>`;
  const html = `
    <div class="r-toolbar no-print">
      <button class="btn" type="button" id="r-terug">← Terug naar het dashboard</button>
      <span>Kies in het afdrukvenster <b>Opslaan als PDF</b> (liggend A4).</span>
      <button class="btn primary" type="button" id="r-print">Opslaan als PDF</button>
    </div>
    <section class="r-cover">
      <div class="brand"><div class="brand-mark"><svg viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="2.6" stroke-linecap="round"><path d="M5 20v-7M12 20V5M19 20v-10"/></svg></div><div><b>${esc(S.me.app)}</b><small>by Praevisio</small></div></div>
      <h1>${esc(d.division.name)}</h1>
      <p class="r-sub">Financieel rapport ${periodeTekst(d)}</p>
      <div class="r-cover-grid">
        <div>
          <h3>Inhoud</h3>
          <ol>${parts.map((p) => `<li>${esc(titel[p.id])}</li>`).join("")}<li>Begrippen</li></ol>
        </div>
        <div>
          <h3>Over dit rapport</h3>
          <p>Gebaseerd op de boekhouding in Exact Online (boekjaar ${d.year}, periode 1 tot en met ${d.up_to_period}).
            ${d.comparison.ytd_complete ? `Vergelijkingen gaan over dezelfde periode in ${d.year - 1}.` : esc(startTekst(d))}</p>
          <p>Openstaande facturen (debiteuren en crediteuren) zijn de stand op ${dmy((d.sync || {}).last_ok)}: Exact bewaart daarvan geen historiek.</p>
          <p>Vertrouwelijk: bevat bedragen en namen van klanten en leveranciers.</p>
          <p class="muted">Opgemaakt op ${new Date().toLocaleDateString("nl-BE")} · gegevens van ${tijd((d.sync || {}).last_ok)}</p>
        </div>
      </div>
    </section>
    ${parts.map((p, i) => `<section class="r-section">${kop}<div class="r-num">${i + 1}</div>${p.uitleg ? p.html.replace("</p></div>", ` ${esc(p.uitleg)}</p></div>`) : p.html}</section>`).join("")}
    <section class="r-section">${kop}<div class="r-num">${parts.length + 1}</div>${head("Begrippen", "Zo worden de cijfers in dit rapport berekend.")}
      <div class="grid g2">
        ${card("Begrippen", "", `<table class="r-def">${DEFINITIES.map(([a, b]) => `<tr><td><b>${esc(a)}</b></td><td>${esc(b)}</td></tr>`).join("")}</table>`)}
        ${card("Wat telt mee?", "", WAT_TELT_MEE)}
      </div>
    </section>`;
  return {
    html, after: () => {
      for (const p of parts) p.after();
      $("r-terug").addEventListener("click", () => { location.hash = "#overzicht"; });
      $("r-print").addEventListener("click", () => window.print());
      if (S.autoPrint) { S.autoPrint = false; setTimeout(() => window.print(), 500); }
    },
  };
};

/* ================================================================ admin: all clients */
async function api(method, url, body) {
  const r = await fetch(url, { method, headers: body ? { "Content-Type": "application/json" } : {}, body: body ? JSON.stringify(body) : undefined });
  if (r.status === 401) { location.href = "/login"; throw new Error("Niet aangemeld"); }
  const res = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(res.detail || r.statusText);
  return res;
}

const syncPill = (s) => {
  if (!s) return `<span class="pill warn">nog nooit</span>`;
  const fout = s.last_status && s.last_status !== "ok";
  return `${s.last_ok ? tijd(s.last_ok) : "nog nooit gelukt"}` +
    (fout ? ` <span class="pill bad">laatste poging mislukt</span>` : s.stale ? ` <span class="pill bad">verouderd</span>` : ` <span class="pill good">ok</span>`) +
    (fout ? `<div class="fout-detail">${esc(tijd(s.last_attempt))}: ${esc(s.last_error)}</div>` : "");
};

R.beheer = () => {
  const html = head("Alle klanten", "Synchronisatie met Exact, gebruikers en de rekeningindeling per klant. Enkel zichtbaar voor Praevisio.") +
    `<div id="adm-box"><div class="card empty">Laden…</div></div>`;
  return { html, after: laadBeheer };
};

async function laadBeheer() {
  const box = $("adm-box");
  let a;
  try { a = await api("GET", "/api/admin/klanten"); } catch (err) { box.innerHTML = `<div class="card empty">Kon het overzicht niet laden: ${esc(err.message)}</div>`; return; }
  const rijen = a.klanten.map((k) => `<tr>
    <td><b>${esc(k.naam)}</b><br><span class="muted">${esc(k.slug)}</span></td>
    <td>${syncPill(k.sync)}</td>
    <td>${aantal(k.bedrijven, "bedrijf", "bedrijven")}<br><span class="muted">${k.jaren.length ? `boekjaren ${k.jaren[0]}–${k.jaren[k.jaren.length - 1]}` : "geen boekingen"}</span></td>
    <td>${k.gebruikers.length ? k.gebruikers.map((g) => `${esc(g.email)} ${g.tweestap ? `<span class="pill good">tweestap</span>` : `<span class="pill warn">nog geen tweestap</span>`}<br><span class="muted">laatst aangemeld ${utcTijd(g.laatste_login)}</span>`).join("<br>") : `<span class="muted">geen gebruikers</span>`}</td>
    <td>${a.opties.map((o) => `<label class="check"><input type="checkbox" data-klant="${esc(k.slug)}" data-optie="${esc(o.key)}" ${k.opties.includes(o.key) ? "checked" : ""}> ${esc(o.label)}</label>`).join("")}<span class="save-status" id="st-${esc(k.slug)}"></span></td>
    <td class="acties"><button type="button" class="btn" data-open="${esc(k.slug)}">Openen</button></td></tr>`).join("");
  box.innerHTML =
    card(`Klanten (${a.klanten.length})`, "Laatste synchronisatie = laatste geslaagde nachtelijke synchronisatie met Exact Online via Invantive.",
      `<div class="table-wrap"><table class="geb"><thead><tr><th>Klant</th><th>Laatste synchronisatie</th><th>Gegevens</th><th>Gebruikers</th><th>Rekeningindeling</th><th></th></tr></thead><tbody>${rijen}</tbody></table></div>`) +
    `<div class="grid g2 mt">${card("Synchronisatie mislukt?", "", `<ul class="r-list">
        <li><b>Exact-autorisatie verlopen</b> (itgeneor559, na 30 dagen zonder gebruik): Invantive Cloud → de database → datacontainer <code>eol</code> → <b>Refresh Authorization</b>, daarna aanmelden bij Exact. Daarna op de server: <code>fin sync &lt;klant&gt;</code>.</li>
        <li><b>Login geweigerd</b> (HTTP 401): klopt de Invantive-gebruiker en het wachtwoord in het secrets-bestand nog?</li>
        <li>Logs op de server: <code>journalctl -u fin-sync</code>.</li></ul>`)}
      ${card("Praevisio-accounts", "Zien alle klanten", `<div class="table-wrap"><table class="geb"><thead><tr><th>E-mail</th><th>Tweestap</th><th>Laatst aangemeld</th></tr></thead><tbody>
        ${a.admins.map((x) => `<tr><td>${esc(x.email)}</td><td>${x.tweestap ? `<span class="pill good">aan</span>` : `<span class="pill warn">nog niet ingesteld</span>`}</td><td>${utcTijd(x.laatste_login)}</td></tr>`).join("")}</tbody></table></div>`)}</div>` +
    `<div class="mt">${card("Logboek", "Laatste 50 wijzigingen", `<div class="table-wrap"><table class="geb"><thead><tr><th>Wanneer</th><th>Klant</th><th>Door</th><th>Wat</th><th>Betreft</th></tr></thead><tbody>
      ${a.logboek.map((x) => `<tr><td>${utcTijd(x.tijdstip)}</td><td>${esc(x.klant || "–")}</td><td>${esc(x.door)}</td><td>${esc(x.actie)}</td><td>${esc(x.betreft)}</td></tr>`).join("") || `<tr><td colspan="5" class="empty">Nog niets</td></tr>`}</tbody></table></div>`)}</div>`;
  box.addEventListener("change", async (e) => {
    const cb = e.target.closest("input[data-optie]");
    if (!cb) return;
    const slug = cb.dataset.klant, st = $(`st-${slug}`);
    const opties = [...box.querySelectorAll(`input[data-klant="${CSS.escape(slug)}"]:checked`)].map((x) => x.dataset.optie);
    st.className = "save-status"; st.textContent = "…";
    try { await api("PUT", `/api/admin/klanten/${encodeURIComponent(slug)}/opties`, { opties }); st.className = "save-status ok"; st.textContent = "✓"; S.needReload = slug === S.klant; }
    catch (err) { st.className = "save-status err"; st.textContent = err.message; }
  });
  box.addEventListener("click", (e) => {
    const b = e.target.closest("button[data-open]");
    if (b) kiesKlant(b.dataset.open, "overzicht");
  });
}

/* ================================================================ own account (name, password, two-step login) */
function renderTweestap(stap) {
  const el = $("tweestap");
  if (!el) return;
  if (S.me.tweestap) {
    el.innerHTML = `<p><span class="pill good">Aan</span> Bij het aanmelden vraagt het dashboard telkens ook de code uit je app.</p>
      <p class="muted">Verplicht voor iedereen, dus uitzetten kan niet. Nieuwe telefoon of telefoon kwijt? Vraag Praevisio (info@praevisio.be) om het opnieuw in te stellen.</p>`;
  } else if (stap) {
    el.innerHTML = `<ol class="stappen">
        <li>Installeer op je telefoon een authenticator-app, bv. <b>Microsoft Authenticator</b> of <b>Google Authenticator</b> (gratis).</li>
        <li>Kies in de app <b>Account toevoegen</b> (Microsoft: "Ander account", Google: "+") en <b>scan deze QR-code</b>:
          <img class="tweestap-qr" src="${esc(stap.qr)}" alt="QR-code om het dashboard toe te voegen aan je authenticator-app" width="200" height="200">
          <details class="tweestap-alt"><summary>Scannen lukt niet?</summary>
            Kies in de app <b>code handmatig invoeren</b>, accountnaam <b>Praevisio Financieel</b>, en typ deze sleutel (spaties mogen):
            <div class="tweestap-sleutel">${esc(stap.sleutel)}</div>
            Open je het dashboard op dezelfde telefoon als de app? Dan kan je ook <a href="${esc(stap.uri)}">deze link</a> aantikken.
          </details></li>
        <li>Typ hieronder de code van 6 cijfers die de app nu toont.</li>
      </ol>
      <form id="ts-aan" class="pw-form">
        <label>Code uit de app<input type="text" id="ts-code" inputmode="numeric" maxlength="7" autocomplete="one-time-code" required></label>
        <div><button class="btn primary" type="submit">Aanzetten</button> <button class="btn" type="button" id="ts-stop">Annuleren</button> <span class="save-status" id="ts-status"></span></div>
      </form>`;
    $("ts-stop").addEventListener("click", () => renderTweestap());
    $("ts-aan").addEventListener("submit", async (e) => {
      e.preventDefault();
      const st = $("ts-status"); st.className = "save-status"; st.textContent = "…";
      try {
        await api("POST", "/api/2fa/aan", { code: $("ts-code").value });
        S.me.tweestap = true; renderTweestap();
        $("tweestap").insertAdjacentHTML("afterbegin", `<p class="save-status ok">✓ Tweestapsverificatie staat aan.${S.verplichtModus ? " Het dashboard wordt nu geopend…" : ""}</p>`);
        if (S.verplichtModus) setTimeout(() => { location.hash = ""; location.reload(); }, 1500);
      } catch (err) { st.className = "save-status err"; st.textContent = err.message; }
    });
    $("ts-code").focus();
  } else {
    el.innerHTML = `<p><span class="pill warn">Nog niet ingesteld</span></p><button class="btn primary" type="button" id="ts-start">Instellen</button> <span class="save-status" id="ts-status"></span>`;
    $("ts-start").addEventListener("click", async () => {
      try { renderTweestap(await api("POST", "/api/2fa/start")); }
      catch (err) { $("ts-status").className = "save-status err"; $("ts-status").textContent = err.message; }
    });
  }
}

R.account = () => {
  const min = S.me.min_pw || 12;
  const tsCard = card("Tweestapsverificatie", "Na je wachtwoord vraagt het dashboard een code van 6 cijfers uit een app op je telefoon. Verplicht voor iedereen, omdat het dashboard vertrouwelijke financiële gegevens toont.", `<div id="tweestap"></div>`);
  const html = head("Mijn account", `Aangemeld als ${esc(S.me.email)}.`) +
    (S.verplichtModus ? `<div class="note"><b>Nog één stap voor je verder kan.</b> Het dashboard toont vertrouwelijke financiële gegevens. Daarom is tweestapsverificatie verplicht. Klik op <b>Instellen</b> en volg de stappen; het duurt ongeveer een minuut.</div>${tsCard}<div class="mt"></div>` : "") +
    `<div class="grid g-2">` +
    card("Naam", "", `
      <form id="naam-form" class="pw-form">
        <label>Voornaam<input type="text" id="me-vn" maxlength="50" autocomplete="given-name" required value="${esc(S.me.voornaam || "")}"></label>
        <label>Achternaam<input type="text" id="me-an" maxlength="50" autocomplete="family-name" required value="${esc(S.me.achternaam || "")}"></label>
        <div><button class="btn primary" type="submit">Naam opslaan</button> <span class="save-status" id="naam-status"></span></div>
      </form>`) +
    card("Nieuw wachtwoord", `Minstens ${min} tekens. Tip: gebruik een zin van een paar woorden of een wachtwoordbeheerder. Na het wijzigen word je op je andere toestellen afgemeld.`, `
      <form id="pw-form" class="pw-form" autocomplete="on">
        <input type="text" name="username" value="${esc(S.me.email)}" autocomplete="username" hidden>
        <label>Huidig wachtwoord<input type="password" id="pw-huidig" autocomplete="current-password" required></label>
        <label>Nieuw wachtwoord<input type="password" id="pw-nieuw" autocomplete="new-password" minlength="${min}" maxlength="72" required></label>
        <label>Herhaal nieuw wachtwoord<input type="password" id="pw-herhaal" autocomplete="new-password" required></label>
        <div><button class="btn primary" type="submit">Wachtwoord wijzigen</button> <span class="save-status" id="pw-status"></span></div>
      </form>`) + `</div>` +
    (S.verplichtModus ? "" : `<div class="mt">${tsCard}</div>`);
  return {
    html, after: () => {
      renderTweestap();
      $("naam-form").addEventListener("submit", async (e) => {
        e.preventDefault();
        const st = $("naam-status"); st.className = "save-status"; st.textContent = "…";
        try {
          Object.assign(S.me, await api("PUT", "/api/naam", { voornaam: $("me-vn").value, achternaam: $("me-an").value }));
          $("user").textContent = S.me.naam || S.me.email;
          st.className = "save-status ok"; st.textContent = "✓ Opgeslagen";
        } catch (err) { st.className = "save-status err"; st.textContent = err.message; }
      });
      $("pw-form").addEventListener("submit", async (e) => {
        e.preventDefault();
        const st = $("pw-status"), nieuw = $("pw-nieuw").value;
        st.className = "save-status err";
        if (nieuw !== $("pw-herhaal").value) { st.textContent = "De nieuwe wachtwoorden zijn niet gelijk"; return; }
        if (nieuw.length < min) { st.textContent = `Minstens ${min} tekens`; return; }
        st.className = "save-status"; st.textContent = "…";
        try {
          await api("POST", "/api/wachtwoord", { huidig: $("pw-huidig").value, nieuw });
          $("pw-form").reset();
          st.className = "save-status ok"; st.textContent = "✓ Je wachtwoord is gewijzigd";
        } catch (err) { st.className = "save-status err"; st.textContent = err.message; }
      });
    },
  };
};

/* ================================================================ sync notice, filters, nav, loading */
function toonSync(s) {
  const el = $("melding");
  if (!s || !s.stale) { el.hidden = true; return; }
  const fout = s.last_status && s.last_status !== "ok";
  let tekst = s.last_ok
    ? `<b>Let op: de gegevens zijn van ${tijd(s.last_ok)}.</b> ${fout ? "De laatste synchronisatie met Exact Online is mislukt" : "Sindsdien is er niet meer gesynchroniseerd met Exact Online"}, dus recente boekingen ontbreken.`
    : `<b>Er is nog geen geslaagde synchronisatie met Exact Online.</b>`;
  if (S.me.rol === "admin") {
    if (fout) tekst += ` Fout (${tijd(s.last_attempt)}): <span class="fout-detail">${esc((s.last_error || "").split(" | ")[0])}</span> Zie <a href="#beheer">Alle klanten</a>.`;
  } else tekst += " Praevisio bekijkt dit. Blijft het zo, neem dan contact op (info@praevisio.be).";
  el.innerHTML = tekst;
  el.hidden = false;
}

function vulFilters(d) {
  const fb = $("f-bedrijf"), fj = $("f-jaar"), ft = $("f-tot");
  fb.innerHTML = d.divisions.map((x) => `<option value="${x.code}">${esc(x.name)}</option>`).join("");
  fb.value = d.division.code; fb.hidden = d.divisions.length < 2;
  fj.innerHTML = d.years.map((y) => `<option value="${y}">Boekjaar ${y}</option>`).join("");
  fj.value = d.year; fj.hidden = false;
  const max = Math.max(d.last_period, d.up_to_period);
  ft.innerHTML = Array.from({ length: max }, (_, i) => i + 1)
    .map((p) => `<option value="${p}">t.e.m. ${MAANDEN_LANG[p - 1]}${p === d.last_period && p > d.up_to_period ? " (lopend)" : ""}</option>`).join("");
  ft.value = d.up_to_period; ft.hidden = false;
  $("rapport").hidden = false;
}

function buildNav() {
  const admin = S.me.rol === "admin";
  $("nav").innerHTML = PAGES.map((p) => (p.hidden || (p.admin && !admin)) ? "" : p.sep ? `<div class="sep"></div>` :
    `<a href="#${p.id}" data-p="${p.id}">${esc(p.label)}${p.admin ? `<span class="lock">Praevisio</span>` : ""}</a>`).join("");
}

function currentPage() {
  const h = location.hash.slice(1), p = PAGES.find((x) => x.id === h);
  return p && !(p.admin && S.me.rol !== "admin") ? h : "overzicht";
}
const ZONDER_DATA = new Set(["account", "beheer", "uitleg"]);

function render() {
  if (!S.data) return;
  disposeCharts();
  S.tables = {};
  const page = currentPage(), d = S.data;
  S.rapport = page === "rapport";
  document.body.classList.toggle("rapport", S.rapport);
  document.title = S.rapport && !d.empty
    ? `Financieel rapport ${d.division.name} ${d.year} tm ${MAANDEN_LANG[d.up_to_period - 1]}`  // = PDF file name
    : "Financieel dashboard";
  if (S.rapport) window.scrollTo(0, 0);
  document.querySelectorAll("#nav a").forEach((a) => a.classList.toggle("active", a.dataset.p === page));
  const nav = $("nav"), act = nav.querySelector("a.active");  // on a phone the menu is one row: keep the active page in view
  if (act && nav.scrollWidth > nav.clientWidth) nav.scrollLeft += act.getBoundingClientRect().left - nav.getBoundingClientRect().left - (nav.clientWidth - act.offsetWidth) / 2;
  if (d.empty && !ZONDER_DATA.has(page)) {
    $("content").innerHTML = head(PAGES.find((p) => p.id === page).label, "") +
      `<div class="card empty">Voor ${esc(d.meta.klant)} zijn nog geen boekingen ingelezen. De cijfers verschijnen na de eerste synchronisatie met Exact Online.</div>`;
    return;
  }
  const { html, after } = R[page](d);
  $("content").innerHTML = html;
  after();
}

async function load() {
  $("loading").hidden = false;
  try {
    const params = new URLSearchParams({ klant: S.klant });
    if (S.jaar) params.set("jaar", S.jaar);
    if (S.tot) params.set("tot", S.tot);
    if (S.bedrijf) params.set("bedrijf", S.bedrijf);
    S.data = await api("GET", "/api/dashboard?" + params);
    const d = S.data;
    $("klantnaam").textContent = d.empty ? d.meta.klant : d.division.name;
    const s = d.sync;
    $("bronregel").textContent = `Exact Online via Invantive · ${s && s.last_ok ? `laatste synchronisatie ${tijd(s.last_ok)}` : "nog niet gesynchroniseerd"}`;
    toonSync(s);
    if (d.empty) ["f-bedrijf", "f-jaar", "f-tot", "rapport"].forEach((id) => { $(id).hidden = true; });
    else vulFilters(d);
    render();
  } catch (err) {
    $("content").innerHTML = `<div class="card empty">Kon de gegevens niet laden: ${esc(err.message)}</div>`;
  } finally {
    $("loading").hidden = true;
  }
}

function kiesKlant(slug, pagina) {
  S.klant = slug; S.data = null; S.jaar = S.tot = S.bedrijf = null;
  $("f-klant").value = slug;
  if (pagina && location.hash !== `#${pagina}`) history.replaceState(null, "", `#${pagina}`);
  load();
}

/* first login: the server refuses all data until two-step login is set up, so show only the setup */
function verplichteTweestap() {
  S.verplichtModus = true;
  $("nav").innerHTML = `<a href="#account" class="active">Mijn account</a>`;
  $("klantnaam").textContent = "Tweestapsverificatie instellen";
  $("bronregel").textContent = "";
  const { html, after } = R.account();
  $("content").innerHTML = html;
  after();
}

/* ================================================================ init */
async function init() {
  S.me = await api("GET", "/api/me");
  $("user").textContent = S.me.naam || S.me.email;
  if (!S.me.tweestap) { verplichteTweestap(); return; }
  buildNav();
  if (!S.me.klanten.length) {
    $("content").innerHTML = S.me.rol === "admin" ? "" : `<div class="card empty">Er is nog geen klant aan je account gekoppeld.</div>`;
    if (S.me.rol === "admin") { const { html, after } = R.beheer(); $("content").innerHTML = html; after(); }
    return;
  }
  S.klant = S.me.klanten[0].slug;
  const fk = $("f-klant");
  if (S.me.klanten.length > 1) {
    fk.innerHTML = S.me.klanten.map((k) => `<option value="${esc(k.slug)}">${esc(k.naam)}</option>`).join("");
    fk.hidden = false;
    fk.addEventListener("change", () => kiesKlant(fk.value));
  }
  $("f-bedrijf").addEventListener("change", (e) => { S.bedrijf = +e.target.value; S.jaar = S.tot = null; load(); });
  $("f-jaar").addEventListener("change", (e) => { S.jaar = +e.target.value; S.tot = null; load(); });
  $("f-tot").addEventListener("change", (e) => { S.jaar = S.data.year; S.tot = +e.target.value; load(); });
  $("rapport").addEventListener("click", () => {
    S.autoPrint = true;
    if (location.hash === "#rapport") render(); else location.hash = "#rapport";
  });
  window.addEventListener("hashchange", () => { if (S.needReload) { S.needReload = false; load(); } else render(); });
  load();
}
init();
