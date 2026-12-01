"""metrics JSON -> one self-contained HTML page (spec sections 1-8). Reads only; never calculates."""
import re
from datetime import date
from html import escape

from .charts import bar_chart, stacked_bar_chart
from .format import fmt, fmt_value, status_class, title_for

KEY_ROWS = [("Revenue", "revenue"), ("Revenue YoY", "revenue_yoy"), ("Gross margin", "gross_margin"),
            ("EBITDA", "ebitda"), ("EBITDA margin", "ebitda_margin"), ("Total funded debt", "total_funded_debt"),
            ("Gross leverage", "gross_leverage"), ("Net leverage", "net_leverage"), ("FCCR", "fccr"),
            ("Current ratio", "current_ratio"), ("Quick ratio", "quick_ratio"), ("Free cash flow", "fcf")]
MARGIN_ROWS = [("Gross", "gross_margin"), ("Operating", "operating_margin"), ("Net", "net_margin"),
               ("EBITDA", "ebitda_margin")]
LIQ_ROWS = [("Cash", "cash"), ("Current ratio", "current_ratio"), ("Quick ratio", "quick_ratio")]
CF_ROWS = [("Operating cash flow", "cfo"), ("Capex", "capex"), ("Free cash flow", "fcf"),
           ("Distributions", "distributions")]
WC_ROWS = [("Inventory days", "dio"), ("Receivable days", "dso"), ("Payable days", "dpo"),
           ("Cash conversion cycle", "ccc")]

CSS = """
:root{--bg:#fbfaf7;--card:#fff;--fg:#1b2430;--muted:#5f6b7a;--line:#e3e0d8;--accent:#16365c;
--bar:#5b84b1;--hi:#16365c;--seg2:#2f8f83;--marker:#1b2430;--ok:#1b2430;--est:#9a5b00;--estbg:#fff3df;--na:#8a93a0;
--good:#2e7d4f;--bad:#b3261e}
@media (prefers-color-scheme:dark){:root{--bg:#12161c;--card:#1a2029;--fg:#e7ebf0;--muted:#9aa5b4;
--line:#2b3340;--accent:#9cc1ea;--bar:#5b8fc6;--hi:#a9c8ee;--seg2:#4fb3a5;--marker:#e7ebf0;--ok:#e7ebf0;--est:#f0b866;
--estbg:#3a2c14;--na:#7d8796;--good:#6cc596;--bad:#f08a80}}
.alert{margin-top:10px;padding:8px 12px;border:1px solid var(--bad);border-radius:8px;color:var(--bad)}
*{box-sizing:border-box}.tw{overflow-x:auto;-webkit-overflow-scrolling:touch}body{margin:0;background:var(--bg);color:var(--fg);
font:14px/1.45 -apple-system,BlinkMacSystemFont,"Segoe UI",Inter,Helvetica,Arial,sans-serif}
main{max-width:980px;margin:0 auto;padding:24px 16px 48px}
header h1{font-size:26px;margin:0 0 2px;letter-spacing:-.01em}
.sub{color:var(--muted);font-size:13px}.banner{margin:14px 0;padding:8px 12px;border:1px dashed var(--accent);
border-radius:6px;color:var(--accent);font-weight:600;font-size:13px}
.legend{display:flex;flex-wrap:wrap;gap:14px;font-size:12px;color:var(--muted);margin-bottom:8px}
section{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:16px 18px;margin:14px 0}
h2{font-size:15px;margin:0 0 10px;color:var(--accent);text-transform:uppercase;letter-spacing:.04em}
h2 .n{color:var(--muted);margin-right:8px}
table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}
th,td{padding:5px 8px;border-bottom:1px solid var(--line);text-align:right;white-space:nowrap}
th:first-child,td:first-child{text-align:left}thead th{color:var(--muted);font-weight:600;font-size:12px}
.v.ok{color:var(--ok)}.v.est{color:var(--est);background:var(--estbg);border-radius:3px;padding:0 3px}
.v.na{color:var(--na);font-style:italic}sup a{color:var(--muted);text-decoration:none;font-size:10px;margin-left:2px}sup{visibility:hidden}tr:hover sup,.stat:hover sup{visibility:visible}td.miss{text-align:left;color:var(--na);white-space:normal}.nochart{border:1px dashed var(--line);border-radius:8px;padding:28px 16px;color:var(--na);text-align:center}
.grid{display:grid;grid-template-columns:2fr 1fr;gap:16px;align-items:start}
.stat{border-left:3px solid var(--line);padding:4px 10px;margin-bottom:8px}.note a{color:var(--accent)}.latestq{margin-top:14px;padding-top:10px;border-top:1px dashed var(--line)}.latestq .k{color:var(--muted);font-size:12px;margin-bottom:4px}.valbox{display:grid;grid-template-columns:repeat(3,1fr);gap:10px;margin-top:12px}@media (max-width:720px){.valbox{grid-template-columns:1fr}}.stat .k{color:var(--muted);font-size:12px}
.stat .x{font-size:18px;font-weight:600}.note{color:var(--muted);font-size:12px;margin-top:6px}
.chart{width:100%;height:auto}.chart .bar{fill:var(--bar)}.chart .bar.hi{fill:var(--hi)}.chart .bar.est{fill:var(--est);opacity:.8}.chart .tag{fill:var(--hi);font-weight:700}.seg.s0,.sw.s0{fill:var(--bar);background:var(--bar)}.seg.s1,.sw.s1{fill:var(--seg2);background:var(--seg2)}.seg.s2,.sw.s2{fill:#7a5ea8;background:#7a5ea8}.seg.s3,.sw.s3{fill:#5a6878;background:#5a6878}.seg.s4,.sw.s4{fill:#b04a5a;background:#b04a5a}.seg.grey,.sw.grey{fill:var(--na);background:var(--na)}.sw{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:6px;vertical-align:-1px}
.chart .marker{fill:var(--card);stroke:var(--marker);stroke-width:2}.chart .axis{stroke:var(--line)}
.chart text{fill:var(--muted);font-size:10px}.chart .lbl{font-size:9px}.chart .val{fill:var(--fg);font-weight:600}.chart .top{fill:var(--fg)}
.chart .gap{fill:var(--na);font-style:italic}
.pass{color:var(--good);font-weight:600}.fail{color:var(--bad);font-weight:600}
ol.src{padding-left:22px;font-size:12px}ol.src li{margin:2px 0}ol.src a{color:var(--accent)}
ul.q{margin:6px 0 0;padding-left:18px;font-size:12px}ul.q li{margin:2px 0}
@media (max-width:720px){.grid{grid-template-columns:1fr}th,td{padding:4px 5px;font-size:12px}}
@media print{body{background:#fff}section{break-inside:avoid;border-color:#ccc}.banner{border-color:#999;color:#555}}
"""


def _money_text(s: str) -> str:
    """Check details carry raw dollar integers; show exact $ millions so any gap stays visible (display only)."""
    def one(m):
        tok = m.group()
        if re.fullmatch(r"(19|20)\d{6}", tok):   # looks like a YYYYMMDD date: leave it
            return tok
        return f"${float(tok) / 1e6:,.0f}m"
    return re.sub(r"\b\d{7,}(?:\.0)?\b", one, s)


def _cell(rec: dict | None) -> str:
    if rec is None:
        return '<span class="v na">n/a</span>'
    srcs = "".join(f'<sup><a href="#{escape(s)}">{escape(s)}</a></sup>' for s in rec.get("sources", [])[:2])
    return (f'<span class="v {status_class(rec.get("status", "ok"))}" title="{escape(title_for(rec))}">'
            f'{escape(fmt(rec))}</span>{srcs}')


QUIET_FLAGS = {"q4_derived", "from_ytd"}


def _causes(rec: dict) -> list[str]:
    """The underlying reason(s) a figure is not plain 'ok': a missing input item, or a named stand-in flag."""
    st = rec.get("status")
    if st == "estimated":
        return [f for f in rec.get("flags", []) if f not in QUIET_FLAGS and f != "review"] or ["estimated"]
    reason = rec.get("reason") or st or ""
    m = re.match(r"^([a-z_0-9]+) (?:not reported|not available|not tagged|reported in other)", reason)
    if m:
        return [m.group(1)]
    if reason.startswith("no interest expense"):
        return ["interest_expense"]
    if "bucket not tagged" in reason:
        return ["maturity_schedule"]
    if reason.startswith("no share price"):
        return ["share_price"]
    if reason.startswith("total funded debt"):
        return ["debt"]
    return [reason]


def _table(metrics: dict, rows, periods, labels=None) -> str:
    head = "".join(f"<th>{escape((labels or {}).get(p, p) if labels else p)}</th>" for p in periods)

    def row(name, key):
        recs = [metrics.get(key, {}).get(p) for p in periods]
        if periods and all(r is not None and r.get("status") == "unavailable" for r in recs):
            causes = sorted({c for r in recs for c in _causes(r)})
            tip = escape(" | ".join(sorted({r.get("reason") or "" for r in recs})))
            return (f'<tr><td>{escape(name)}</td><td colspan="{len(periods)}" class="miss" title="{tip}">'
                    f'<span class="v na">not disclosed</span> — {escape(", ".join(causes))} not tagged in the filings</td></tr>')
        return f"<tr><td>{escape(name)}</td>" + "".join(f"<td>{_cell(r)}</td>" for r in recs) + "</tr>"

    body = "".join(row(name, key) for name, key in rows)
    return f'<div class="tw"><table><thead><tr><th></th>{head}</tr></thead><tbody>{body}</tbody></table></div>'


def _stat(label: str, rec: dict | None, note: str = "") -> str:
    n = f'<div class="note">{escape(note)}</div>' if note else ""
    return f'<div class="stat"><div class="k">{escape(label)}</div><div class="x">{_cell(rec)}</div>{n}</div>'


def _chart_or_note(points: list, value_key: str, metric: dict, what: str, chart: str) -> str:
    if points and any(p.get(value_key) is not None for p in points):
        return chart
    causes = sorted({c for r in (metric or {}).values() for c in _causes(r) if r.get("status") != "ok"})
    return (f'<div class="nochart">{escape(what)} chart not available — '
            f'{escape(", ".join(causes) or "no data")} not tagged in the filings.</div>')


def _first(metrics: dict, key: str):
    d = metrics.get(key) or {}
    return next(iter(d.items()), (None, None))


def _section(sid: str, n: int, title: str, body: str) -> str:
    return f'<section id="{sid}"><h2><span class="n">{n:02d}</span>{escape(title)}</h2>{body}</section>'


def render_report(metrics: dict) -> str:
    c, per, M, S = metrics["company"], metrics["periods"], metrics["metrics"], metrics["series"]
    cols, labels = per["columns"], per.get("labels", {})
    name = c.get("name") or c.get("ticker") or ""
    fye = c.get("fiscal_year_end") or ""
    fye_txt = f"{fye[:2]}/{fye[2:]}" if len(fye) == 4 else fye

    # 1 key table
    mk = metrics.get("market") or {}
    price_note = (f"Price ${mk['price']:,.2f} as of {mk.get('as_of', '')} · source: {mk.get('source', '')}"
                  if mk.get("price") is not None else "No share price in the input (needs FMP / market data)")
    valuation = ('<div class="valbox">' +
                 _stat("Market cap", _first(M, "market_cap")[1]) +
                 _stat("Enterprise value", _first(M, "enterprise_value")[1]) +
                 _stat("EV / EBITDA (" + (_first(M, "ev_to_ebitda")[0] or "") + ")", _first(M, "ev_to_ebitda")[1]) +
                 f'</div><div class="note">{escape(price_note)}</div>')
    lq = metrics.get("latest_10q")
    if lq:
        qk = lq["quarter"]
        link = (f' · <a href="{escape(lq["url"])}">{escape(lq["form"])} filed {escape(str(lq.get("filed") or ""))}</a>'
                if lq.get("url") else "")
        latest = (f'<div class="latestq"><div class="k">Latest quarter ({escape(lq["form"])}, '
                  f'{escape(qk)}, ended {escape(lq["period_end"])})</div><div class="valbox">'
                  + _stat("Quarter revenue", M.get("latest_quarter_revenue", {}).get(qk))
                  + _stat("Year-to-date revenue", M.get("ytd_revenue", {}).get(qk))
                  + f'</div><div class="note">10-Qs are used for this box and the written context only; '
                    f'all other figures come from the 10-K{link}.</div></div>')
    else:
        last_fy = cols[-1] if cols else ""
        latest = (f'<div class="latestq"><div class="note">Latest filing is the {escape(last_fy)} 10-K; '
                  f'no 10-Q since.</div></div>')
    key = _section("key", 1, "Key metrics (10-K)", _table(M, KEY_ROWS, cols) + latest + valuation +
                   '<div class="note">Hover any figure for its formula, inputs and flags. '
                   'Amber = estimated (a stand-in input is named); grey = not disclosed / n.m. / n/a.</div>')

    # 2 revenue (annual, 10-K only)
    ar = S.get("annual_revenue", [])
    rev_chart = bar_chart(ar, "value", unit="usd", top_key="yoy", top_unit="fraction")
    cagr_k, cagr = _first(M, "revenue_cagr_3y")
    cagr_label = "3-year revenue CAGR (" + (cagr_k or "") + ")"
    rev = _section("revenue", 2, "Revenue", f'<div class="grid"><div>{rev_chart}'
                   f'<div class="note">Annual revenue from the 10-Ks. Label above each bar: YoY growth.</div></div>'
                   f'<div>{_stat(cagr_label, cagr)}</div></div>')

    # 3 margins
    trend_keys = [p["label"] for p in S.get("margin_trend", [])]
    last = trend_keys[-1] if trend_keys else None
    bp = "".join(_stat(f"{lbl} margin change, {last}", M.get(k, {}).get(last))
                 for lbl, k in [("Gross", "gross_margin_change_bp"), ("Operating", "operating_margin_change_bp"),
                                ("EBITDA", "ebitda_margin_change_bp")]) if last else ""
    mar = _section("margins", 3, "Margins", f'<div class="grid"><div>{_table(M, MARGIN_ROWS, cols)}</div>'
                   f'<div>{bp}</div></div>')

    # 4 debt & leverage
    lev = S.get("leverage_by_year", [])
    lev_chart = _chart_or_note(lev, "gross_leverage", M.get("gross_leverage"), "Leverage",
                               bar_chart(lev, "gross_leverage", unit="x", marker_key="net_leverage"))
    mats = S.get("maturities", [])
    mat_chart = bar_chart(mats, "value", unit="usd", highlight_max=True)
    pk_k, pk = _first(M, "peak_2y_window_share")
    lm_k, lm = _first(M, "largest_maturity")
    lm_bucket = next(iter((lm or {}).get("inputs") or {}), lm_k or "")
    lm_label = "Largest maturity (" + lm_bucket + ")"
    lm_note = ("as of " + lm_k + " 10-K") if lm_k else ""
    fccr_rows = "".join(f"<tr><td>{escape(p)}</td><td>{_cell(M.get('fccr', {}).get(p))}</td></tr>" for p in cols)
    ref = _first(M, "fccr_reference")[1]
    ir_k, ir = _first(M, "implied_interest_rate")
    debt = _section("debt", 4, "Debt and leverage",
                    f'<div class="grid"><div>{lev_chart}<div class="note">Gross leverage (total funded debt ÷ EBITDA) '
                    f'by fiscal year, multiple under each bar; circle = net leverage.</div></div>'
                    f'<div><div class="tw"><table><thead><tr><th>FCCR</th><th>screening only</th></tr></thead><tbody>{fccr_rows}'
                    f'</tbody></table></div><div class="note">Reference line {_cell(ref)} — screening only, not a covenant '
                    f'test. Capex stands in for maintenance capex until confirmed.</div>'
                    f'{_stat("Implied interest rate (" + (ir_k or "") + ")", ir, "not a contractual coupon")}'
                    f'</div></div><div class="grid" style="margin-top:12px"><div>{mat_chart}<div class="note">'
                    f'Scheduled principal by fiscal year (latest 10-K); largest year labelled "largest".</div></div>'
                    f'<div>{_stat(lm_label, lm, lm_note)}'
                    f'{_stat("Busiest 2-year window, share of debt", pk)}</div></div>')

    dc = S.get("debt_composition", [])
    reasons = sorted({b["reason"] for b in dc if b.get("reason")})
    extra = ('<div style="margin-top:12px;max-width:620px"><div class="k" style="color:var(--muted);font-size:12px">Debt by type '
             '(10-K XBRL; blocks are the filing\'s own groups)</div>' + (stacked_bar_chart(dc) if dc else "") +
             '<div class="note">Seniority is shown only where the filing states it. Hover a block for its instruments.'
             + (" " + escape("; ".join(reasons)) + "." if reasons else "") + '</div></div>')
    debt = debt[:-len("</section>")] + extra + "</section>"

    # 5 liquidity & working capital
    liq = _section("liquidity", 5, "Liquidity and working capital",
                   _table(M, LIQ_ROWS, cols) + '<div style="margin-top:12px"></div>' + _table(M, WC_ROWS, cols))

    # 6 cash flow
    cf = _section("cashflow", 6, "Cash flow", _table(M, CF_ROWS, cols))

    # 7 data quality
    checks = "".join(f'<tr><td>{escape(ch["name"].replace("_", " "))}</td><td>{escape(ch["period"])}</td>'
                     f'<td class="{"pass" if ch["passed"] else "fail"}">{"pass" if ch["passed"] else "FAIL"}</td>'
                     f'<td style="text-align:left;white-space:normal">{escape(_money_text(ch.get("detail") or ""))}</td></tr>'
                     for ch in metrics.get("checks", []))
    groups: dict[tuple, dict] = {}
    for mname, recs in M.items():
        for p, rec in recs.items():
            st = rec.get("status")
            if st not in ("estimated", "unavailable", "not_meaningful"):
                continue
            for cause in _causes(rec):
                g = groups.setdefault((st, cause), {"periods": [], "metrics": [], "reasons": set()})
                if p not in g["periods"]:
                    g["periods"].append(p)
                if mname not in g["metrics"]:
                    g["metrics"].append(mname)
                g["reasons"].add(rec.get("reason") or ", ".join(rec.get("flags", [])) or st)
    word = {"unavailable": "not disclosed", "estimated": "estimated", "not_meaningful": "not meaningful"}
    issues = [f'<li title="{escape(" | ".join(sorted(g["reasons"])))}"><i>{word[st]}</i> — <b>{escape(cause)}</b> '
              f'({escape(", ".join(g["periods"]))}). Affects: {escape(", ".join(g["metrics"]))}.</li>'
              for (st, cause), g in sorted(groups.items(), key=lambda kv: ("unavailable", "estimated",
                                                                         "not_meaningful").index(kv[0][0]))]
    quality = _section("quality", 7, "Data quality",
                       f'<div class="tw"><table><thead><tr><th>Check</th><th>Period</th><th>Result</th><th style="text-align:left">'
                       f'Detail</th></tr></thead><tbody>{checks}</tbody></table></div>'
                       f'<div class="note">{len(metrics.get("restatements", []))} restated figures detected; the latest '
                       f'10-K figure is used (a 10-Q only where no 10-K reports the period). Root causes of figures that are not disclosed, estimated or not meaningful '
                       f'(hover a line for the full reasons):</div>'
                       f'<ul class="q">{"".join(issues) or "<li>none</li>"}</ul>')

    # 8 sources
    src = "".join(f'<li id="{escape(s["id"])}"><b>{escape(s["id"])}</b> {escape(s.get("form") or "")} · period '
                  f'{escape(str(s.get("period") or ""))} · filed {escape(str(s.get("filed") or ""))} · '
                  f'<a href="{escape(s.get("url") or "#")}">filing</a></li>' for s in metrics.get("sources", []))
    sources = _section("sources", 8, "Sources", f'<ol class="src" style="list-style:none;padding-left:0">{src}</ol>')

    legend = ('<div class="legend"><span><span class="v ok">1.0x</span> reported / calculated</span>'
              '<span><span class="v est">1.0x</span> estimated (stand-in input)</span>'
              '<span><span class="v na">not disclosed</span> missing input</span>'
              '<span><span class="v na">n.m.</span> not meaningful</span>'
              '<span><span class="v na">n/a</span> not applicable</span></div>')
    header = (f'<header><h1>{escape(name)} <span class="sub">({escape(c.get("ticker") or "")})</span></h1>'
              f'<div class="sub">{escape(c.get("sic_description") or "")} · SIC {escape(str(c.get("sic") or ""))} · '
              f'fiscal year ends {escape(fye_txt)} · columns {escape(" · ".join(labels.get(p, p) for p in cols))}</div>'
              f'<div class="sub">Source: SEC EDGAR · generated {date.today().isoformat()}</div>'
              f'<div class="banner">Metrics preview — not the client memo</div>{legend}</header>')
    failed = [ch for ch in metrics.get("checks", []) if not ch["passed"]]
    alert = ("" if not failed else
             '<div class="alert"><b>Check failed — review before using these figures.</b> ' +
             escape("; ".join(f'{ch["name"].replace("_", " ")} ({ch["period"]}): {_money_text(ch.get("detail") or "")}'
                              for ch in failed)) + ' <a href="#quality">Data quality</a></div>')
    header = header.replace("</header>", alert + "</header>")
    title = escape(f"{c.get('ticker') or name} Metrics Preview")
    return (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1"><title>{title}</title>'
            f'<style>{CSS}</style></head><body><main>{header}{key}{rev}{mar}{debt}{liq}{cf}{quality}{sources}'
            f'</main></body></html>')
