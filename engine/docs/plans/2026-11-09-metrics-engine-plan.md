# Metrics Engine Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Python package, `memo_metrics`, that turns one company's raw SEC JSON into the memo's metrics JSON.

**Architecture:** The package is a chain of pure functions:

```
raw JSON → FactStore (one value per item and period) → Calendar (fiscal years, quarters, LTM)
         → inputs (EBITDA, debt…) → metric modules → series + checks → JSON
```

Every number is a `Metric` carrying its status, formula, inputs, sources and flags.

**Tech Stack:** Python 3.11+, standard library only, `pytest`.

**Spec:** `docs/specs/2026-11-09-metrics-engine-design.md`

## Global Constraints

- All math is in code. No invented data: a missing input gives `unavailable` with a reason; a proxy gives `estimated` with the proxy named in `flags`.
- Statuses, in order of severity: `ok` < `estimated` < `not_meaningful` < `unavailable` < `not_applicable`. A metric takes the worst status of its inputs.
- Periods are read from `period_start` / `period_end` only, never from `filing_fy` / `filing_fp`. The one exception is the fiscal-year label (spec 4.3).
- Period types:

  | Type | Rule |
  |---|---|
  | Annual | 350–380 days |
  | Quarter | 80–100 days |
  | YTD6 | 170–200 days |
  | YTD9 | 260–290 days |
  | Balance | no start date |

- Output numbers are raw:

  | Kind | Stored as |
  |---|---|
  | Money | USD |
  | Ratios | Plain number |
  | Percentages | Fraction |
  | Margin change | bp |
  | Days | Days |

- Defaults:
  - leases excluded from debt
  - net debt deducts cash only
  - FCCR always `estimated` (flag `capex_as_maintenance_capex_proxy`); reference line 1.20x; `leverage_max = None`
  - period-end balances; 365-day year
- Tolerances: maturities vs debt ±5%; LTM cross-check 0.5%.
- Review limits:
  - margin outside [−1, 1]
  - leverage > 20
  - days > 1000
  - YoY swing > 0.5 (revenue, EBITDA, debt)
- Financial companies (SIC 6000–6799) give `not_applicable` for leverage, FCCR, margins and working capital.
- Test fixtures are the real, unmodified SEC pulls only. Unit tests use tiny arithmetic rows.

## Review Focus

1. **Latest filing is a 10-K** (AAPL today): LTM must equal the last fiscal year with no YTD math. Test in Task 3.
2. **Company switched revenue tags mid-history:** the quarterly series stays continuous, with one tag per period. Test in Task 2.
3. **Short history or a missing 10-Q** (recent IPO): the missing quarter stays in the series with `unavailable`; CAGR is `unavailable` with fewer than 4 fiscal years. Test in Task 3.
4. **Zero-debt company:**
   - gross leverage = 0.0 with status `ok`
   - FCCR and cash ÷ debt give `not_meaningful`
   - implied rate gives `not_meaningful`

   Test in Task 6.
5. **Bank or insurer:** credit metrics are `not_applicable`; revenue still computes. Test in Task 8.

---

## File Structure

```
memo_metrics/__init__.py
memo_metrics/config.py          Config dataclass, TAGS, CASH_FLOW_ITEMS
memo_metrics/result.py          Status, Metric, worst(), ratio(), missing()
memo_metrics/facts.py           Fact, FactStore
memo_metrics/periods.py         Period, Calendar
memo_metrics/context.py         Context (store + calendar + config + columns + kind)
memo_metrics/inputs.py          ebitda, total_funded_debt, net_debt, interest, capex, fcf, distributions
memo_metrics/metrics/revenue.py, margins.py, leverage.py, fccr.py, debt.py,
                     liquidity.py, working_capital.py, cash_flow.py, market.py
memo_metrics/series.py
memo_metrics/checks.py
memo_metrics/engine.py          compute_metrics(), CLI
tests/helpers.py                make_raw(rows, sic="5990", fye="0131")
tests/fixtures/{AAPL,BBWI,YETI}.json
tests/answer_key.json
tests/test_<module>.py
```

`context.py` is a small addition to the spec's structure, so that metric modules share one argument.

---

### Task 1: Scaffold, config, result types

**Files:**
- Create: `pyproject.toml`, `memo_metrics/__init__.py`, `memo_metrics/config.py`, `memo_metrics/result.py`, `tests/helpers.py`
- Test: `tests/test_result.py`

**Interfaces:**
- Produces:
  - `Config` (frozen dataclass) with fields:

    | Field | Default |
    |---|---|
    | `headline_period` | `"LTM"` |
    | `fy_columns` | `2` |
    | `trend_years` | `4` |
    | `quarters_in_series` | `12` |
    | `leases_in_debt` | `False` |
    | `leases_in_fixed_charges` | `False` |
    | `net_debt_deducts_st_investments` | `False` |
    | `maintenance_capex_proxy` | `"capex"` |
    | `fccr_deduct_taxes` | `False` |
    | `fccr_deduct_distributions` | `False` |
    | `fccr_reference` | `1.20` |
    | `leverage_max` | `None` |
    | `balance_basis` | `"end"` |
    | `maturity_tolerance` | `0.05` |
    | `ltm_tolerance` | `0.005` |
    | `margin_limits` | `(-1.0, 1.0)` |
    | `leverage_review` | `20.0` |
    | `days_review` | `1000.0` |
    | `yoy_review` | `0.5` |

    It also has `to_dict()`.
  - `TAGS: dict[str, list[str]]`, copied verbatim from `ITEMS` and `DEI_ITEMS` in `pull_sec_data.py`.
  - `CASH_FLOW_ITEMS = {"cfo", "capex", "interest_paid", "taxes_paid", "dividends", "buybacks", "debt_repaid", "debt_issued"}`
  - `Status` (IntEnum): `OK=0, ESTIMATED=1, NOT_MEANINGFUL=2, UNAVAILABLE=3, NOT_APPLICABLE=4`. `str()` gives the lowercase name.
  - `Metric` dataclass with fields `value: float | None`, `unit: str`, `status: Status`, `formula: str`, `inputs: dict[str, float | None]`, `sources: list[str]` (accession numbers), `flags: list[str]`, and `reason: str | None`. It has `to_dict()`.
  - `worst(*ms: Metric) -> Status`
  - `missing(unit, formula, reason) -> Metric`, with status `UNAVAILABLE` and value `None`.
  - `ratio(num: Metric, den: Metric, *, unit, formula, num_name, den_name) -> Metric`:
    - Either input `UNAVAILABLE` or `NOT_APPLICABLE` → that status, with the input's reason.
    - `den.value <= 0` → `NOT_MEANINGFUL`, reason `"<den_name> <= 0"`.
    - Otherwise the value is num ÷ den, with status `worst(num, den)`.
    - Sources and flags are merged from both inputs; `inputs={num_name: num.value, den_name: den.value}`.

- [ ] **Step 1:** `git init`. Create `pyproject.toml` (package `memo_metrics`, `requires-python >= 3.11`, dev dependency `pytest`). Copy the three JSON pulls into `tests/fixtures/`.
- [ ] **Step 2: Write the failing tests** in `tests/test_result.py`:

```python
def test_worst_picks_most_severe():
    assert worst(m(1, Status.OK), m(2, Status.ESTIMATED)) == Status.ESTIMATED

def test_ratio_ok():
    r = ratio(m(300), m(100), unit="x", formula="a / b", num_name="a", den_name="b")
    assert r.value == 3.0 and r.status == Status.OK and r.inputs == {"a": 300, "b": 100}

def test_ratio_negative_denominator_not_meaningful():
    assert ratio(m(300), m(-5), unit="x", formula="", num_name="a", den_name="b").status == Status.NOT_MEANINGFUL

def test_ratio_missing_input_unavailable_keeps_reason():
    r = ratio(m(300), missing("usd", "", "ebitda: D&A not reported FY2025"), unit="x", formula="", num_name="a", den_name="b")
    assert r.status == Status.UNAVAILABLE and r.value is None and "D&A" in r.reason

def test_ratio_propagates_estimated_and_flags():
    r = ratio(m(10, Status.ESTIMATED, flags=["interest_paid_fallback"]), m(5), unit="x", formula="", num_name="a", den_name="b")
    assert r.status == Status.ESTIMATED and "interest_paid_fallback" in r.flags
```

`m(value, status=Status.OK, flags=None)` is a test helper that builds a `Metric` with unit `"usd"`.

- [ ] **Step 3:** Run `pytest tests/test_result.py -v`. Expected: FAIL (import error).
- [ ] **Step 4:** Implement `config.py` and `result.py` per the Interfaces block. `tests/helpers.py`: `make_raw(rows: list[dict], sic="5990", fye="0131") -> dict`, which fills missing row fields with defaults (`unit="USD"`, `form="10-K"`, `filed="2026-03-01"`, `accn="A1"`, `taxonomy="us-gaap"`, `filing_fy=None`, `filing_fp=None`, `source_url="u"`, `tag=TAGS[item][0]`).
- [ ] **Step 5:** Run `pytest -v`. Expected: PASS.
- [ ] **Step 6:** Commit: `git commit -am "feat: config and result types"`

---

### Task 2: FactStore — one value per item and period

**Files:**
- Create: `memo_metrics/facts.py`
- Test: `tests/test_facts.py`

**Interfaces:**
- Consumes: `TAGS`, `make_raw`
- Produces:
  - `Fact` dataclass with fields `item`, `tag`, `value: float`, `unit`, `start: str | None`, `end: str`, `form`, `filed`, `accn`, `url`, `filing_fy: int | None`, `filing_fp: str | None`
  - `FactStore(raw: dict, tags: dict[str, list[str]] = TAGS)`, with:
    - `.get(item, start: str | None, end: str) -> Fact | None`. Exact date match. Takes the best-ranked tag that has a row for that exact period, then the latest `filed` within that tag. Units: `"USD"` for money, `"shares"`, `"pure"`.
    - `.periods(item) -> list[tuple[str | None, str]]`: distinct (start, end) pairs that have a value.
    - `.ever_reported(item) -> bool`
    - `.restatements -> list[dict]`, each `{item, tag, period_start, period_end, original, restated, filed}`, built once at init where the same tag and period has different values. Original = earliest filed, restated = latest filed.
    - `.company -> dict` (`raw["company"]`) and `.market -> dict | None`

- [ ] **Step 1: Write the failing tests:**

```python
def test_latest_filed_wins_and_restatement_logged():
    s = FactStore(make_raw([
        {"item": "revenue", "value": 100, "period_start": "2024-02-04", "period_end": "2025-02-01", "filed": "2025-03-14"},
        {"item": "revenue", "value": 105, "period_start": "2024-02-04", "period_end": "2025-02-01", "filed": "2026-03-12"}]))
    assert s.get("revenue", "2024-02-04", "2025-02-01").value == 105
    assert s.restatements[0]["original"] == 100 and s.restatements[0]["restated"] == 105

def test_tag_preference_net_income_over_profit_loss():
    rows = [{"item": "net_income", "tag": "ProfitLoss", "value": 9, "period_start": "a", "period_end": "b"},
            {"item": "net_income", "tag": "NetIncomeLoss", "value": 8, "period_start": "a", "period_end": "b"}]
    assert FactStore(make_raw(rows)).get("net_income", "a", "b").value == 8

def test_tag_switch_keeps_both_periods():   # Review Focus 2
    rows = [{"item": "revenue", "tag": "SalesRevenueNet", "value": 1, "period_start": "2018-01-01", "period_end": "2018-12-31"},
            {"item": "revenue", "tag": "Revenues", "value": 2, "period_start": "2019-01-01", "period_end": "2019-12-31"}]
    s = FactStore(make_raw(rows))
    assert s.get("revenue", "2018-01-01", "2018-12-31").value == 1 and s.get("revenue", "2019-01-01", "2019-12-31").value == 2

def test_ever_reported():
    assert FactStore(make_raw([])).ever_reported("dividends") is False

def test_real_bbwi_restatements_logged():
    s = FactStore(json.load(open("tests/fixtures/BBWI.json")))
    assert len(s.restatements) > 0
```

- [ ] **Step 2:** Run `pytest tests/test_facts.py -v`. Expected: FAIL.
- [ ] **Step 3:** Implement `FactStore` per the Interfaces block. Index rows by `(item, start, end)`; rank by `(tag_rank, -filed)`.
- [ ] **Step 4:** Run `pytest -v`. Expected: PASS.
- [ ] **Step 5:** Commit: `feat: fact store with restatement log`

---

### Task 3: Calendar — fiscal years, quarters, LTM, flows and balances

**Files:**
- Create: `memo_metrics/periods.py`
- Test: `tests/test_periods.py`

**Interfaces:**
- Consumes: `FactStore`, `Metric`, `Status`, `missing`, `CASH_FLOW_ITEMS`
- Produces:
  - `days(start, end) -> int` and `kind(start, end) -> "annual" | "quarter" | "ytd6" | "ytd9" | None`
  - `Period` dataclass:
    - `key`: `"FY2025"`, `"Q3 FY26"` or `"LTM"`
    - `label`: `"FY2025 (ended 31 Jan 2026)"`, `"Q3 FY26"` or `"LTM to 1 Aug 2026"`
    - `start`, `end`, `kind` (`"fy" | "q" | "ltm"`), `fy_key`
  - `Calendar(store)`, with:
    - `.fiscal_years -> list[Period]`, oldest first.
      - Fiscal-year ends are the period ends of annual revenue rows.
      - The label number is the `filing_fy` of the earliest-filed 10-K row whose period ends on that date.
      - FY start = the annual row's `period_start`.
    - `.quarters -> list[Period]`, oldest first.
      - For each fiscal year, the quarter ends are the ends of quarter-length revenue rows starting inside it, plus the FY end.
      - Keys are `Q1..Q4 FY<yy>`, by order.
      - A fiscal year with fewer than 3 known interim ends still lists its known quarters.
    - `.ltm -> Period`
      - Ends at the latest balance date with a `current_assets` value.
      - If that date is a FY end, `kind="ltm"` and it mirrors the FY.
    - `.flow(item, period) -> Metric`
      - `fy`: the annual fact.
      - `q`, income items: the direct 3-month fact. If there is none, use the YTD difference.
      - `q`, Q4: annual − (Q1+Q2+Q3) for income items; annual − YTD9 for `CASH_FLOW_ITEMS`. Flag `q4_derived`.
      - `q`, cash-flow Q2/Q3: YTD_n − YTD_(n−1). Flag `from_ytd`.
      - `ltm`: the sum of the last 4 quarters. Cross-check against annual + YTD − prior YTD; a gap above `ltm_tolerance` adds flag `review`.
      - Any missing input → `missing(...)`, with a reason naming the item and period.
    - `.balance(item, date) -> Metric`: the instant value, or `missing`.
    - `.prior_year(period) -> Period | None`: the same quarter key in the prior FY, or the prior FY.

- [ ] **Step 1: Write the failing tests** (tiny rows via `make_raw`, plus real fixtures):

```python
def test_q4_derived_income(): # annual 1000, Q1-Q3 200/250/250 -> Q4 300, flag q4_derived
def test_cash_flow_quarters_from_ytd(): # cfo YTD 3m=50, 6m=120, 9m=200, FY=300 -> Q1..Q4 = 50,70,80,100
def test_ltm_sum_matches_cross_check(): # 4 quarters sum == FY+YTD-PYTD, no 'review' flag
def test_missing_q2_is_unavailable_not_estimated(): # Review Focus 3 -> status UNAVAILABLE, reason mentions 'Q2'
def test_ltm_equals_fy_when_latest_filing_is_10k():   # Review Focus 1, AAPL fixture
    cal = Calendar(FactStore(load("AAPL")))
    assert cal.ltm.end == cal.fiscal_years[-1].end == "2026-09-26"
def test_fiscal_labels_real():
    assert Calendar(FactStore(load("BBWI"))).fiscal_years[-1].key == "FY2025"   # ended 2026-01-31
    assert Calendar(FactStore(load("YETI"))).fiscal_years[-1].key == "FY2025"   # 53-week year ended 2026-01-03
    assert Calendar(FactStore(load("AAPL"))).fiscal_years[-1].key == "FY2026"
def test_real_quarters_sum_to_year():  # BBWI FY2024 revenue: Q1..Q4 sum == annual exactly
```

- [ ] **Step 2:** Run `pytest tests/test_periods.py -v`. Expected: FAIL.
- [ ] **Step 3:** Implement per the Interfaces block. Q4 days for quarterly working capital = `days(prev_q_end, fy_end)`.
- [ ] **Step 4:** Run `pytest -v`. Expected: PASS.
- [ ] **Step 5:** Commit: `feat: calendar with Q4, YTD and LTM derivation`

---

### Task 4: Context and shared inputs

**Files:**
- Create: `memo_metrics/context.py`, `memo_metrics/inputs.py`
- Test: `tests/test_inputs.py`

**Interfaces:**
- Produces:
  - `Context` dataclass with fields `store`, `cal`, `cfg: Config`, `columns: list[Period]` (last `fy_columns` fiscal years + LTM), `trend: list[Period]` (last `trend_years` fiscal years), and `kind: "operating" | "financial"` (from SIC 6000–6799).
  - `Context.build(raw, cfg) -> Context`
  - In `inputs.py`, each function takes `(ctx, period) -> Metric`:
    - `ebitda`: `operating_income + da`, unit usd. D&A missing → `unavailable`.
    - `total_funded_debt`: `balance(...)` at `period.end`. Uses `ltd_total`, else `ltd_noncurrent` + (`ltd_current` or `debt_current`), plus `short_term_borrowings` if present. Adds `op_lease_liability` only when `cfg.leases_in_debt`. Long-term debt missing entirely → `unavailable`.
    - `net_debt`: debt − cash, minus `st_investments` when the config says so.
    - `interest`: the `interest_expense` flow; else `interest_paid` with flag `interest_paid_fallback` and status `ESTIMATED`; else `unavailable`.
    - `capex`: the `capex` flow.
    - `fcf`: `cfo − capex`.
    - `distributions`: `dividends + buybacks`. A component never reported (`not store.ever_reported`) → 0 with flag `not_reported_treated_as_zero`. Missing for this period only → `unavailable`.

- [ ] **Step 1: Write the failing tests:**

```python
def test_debt_no_double_count_bbwi(): # BBWI FY2025: ltd_total 3_892_000_000 used, not 3_612+280+3_892
    assert inputs.total_funded_debt(ctx("BBWI"), fy("BBWI","FY2025")).value == 3_892_000_000
def test_ebitda_bbwi_fy2025(): assert inputs.ebitda(ctx("BBWI"), fy("BBWI","FY2025")).value == 1_126_000_000 + 254_000_000
def test_interest_fallback_yeti(): # FY2025 -> 4_748_000, ESTIMATED, flag interest_paid_fallback
def test_interest_unavailable_aapl_fy2026(): # status UNAVAILABLE, reason mentions 'interest'
def test_yeti_dividends_zero_flagged(): # distributions FY2025 flags contain not_reported_treated_as_zero
def test_ebitda_missing_da_unavailable(): # tiny rows: op income only -> UNAVAILABLE
```

`ctx(t)` and `fy(t, key)` are test helpers built on `Context.build(load(t), Config())`.

- [ ] **Step 2:** Run `pytest tests/test_inputs.py -v`. Expected: FAIL.
- [ ] **Step 3:** Implement per the Interfaces block.
- [ ] **Step 4:** Run `pytest -v`. Expected: PASS.
- [ ] **Step 5:** Commit: `feat: context and shared inputs`

---

### Task 5: Revenue and margins

**Files:**
- Create: `memo_metrics/metrics/__init__.py`, `revenue.py`, `margins.py`
- Test: `tests/test_revenue_margins.py`

**Interfaces:**
- Every metric module exposes `compute(ctx) -> dict[str, dict[str, Metric]]`, keyed by metric name, then `period.key`.
- `revenue.compute`:
  - `revenue` and `revenue_yoy` for `ctx.columns` + `ctx.trend` + the last `quarters_in_series` quarters.
  - `revenue_cagr_3y` for the latest FY: needs FY−3, otherwise `unavailable`.
  - `peak_quarter_share` for the latest complete FY.
  - Annual revenue YoY with an absolute value above `yoy_review` → flag `review`.
- `margins.compute`:
  - `gross_margin`, `operating_margin`, `net_margin`, `ebitda`, `ebitda_margin` for columns + trend.
  - `gross_margin_change_bp`, `operating_margin_change_bp`, `ebitda_margin_change_bp` against the prior FY.
  - Gross profit missing → revenue − cogs, flag `gross_profit_derived`.
  - `kind == "financial"` → `NOT_APPLICABLE` for all margins.
  - Margin outside `margin_limits` → flag `review`.

- [ ] **Step 1: Write the failing tests:**

```python
def test_bbwi_fy2025_revenue_and_yoy(): # value == 7_291_000_000; yoy == 7_291/FY2024 revenue - 1 (computed from fixture rows)
def test_cagr_unavailable_with_three_years(): # tiny rows, 3 FYs -> UNAVAILABLE
def test_margin_change_in_bp(): # gross 0.452 -> 0.441 => -110.0
def test_yoy_matches_same_fiscal_quarter(): # BBWI Q2 FY26 compared to Q2 FY25, not by 365 days
```

- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run `pytest -v`. Expected: PASS.
- [ ] **Step 5:** Commit: `feat: revenue and margin metrics`

---

### Task 6: Leverage, FCCR, debt

**Files:**
- Create: `memo_metrics/metrics/leverage.py`, `fccr.py`, `debt.py`
- Test: `tests/test_credit.py`

**Interfaces:**
- `leverage.compute`:
  - `total_funded_debt`, `net_debt`, `gross_leverage`, `net_leverage` for columns + trend. Uses EBITDA for the same period (LTM or FY).
  - `interest_coverage` for columns, for the writer only.
  - Leverage above `leverage_review` → flag `review`.
  - EBITDA or total funded debt changing more than `yoy_review` vs the prior FY → flag `review` on that period's leverage.
- `fccr.compute`:
  - `fccr` for columns: `(ebitda − capex) / (interest + principal)`.
  - Principal:
    - FY period: `maturity_y1` at the FY end.
    - LTM at a quarter end: `ltd_current` or `debt_current` at that date, flag `principal_from_current_debt`.
  - Always `ESTIMATED` + flag `capex_as_maintenance_capex_proxy` (when the inputs are not otherwise worse).
  - Denominator 0 → `NOT_MEANINGFUL`.
  - Also `fccr_reference = Metric(value=cfg.fccr_reference, unit="x", status=OK, formula="config", flags=["screening_only"])`.
- `debt.compute` (latest FY end):
  - `maturities`: a dict bucket → Metric, buckets labelled by fiscal year (`maturity_y1` → FY(latest+1) … `maturity_after_y5` → `"After FY<latest+5>"`).
  - `largest_maturity`; `peak_2y_window_share` (value = share; inputs name the two FYs).
  - `implied_interest_rate` = LTM interest ÷ average(opening FY debt, closing debt), flag `not_contractual_coupon`.
  - `cash_to_debt`.
  - Zero debt → rate and cash ÷ debt `NOT_MEANINGFUL`.
- `kind == "financial"` → `NOT_APPLICABLE` for leverage and FCCR.

- [ ] **Step 1: Write the failing tests:**

```python
def test_bbwi_gross_leverage_fy2025(): # == 3_892 / (1_126 + 254)
def test_fccr_always_estimated_bbwi(): # status ESTIMATED, flag capex_as_maintenance_capex_proxy, value == (1380-237)/(276+284) using FY2025 fixture values
def test_fccr_unavailable_aapl_ltm(): # no interest -> UNAVAILABLE
def test_maturity_buckets_labelled_by_fy_bbwi(): # first bucket key "FY2026", value 284_000_000
def test_zero_debt_company(): # Review Focus 4 (tiny rows): gross_leverage 0.0 OK; fccr, cash_to_debt, implied rate NOT_MEANINGFUL
```

- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run `pytest -v`. Expected: PASS.
- [ ] **Step 5:** Commit: `feat: leverage, FCCR and debt metrics`

---

### Task 7: Liquidity, working capital, cash flow, market

**Files:**
- Create: `memo_metrics/metrics/liquidity.py`, `working_capital.py`, `cash_flow.py`, `market.py`
- Test: `tests/test_operating.py`

**Interfaces:**
- `liquidity.compute`:
  - `cash`, `current_ratio`, `quick_ratio` = `(current_assets − inventory) / current_liabilities`, for columns (balance at `period.end`).
- `working_capital.compute`:
  - `dio = inventory / cogs × d`, `dso = receivables / revenue × d`, `dpo = payables / cogs × d`, `ccc = dio + dso − dpo`.
  - Computed for trend FYs (d = 365) and the last 8 quarters (d = actual days).
  - Above `days_review` → flag `review`.
  - `financial` → `NOT_APPLICABLE`.
- `cash_flow.compute`:
  - `cfo`, `capex`, `fcf`, `distributions`, and `payout = distributions / fcf`, for columns. FCF ≤ 0 → `NOT_MEANINGFUL`.
- `market.compute`:
  - `market_cap = market.price × latest shares_outstanding`
  - `enterprise_value = market_cap + total_funded_debt − cash` at LTM
  - `ev_to_ebitda` (LTM)
  - No `store.market` or no price → all `UNAVAILABLE`, reason `"no share price in input"`.

- [ ] **Step 1: Write the failing tests:**

```python
def test_bbwi_current_ratio_fy2025(): # == current_assets / current_liabilities from fixture rows at 2026-01-31
def test_quarterly_dio_uses_actual_days(): # tiny rows, 91-day quarter
def test_payout_not_meaningful_when_fcf_negative():
def test_market_unavailable_without_price(): # all three fixtures have no market block -> UNAVAILABLE
```

- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run `pytest -v`. Expected: PASS.
- [ ] **Step 5:** Commit: `feat: liquidity, working capital, cash flow, market`

---

### Task 8: Series, checks, engine, CLI

**Files:**
- Create: `memo_metrics/series.py`, `memo_metrics/checks.py`, `memo_metrics/engine.py`
- Test: `tests/test_engine.py`

**Interfaces:**
- `series.build(ctx, metrics) -> dict`. Keys and point fields per spec section 6:
  - `quarterly_revenue`
  - `margin_trend`
  - `leverage_by_year`
  - `maturities`
  - `working_capital_days`

  Missing points keep `status`.
- `checks.run(ctx, metrics) -> list[dict]`, each `{name, period, passed, detail}`:
  - `quarters_sum_to_year` (revenue, each FY with 4 quarters)
  - `balance_sheet_balances` (`total_assets == liabilities_and_equity`)
  - `maturities_match_debt` (±`maturity_tolerance`)
  - `ltm_cross_check`
- `compute_metrics(raw: dict, config: Config = Config()) -> dict` returns the spec section 6 shape:
  - Accession numbers are mapped to `S1, S2…` in order of first use.
  - `sources` entries take their `form`, `filed` and `url` from `raw["filings"]`.
  - `restatements` comes from the store.
  - `config_used = cfg.to_dict()`.
- CLI: `python -m memo_metrics.engine <raw.json> <out.json>`

- [ ] **Step 1: Write the failing tests:**

```python
@pytest.mark.parametrize("t", ["AAPL", "BBWI", "YETI"])
def test_real_company_runs_and_checks_pass(t):
    out = compute_metrics(load(t))
    assert out["company"]["ticker"] == t and json.dumps(out)       # serialisable
    assert all(c["passed"] for c in out["checks"]), [c for c in out["checks"] if not c["passed"]]
    assert len(out["series"]["quarterly_revenue"]) >= 8
    assert all(s.startswith("S") for m in out["metrics"].values() for p in m.values() for s in p["sources"])

def test_financial_company_not_applicable(): # Review Focus 5: make_raw(..., sic="6021") -> gross_leverage status 'not_applicable', revenue 'ok'
```

- [ ] **Step 2:** Run `pytest tests/test_engine.py -v`. Expected: FAIL.
- [ ] **Step 3:** Implement. If a real-company check fails, inspect the data before loosening any tolerance, and report it to Daksh.
- [ ] **Step 4:** Run `pytest -v`, then `python -m memo_metrics.engine tests/fixtures/BBWI.json out/BBWI.metrics.json`. Expected: all PASS; the file is written.
- [ ] **Step 5:** Commit: `feat: series, checks, engine and CLI`

---

### Task 9: Real-company answer key (accuracy evidence)

**Files:**
- Create: `tests/answer_key.json`, `tests/test_answer_key.py`, `docs/ANSWER_KEY_CHECKLIST.md`

**Interfaces:**
- `answer_key.json`: `{ticker: {"verified_by": null, "items": [{"metric", "period", "expected", "filing", "where_in_filing"}]}}`
- Six items per company, values taken from the fixtures' filed figures:
  - revenue (latest FY)
  - operating income
  - D&A
  - total funded debt
  - cash
  - first maturity bucket

  Daksh checks each against the 10-K PDF and fills in `verified_by`.

- [ ] **Step 1: Write the test.** It asserts that `compute_metrics` reproduces each `expected` value (`abs(diff) < 0.5` for USD), and skips companies where `verified_by` is null, with the message "not yet hand-verified".
- [ ] **Step 2:** Write `ANSWER_KEY_CHECKLIST.md`: for each item, the filing link and the statement/note to open.
- [ ] **Step 3:** Run `pytest -v`. Expected: PASS, with 3 skipped until Daksh verifies.
- [ ] **Step 4:** Commit: `test: real-company answer key`
