# Debt composition (stacked debt bar) — design

**Date:** 22 Nov 2026 · **Owner:** Daksh · **Status:** draft for approval

## Why
Ashley asked for a debt chart "divided into senior or not" (Meeting Notes, 11 Nov; Meeting 1 sketch of one bar split senior / junior, "type of debt"). She describes debt by instrument type in her own writing ("$X RC and $X TL"). The current engine only knows total debt.

## Goals
- One bar per fiscal year in the memo table (FY2023–FY2025 for BBWI), each split into blocks whose values add up to that year's total funded debt.
- Blocks = the groups the filing itself uses (e.g. "Senior debt with subsidiary guarantee", "Without subsidiary guarantee", "Revolver", "Term loan").
- Each block carries its instruments (name, balance, rate, maturity) so a per-instrument view later is a display change only.
- Seniority shown only as the filing states it.

## Non-goals
- No reading of footnote text (option 2) in this build.
- No maturity-by-seniority split (the maturity chart stays as is).
- No credit judgement (no "structurally subordinated" labels the filing doesn't use).

## Anti-goals (failure even if it "works")
- Calling something senior or junior that the filing doesn't call that.
- Blocks that don't add up to total debt, or that double count an aggregate (e.g. BBWI's `SeniorDebtObligationsMember` is the total of six notes, not a seventh).
- Any 10-Q figure in the bars.

## Approaches considered
1. **Read the 10-K's full XBRL file (chosen).** Every value is a tagged fact with an accession number. Tag and member names vary by company and by year.
2. **AI reads the debt footnote text.** Covers any company, but values come from text, not tags. Kept as a possible fallback later.
3. **Block per instrument instead of per group.** Accurate but 8+ thin slices for BBWI. The data keeps instruments inside each block, so this stays a display option.

## Design

**Data (pull step).** `pull_sec_data.py` downloads the XBRL instance file of the last two 10-Ks (each tags the current and prior year end, so two cover three bars). It extracts every numeric fact whose context has `DebtInstrumentAxis`, `LongtermDebtTypeAxis`, `CreditFacilityAxis` or `ShortTermDebtTypeAxis`, and writes them as raw rows under a new top-level key `debt_instruments` (concept, value, unit, instant or period, all dimension=member pairs, form, accn, filed, source_url). No interpretation at this step, the same as `line_items`.

**Engine (`memo_metrics/metrics/debt_composition.py`).** For each fiscal-year column:
1. Balance facts at the year-end date, from the latest 10-K that reports that date. Balance concepts, in order: `LongTermDebt`, `DebtLongtermAndShorttermCombinedAmount`, `DebtInstrumentCarryingAmount`, `LongTermDebtNoncurrent`+`LongTermDebtCurrent`, `LineOfCredit`, `LongTermLineOfCredit`, `ShortTermBorrowings`, `SeniorNotes`. Notional amounts (`DebtInstrumentNotionalAmountOutstanding`) are not used for the bar; carrying amounts are, because total funded debt is carried.
2. **Instruments** = facts keyed by their `DebtInstrumentAxis` member. **Aggregates** = a member whose value equals the sum of other instruments in the same group (within $1m); these become the group's label, never a block of their own.
3. **Group** = the other dimension on the fact (e.g. `FinancialInstrumentAxis=WithSubsidiaryGuaranteeMember`) or the `LongtermDebtTypeAxis` member; otherwise the instrument type read from the member name (Notes / Debentures / Term loan / Revolving credit / Convertible).
4. **Seniority** from explicit words only: a group or its aggregate named Senior → `senior`; Subordinated or Junior → `junior`; Secured / Unsecured recorded as a separate field. Otherwise `null` ("not stated").
5. **Reconcile** against the engine's total funded debt for that year. Gap within 0.5% → a grey "Not classified" block for the remainder. Blocks above the total, or a gap larger than 0.5% → the whole bar falls back to one "Not split" block (status `unavailable` for the split, with the reason), total unchanged.
6. Drawn revolver at $0 → shown in the instrument list, not as a block.

**Output.** `series.debt_composition`: list of bars (label, period_end, total, status, segments[name, seniority, secured, value, instruments[name, value, rate, maturity, tag], source]). Ordering: senior blocks first (bottom), then not stated, then junior, then "Not classified".

**Report.** Stacked bar chart in section 4 (Debt and leverage), one colour per block, legend below, hover shows the instruments. Vidit gets the same `series` entry for the memo.

**Checks.** New background check `debt_blocks_match_total` per year; a fail shows in the top alert like the others.

**Docs.** `docs/INPUT_CONTRACT.md` gains the `debt_instruments` key for Saksham.

## Builder's calls (to check)
- 0.5% tolerance for the "Not classified" block (carrying-value rounding; tighter than the 5% maturity check because these are like-for-like balances).
- Member names turned into readable labels by splitting CamelCase ("FixedRate6625NotesDueOctober2030" → "6.625% notes due Oct 2030") on a best-effort basis; the raw tag is always kept in the hover.
- Companies with no instrument-level tags get a single "Not split" block with the reason, not an error.

## Open with Ashley
- Is "senior or not" satisfied by the filing's own groups (BBWI: guaranteed vs not guaranteed, both senior unsecured)?
- One block per group, or one per instrument?
