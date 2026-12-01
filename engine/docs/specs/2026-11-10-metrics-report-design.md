# Metrics Report — Design Spec

JPM Credit Memo Generator · DS3 Consulting · Daksh Madhu · 10 Nov 2026

## 1. Purpose and scope

A readable, one-page HTML **metrics preview** for each company, generated from the metrics engine's JSON. It is used for two things:

- to show the team (Vidit, Saksham) and later Ashley that the engine works end to end on real companies;
- to show Vidit exactly what data his charts and tables will receive.

It is not the client memo. The memo's layout, PDF and LaTeX belong to Vidit's workstream, and its commentary belongs to the AI writer. A memo-style version for Ashley (option A) comes after Vidit settles his layout.

**Rules:**

- The page only reads the metrics JSON. No calculation beyond display formatting, so the page can never disagree with the engine.
- No invented data. An `unavailable` metric shows "not disclosed" with its reason. `n.m.` and `n/a` are shown as such.
- One self-contained HTML file per company: CSS and SVG are inline, there are no external requests, and it opens offline.
- Python standard library only.

**Interface:**

```
render_report(metrics: dict) -> str                       # complete HTML document
python -m memo_metrics.report <metrics.json> [-o <out.html>]   # default out: reports/<TICKER>.report.html
```

## 2. Page content (in order)

**Header**

- Company name, ticker, SIC description, fiscal year end.
- Period columns, date generated, "Source: SEC EDGAR".
- Banner: "Metrics preview — not the client memo".

**Status legend**

| Status | Shown as |
|---|---|
| ok | Normal |
| estimated | Amber |
| unavailable | Grey "not disclosed" |
| not_meaningful | "n.m." |
| not_applicable | "n/a" |

**Every displayed number:**

- has a hover title giving its formula, inputs, flags and reason;
- carries a superscript source id (S3) that links to that entry in the Sources list.

**Sections**

| # | Section | Contents |
|---|---|---|
| 1 | Key metrics table | Columns = `periods.columns`. Rows: revenue, revenue YoY, gross margin, EBITDA, EBITDA margin, total funded debt, gross leverage, net leverage, FCCR, current ratio, quick ratio, FCF, payout. |
| 2 | Revenue | Bar chart of `series.quarterly_revenue` (last 12 quarters), YoY % above each bar, derived Q4 marked. 3-year CAGR and peak-quarter share beside it. |
| 3 | Margins | Fiscal-year table of gross / operating / net / EBITDA margin (`series.margin_trend`). Change in bp for the latest year. |
| 4 | Debt and leverage | See below. |
| 5 | Liquidity and working capital | Cash, current and quick ratio (columns). DIO / DSO / DPO / CCC table (`series.working_capital_days`). |
| 6 | Cash flow | CFO, capex, FCF, distributions, payout (columns). |
| 7 | Data quality | Each check with pass/fail and detail. Every `estimated`, `unavailable` or `not_meaningful` metric/period with its flags or reason. Number of restatements. |
| 8 | Sources | S-id, form, period, filed date, link. |

**Section 4, debt and leverage:**

- Leverage chart per fiscal year (`series.leverage_by_year`): gross leverage as bars with the multiple written under each bar, net leverage as a marker. There is no interest-coverage line, per Ashley's feedback.
- Maturity bar chart by fiscal-year label (`series.maturities`), with the largest bucket highlighted. The peak 2-year share sits beside it.
- FCCR per column against the 1.20x reference, labelled "screening only".
- Implied interest rate, labelled "not a contractual coupon".

## 3. Formatting

| Unit | Rule | Example |
|---|---|---|
| `usd` | ≥ $1bn: 2 decimals + "bn"; ≥ $1m: 0 decimals + "m"; otherwise whole dollars | $7.29bn, $284m |
| `x` | 1 decimal + "x" | 2.8x |
| `fraction` | ×100, 1 decimal + "%" | 12.8% |
| `bp` | Signed, 0 decimals + "bp" | +35bp |
| `days` | 0 decimals + " days" | 78 days |
| `shares` | Same scaling as USD, without the "$" | |

- Negative money and ratios keep their minus sign.
- **Display by status:**

  | Status | Display text |
  |---|---|
  | `unavailable` | "not disclosed" |
  | `not_meaningful` | "n.m." |
  | `not_applicable` | "n/a" |
  | `estimated` | The value, styled amber |

- Rounding is display-only and follows `config_used` (ratios and margins 1 decimal).

## 4. Charts

- Inline SVG, drawn by pure functions that return strings.
- A point with value `null` is drawn as a gap with a "n/a" label, never as zero.
- Bars and labels follow series order (oldest → newest).
- Colours come from CSS variables, with light and dark themes (`prefers-color-scheme`).
- A print stylesheet produces a clean PDF via the browser's print dialog, about 2 pages.

## 5. Structure

```
memo_metrics/report/
  __init__.py     render_report
  format.py       fmt(metric_dict) -> str; status_class(status) -> str
  charts.py       bar_chart(...), leverage_chart(...), maturity_chart(...) -> SVG str
  render.py       render_report(metrics) -> HTML str
  __main__.py     CLI
tests/test_report.py
```

## 6. Testing

- **Formatting:** each unit; negative values; each status, including that unavailable shows "not disclosed" and never "None".
- **Charts:** bar count equals point count; labels in order; a null point is a gap, not a zero-height bar.
- **Full page for AAPL, BBWI and YETI** (and COST once its fixture is added):
  - every key-table value in the JSON appears formatted on the page;
  - the banner is present;
  - every S-id in the page has a Sources entry;
  - the text "None" and "nan" never appear;
  - every unavailable metric's reason appears in Data quality.
- **CLI:** writes the file.
