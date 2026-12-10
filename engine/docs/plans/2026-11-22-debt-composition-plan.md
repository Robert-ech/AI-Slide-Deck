# Debt Composition Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans. Steps use checkbox (`- [ ]`) syntax.

**Goal:** One stacked debt bar per fiscal-year column, split into the groups the 10-K's XBRL uses, plus dropping the payout ratio.

**Architecture:** The pull step saves raw per-instrument debt facts from the last two 10-K XBRL instance files (`debt_instruments`). A new engine module turns them into bars that reconcile to total funded debt. The report draws a stacked SVG bar.

**Tech Stack:** Python 3.11+ standard library (`xml.etree`), pytest.

**Spec:** `docs/specs/2026-11-22-debt-composition-design.md`

## Global Constraints
- Never label seniority the filing doesn't state: `senior` only from "Senior", `junior` only from "Subordinat"/"Junior"; otherwise `null`.
- Blocks must sum to total funded debt within `Config.debt_split_tolerance = 0.005`; a positive gap inside the tolerance → "Not classified" block; otherwise one "Not split" block, status `unavailable`, with a reason.
- An aggregate member (value = sum of the other members of its group, within $1m) is never a block.
- 10-K facts only; for a date reported by two 10-Ks, the later-filed one wins.
- Every block keeps `instruments` (name, value, rate, maturity, tag, member) and `accn`.

## Review Focus
1. Company with no `debt_instruments` key (all current fixtures, Saksham's files) → bars still render as one "Not split" block per year with a reason. Test in Task 2.
2. Zero-balance instrument (BBWI 9.375% 2025 notes at FY2024) → listed, no block. Test in Task 2.
3. Instruments that don't reconcile → no partial split shown. Test in Task 2.
4. A debt-free company (total 0) → bar with no segments, no crash. Test in Task 2.
5. Facts with extra dimensions (SubsequentEventTypeAxis, VariableRateAxis) → ignored. Test in Task 1.

---

### Task 1: XBRL debt extraction (pull side)
**Files:** Create `xbrl_debt.py`; modify `pull_sec_data.py`; test `tests/test_xbrl_debt.py`; fixtures `tests/fixtures/xbrl/BBWI_2025-02-01.xml`, `BBWI_2026-01-31.xml`.

**Interfaces — Produces:** `extract_debt_rows(xml: bytes, filing: dict) -> list[dict]`; row = `{concept, value, unit, instant, start, end, dims: {axis_local: member_local}, form, accn, filed, source_url}`. Keeps facts whose dims are all in `ALLOWED_AXES = {DebtInstrumentAxis, LongtermDebtTypeAxis, ShortTermDebtTypeAxis, CreditFacilityAxis, LineOfCreditFacilityAxis, FinancialInstrumentAxis}` and include at least one of the first four. `pull_debt_instruments(filings, n=2) -> (rows, errors)` in `pull_sec_data.py`, output keys `debt_instruments`, `debt_instruments_errors`.

- [ ] Test: BBWI 2026 file → a `LongTermDebt` row for `FixedRate6625NotesDueOctober2030Member` at `2026-01-31` = 839000000 with `dims["FinancialInstrumentAxis"] == "WithSubsidiaryGuaranteeMember"`; no row has `SubsequentEventTypeAxis` or `VariableRateAxis`; text blocks absent.
- [ ] Implement, run, commit `feat: extract per-instrument debt facts from 10-K XBRL`.

### Task 2: Engine bars
**Files:** Create `memo_metrics/metrics/debt_composition.py`; modify `facts.py` (store `debt_instruments`), `config.py`, `series.py`, `checks.py`, `engine.py`; test `tests/test_debt_composition.py`.

**Interfaces — Produces:** `bars(ctx) -> list[dict]`: per `ctx.columns` year `{label, period_end, total, status, reason, segments: [{name, seniority, secured, value, instruments, accn}]}`; engine maps `accn` → `source` S-id; `series["debt_composition"]`; check `debt_blocks_match_total`.

- [ ] Tests (raw = `load("BBWI")` + rows from both fixtures):
  - FY2025: 2 blocks, `seniority` `senior` = 3,408m and `None` = 484m, sum = total 3,892m; senior first.
  - FY2023: senior 3,896m + 492m = 4,388m (from the 2025 file).
  - FY2024: 9.375% notes listed at 0, not a block.
  - `SeniorDebtObligationsMember` never a block.
  - Without `debt_instruments`: each bar one "Not split" segment, status `unavailable`, reason contains "instrument".
  - Drop one instrument row → "Not split".
  - Total 0 → `segments == []`.
- [ ] Implement, run full suite, commit `feat: debt composition bars by filing group`.

### Task 3: Report, payout removal, docs
**Files:** `memo_metrics/report/charts.py` (`stacked_bar_chart(bars, *, unit="usd") -> str`), `render.py`, `metrics/cash_flow.py`, `tests/test_operating.py`, `tests/test_report.py`, `docs/INPUT_CONTRACT.md`.

- [ ] Tests: stacked chart has one `<rect class="seg …">` per segment, legend lists "Senior · With subsidiary guarantee"; hover title lists instrument names; render contains "Debt by type" for BBWI-with-XBRL; "Payout" not in page; `payout` not in metrics.
- [ ] Implement, run, regenerate BBWI page, commit `feat: stacked debt bar; drop payout`.
