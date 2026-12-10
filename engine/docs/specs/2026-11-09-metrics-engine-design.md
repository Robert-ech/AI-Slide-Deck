# Metrics Engine — Design Spec

JPM Credit Memo Generator · DS3 Consulting · Daksh Madhu · 9 Nov 2026

## 1. Purpose and scope

The metrics engine turns one company's raw SEC data into every number the two-page credit memo needs, with each number traceable to its filing. It answers Ashley's first requirement: metrics must be correct and consistent.

**In scope:** choosing one value per item and period, building annual / quarterly / LTM figures, calculating all memo metrics with guards, chart-ready series, self-checks, one JSON output.

**Out of scope:** fetching data (Saksham, Dom), drawing charts and tables (Vidit), writing commentary (AI writer), building the PDF and website.

**Rules:** all math is in Python; no language model calculates or estimates a number. No data is invented: a missing input yields `unavailable` with a reason, and a proxy yields `estimated` with the proxy named.

**Interface:**

```
compute_metrics(raw_json: dict, config: Config) -> dict   # the metrics JSON in section 6
```

**Language and tools:** Python 3.11+, standard library plus `pytest`. No pandas required. Developed in VS Code; lives in the team GitHub repo. Hosting is decided later: the same package runs inside a FastAPI backend (Render / Railway) or a Vercel Python function.

## 2. Input

The raw JSON produced by `pull_sec_data.py`, and later by Saksham's pipeline in the same shape:

- `company`: ticker, cik, name, sic, sic_description, fiscal_year_end (MMDD).
- `filings`: 10-K / 10-Q list with document links.
- `line_items`: one row per reported value. Fields: `item`, `tag`, `taxonomy`, `value`, `unit`, `period_start` (null for balance items), `period_end`, `form`, `filed`, `accn`, `filing_fy`, `filing_fp`, `frame`, `source_url`. Duplicates and restatements are included.
- Optional `market`: `price`, `as_of`, `source`. Comes from Saksham's FMP / yfinance data. If absent, market metrics are `unavailable`.

`filing_fy` and `filing_fp` describe the filing, not the figure. Periods are always read from `period_start` / `period_end`.

## 3. Structure

```
memo_metrics/
  config.py          definitions, thresholds, period choices, rounding (one place for Ashley's answers)
  result.py          Metric record + guard helpers (safe_div, require, status rules)
  facts.py           raw rows -> one value per (item, period); restatement log
  periods.py         annual, quarterly (Q4 and YTD derivation), LTM; fiscal labels
  inputs.py          EBITDA, total funded debt, net debt, FCF, distributions
  metrics/
    revenue.py  margins.py  leverage.py  fccr.py  debt.py
    liquidity.py  working_capital.py  cash_flow.py  market.py
  series.py          chart-ready lists
  checks.py          self-checks
  engine.py          compute_metrics()
tests/
  fixtures/          AAPL.json, BBWI.json, YETI.json (real SEC data, unmodified)
  answer_key.json    hand-verified figures per real company
  test_*.py          one file per module
```

Data flow: `raw JSON → facts → periods → inputs → metrics/* → series + checks → metrics JSON`.

## 4. Period handling

### 4.1 One value per item per period (`facts.py`)

- Each item has a ranked tag list (from `pull_sec_data.py`, matching Saksham's `FY_TAGS`). For each period, the highest-ranked tag with a value is used. Rows from different tags are never combined within one period.
- Same tag and period reported more than once: the most recently filed value wins. If its value differs from the earliest, a restatement is logged (item, period, original, restated, filed).
- Units: only `USD` for money, `shares` for share counts, `pure` for rates.
- Debt: use `LongTermDebt` if present for that date; otherwise `LongTermDebtNoncurrent` + (`LongTermDebtCurrent`, else `DebtCurrent`). Never `LongTermDebt` plus its own pieces.

### 4.2 Period types

From dates only:

| Type | Rule |
|---|---|
| Annual | 350–380 days (covers 53-week years) |
| Quarter | 80–100 days |
| Year-to-date | 170–200 days (6 months) or 260–290 days (9 months) |
| Balance | no `period_start` |

### 4.3 Fiscal labels

- Fiscal year label = `filing_fy` of the earliest 10-K whose own period ends on that date. Displayed as "FY2025 (ended 31 Jan 2026)".
- Quarter label = Q1–Q3 by position within the fiscal year; Q4 is the quarter ending on the fiscal year end. Displayed as "Q3 FY26".

### 4.4 Single quarters (`periods.py`)

| Item type | Q1 | Q2 | Q3 | Q4 |
|---|---|---|---|---|
| Income items | reported 3-month | reported | reported | annual − (Q1+Q2+Q3) |
| Cash flow items (YTD in 10-Qs) | 3-month YTD | 6m − 3m | 9m − 6m | annual − 9m |
| Balance items | value on the quarter-end date | | | |

A quarter missing any input is omitted, never estimated. If income items are reported only as YTD, the cash flow method is used.

### 4.5 YoY by quarter

Each quarter compares with the same fiscal quarter of the prior fiscal year (by label), not "365 days earlier".

### 4.6 LTM

- Flow items: sum of the last four single quarters. Cross-check: latest annual + current YTD − prior-year YTD. The two must agree within 0.5%; otherwise a check fails and the value is flagged.
- Balance items: latest quarter-end value.
- If the latest filing is a 10-K, LTM equals that fiscal year.

### 4.7 Periods shown (config defaults)

Updated after Ashley's feedback: memo metrics come from 10-Ks; 10-Qs are used only for the written context and a revenue box.

- Key table columns: the last 3 fiscal years, all from 10-Ks (`fy_columns = 3`, `show_ltm = False`).
- Leverage, FCCR, the implied rate and valuation headline on the latest fiscal year.
- Latest-quarter box: quarter revenue and year-to-date revenue from the latest 10-Q, with a link to it. Nothing else from 10-Qs.
- The output carries `latest_10q` (form, period, filed, link) for the commentary writer. It is `null` when the latest filing is a 10-K.
- Quarterly revenue chart: last 12 single quarters (revenue only).
- Working capital: fiscal years only (`quarterly_working_capital = False`).
- LTM is still computed internally (cross-check). `show_ltm = True` brings back an LTM column.

## 5. Metric definitions and guards

### 5.1 Statuses

| Status | When | Memo shows |
|---|---|---|
| `ok` | All inputs present | Value |
| `estimated` | A proxy or fallback input was used | Value + note; never a covenant "pass" |
| `not_meaningful` | Zero or negative denominator | "n.m." |
| `unavailable` | Required input missing | "Not disclosed"; `reason` names the item and period |
| `not_applicable` | Financial company (SIC 6000–6799) for leverage, FCCR, margins, working capital | "n/a" |

A metric's status is the worst of its inputs' statuses, ordered: `not_applicable` > `unavailable` > `not_meaningful` > `estimated` > `ok`.

### 5.2 Definitions

Config defaults. ⚠ = awaiting Ashley; the default applies until she answers.

| Metric | Formula | Guards / notes |
|---|---|---|
| Revenue YoY | revenue_t ÷ revenue_t−1 − 1 | Prior ≤ 0 → `not_meaningful` |
| 3-year revenue CAGR | (FY ÷ FY−3)^(1/3) − 1 | Needs FY−3; base ≤ 0 → `not_meaningful` |
| Peak-quarter share | Largest quarter ÷ fiscal-year revenue | Needs all four quarters of the last complete FY |
| Gross / operating / net margin | Line ÷ revenue | Gross profit untagged → revenue − COGS, flag `gross_profit_derived` (status stays `ok`) |
| Margin change | (margin_t − margin_t−1) × 10,000, in bp | |
| EBITDA, EBITDA margin | Operating income + D&A (face value, no adjustments); ÷ revenue | D&A missing → `unavailable` |
| Total funded debt | Long-term debt (rule 4.1) + `ShortTermBorrowings` / `CommercialPaper` | ⚠ Operating leases excluded (`config.leases_in_debt = False`) |
| Gross leverage | Total funded debt (period end) ÷ EBITDA (same period, LTM or FY) | EBITDA ≤ 0 → `not_meaningful` |
| Net leverage | (Total funded debt − cash) ÷ EBITDA | Cash and equivalents only (`config.net_debt_deducts_st_investments = False`) |
| Interest | Interest expense; else interest paid (flag `interest_paid_fallback`, status `estimated`) | Both missing → dependent metrics `unavailable` |
| Stand-in tags | `Depreciation` for D&A; net or capitalised-interest tags for interest | Status `estimated`, with a named flag |
| Optional debt pieces | Never reported → 0, flagged; last reported 0 → 0, `estimated`; otherwise → `unavailable`. `DebtCurrent` already includes short-term borrowings, so they are not added twice. A company with no debt tags in any filing → debt 0, flagged | |
| FCCR | (EBITDA − capex) ÷ (interest + next-12-month principal) | ⚠ Always `estimated` (flag `capex_as_maintenance_capex_proxy`). Principal = `maturity_y1` from the latest 10-K; at a quarter-end LTM, falls back to current debt (flag). Denominator 0 → `not_meaningful`. |
| FCCR reference | 1.20x line, labelled "screening only" | No pass/fail while `estimated` |
| Leverage ceiling | None | ⚠ `config.leverage_max = None`; no line drawn |
| Interest coverage | EBITDA ÷ interest | Output for the writer only; not in `series` |
| Implied interest rate | Interest ÷ average(opening, closing total funded debt) | Flag `not_contractual_coupon` |
| Maturities | Buckets year 1–5 and after 5, labelled by fiscal year; largest bucket; share of debt in the largest consecutive 2-year window | Sum vs total funded debt outside ±5% → check fails |
| Current ratio | CA ÷ CL | |
| Quick ratio | (CA − inventory) ÷ CL | |
| Cash ÷ debt | Cash ÷ total funded debt | Debt 0 → `not_meaningful` |
| Inventory / payable days | Balance ÷ COGS × days | Annual: 365 days, FY COGS. Quarterly: quarter COGS, actual days in quarter. Period-end balances (`config.balance_basis = "end"`). |
| Receivable days | Receivables ÷ revenue × days | As above |
| Cash conversion cycle | Inventory days + receivable days − payable days | Any component unavailable → unavailable |
| Free cash flow | CFO − capex | |
| Distributions | Dividends + buybacks | Tag never reported in any filing → 0, flag `not_reported_treated_as_zero`. Tag reported elsewhere but missing for this period → `unavailable`. |
| Payout | Distributions ÷ FCF | FCF ≤ 0 → `not_meaningful` |
| Market cap | Price × shares outstanding (latest `dei` value) | No price → `unavailable` |
| EV, EV/EBITDA | Market cap + total funded debt − cash; ÷ LTM EBITDA | EBITDA ≤ 0 → `not_meaningful` |

### 5.3 Review flags

The value still shows but carries `review` in `flags`:

- Margin outside −100% to 100%.
- Leverage above 20x.
- Working capital days above 1,000.
- Year-over-year change above 50% in revenue, EBITDA or debt.

### 5.4 Not produced by this engine

Senior/junior split, fixed/floating share, borrower and guarantors, and covenant thresholds come from a later debt-footnote extraction step. The engine will validate them (pieces sum to total funded debt within ±5%) when provided. Credit rating and NAICS come from other sources. Reputation and market stability belong to Dom's data.

## 6. Output

One JSON per company. All numbers raw:

| Kind | Stored as |
|---|---|
| Money | Dollars |
| Ratios | Plain number (3.0 = 3.0x) |
| Percentages | Fraction (0.156) |
| Margin change | Basis points |
| Days | Days |

Display formatting belongs to the consumer.

```
company        ticker, name, cik, sic, sic_description, fiscal_year_end, kind ("operating" | "financial")
periods        headline, columns, labels {period_key: display label}
metrics        {metric_name: {period_key: Metric}}
series         quarterly_revenue, margin_trend, leverage_by_year, maturities, working_capital_days
sources        [{id, form, period, filed, url}]  — ids S1, S2, ...
checks         [{name, period, passed, detail}]
restatements   [{item, period, original, restated, filed}]
config_used    the config values in effect
```

**Metric record:** `value`, `unit` (`usd` | `fraction` | `x` | `bp` | `days` | `shares`), `status`, `formula`, `inputs` {name: value}, `sources` [ids], `flags` [str], `reason` (str or null).

**Series:** each point has `label`, `period_end`, its values, and `status`. Missing points stay in the list with their status, so charts show a gap rather than a zero.

| Series | Point fields |
|---|---|
| `quarterly_revenue` | value, yoy, q4_derived |
| `margin_trend` | gross, operating, net, ebitda |
| `leverage_by_year` | gross_leverage, net_leverage, total_funded_debt, ebitda |
| `maturities` | value, labelled by fiscal year |
| `working_capital_days` | dio, dso, dpo, ccc |

## 7. Testing

All tests run offline with `pytest`.

1. **Unit tests** on small hand-made rows: tag preference, latest-filed wins, restatement logging, no debt double count, Q4 derivation, YTD-to-quarter conversion, 53-week year, LTM cross-check, fiscal labels (BBWI January year end gives FY2025), each status guard.
2. **No invented data.** Test fixtures are real, unmodified SEC pulls. The fictional Northstar mockup is not used as a fixture, because completing it would require inventing inputs. Unit tests use tiny arithmetic examples that never reach any output.
3. **Real-company answer key.** 5–6 figures each for BBWI, YETI and AAPL, verified by hand against the 10-K and stored in `answer_key.json`. Known behaviours tested:
   - AAPL FCCR `unavailable` after FY2023
   - YETI FCCR `estimated` via interest paid
   - YETI dividends `unavailable` (tagged once in FY2021, missing since; rule 5.2)
   - BBWI restatements logged
4. **Self-checks pass** on all three real companies: quarters sum to the year, assets = liabilities + equity (liabilities derived as total − equity when untagged), maturities within ±5% of debt.
5. **Later.** A comparison script against Saksham's `metrics` block lists differences above 5% for review. This is not a test.

## 8. Open questions for Ashley

Each maps to one config value:

| # | Question | Config value |
|---|---|---|
| 1 | Do operating leases count as debt in leverage, and as fixed charges in FCCR? | `leases_in_debt`, `leases_in_fixed_charges` |
| 2 | Is total capex acceptable for maintenance capex, or should depreciation be used? | `maintenance_capex_proxy` |
| 3 | Should FCCR deduct cash taxes and distributions? | `fccr_deduct_taxes`, `fccr_deduct_distributions` |
| 4 | What leverage maximum should the chart show? | `leverage_max` |
| 5 | Should net debt deduct short-term investments? | `net_debt_deducts_st_investments` |
| 6 | Headline period: LTM or latest fiscal year? | `headline_period` |
