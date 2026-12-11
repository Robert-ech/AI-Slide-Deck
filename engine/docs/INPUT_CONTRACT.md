# Data → Metrics Engine: Input Format

**For:** Saksham and Dom (data workstream) · **From:** Daksh (metrics engine) · 10 Nov 2026

This is the JSON your pipeline should produce for each company. The metrics engine reads it, does every calculation, and outputs the memo metrics. A working example built from real Nike data is in `docs/sample_input_NKE.json`. `pull_sec_data.py` already produces this exact format, so feel free to reuse it.

## 1. What changes from the current output

| | Current sample (`message.txt`) | Needed |
|---|---|---|
| Main content | `metrics`: finished ratios (EBITDA, FCCR 2.35x, net debt / EBITDA…) | `line_items`: the **raw filed numbers** behind them |
| History | Latest values; one 4-year net-leverage series | Every period since 2019: annual, quarterly, year-to-date |
| Traceability | One filing-folder link per metric | Tag, period, form, filed date and accession number **for every number** |
| Definitions | Your formulas (net debt / EBITDA, FCCR with taxes) | No formulas. The engine applies Ashley's definitions. |
| Share price | Inside `market_cap` | A separate `market` block |
| Your ratios | The main output | Optional `provider_ratios`, used only as a cross-check |

**Why the change.** Ashley's definitions differ from the providers'. She defines leverage as total funded debt / EBITDA, not net debt, and FCCR has open questions. If we only get finished ratios, we can't recalculate them her way, chart history, or footnote each number to its filing.

## 2. Top-level shape

```json
{
  "company":   { "ticker": "NKE", "cik": "0000320187", "name": "NIKE, Inc.", "sic": "3021",
                 "sic_description": "Rubber & Plastics Footwear", "fiscal_year_end": "0531" },
  "pulled_at": "2026-11-09",
  "source":    "SEC EDGAR companyfacts + submissions",
  "filings":   [ { "form": "10-K", "accn": "...", "filed": "...", "report_date": "...", "doc_url": "...", "index_url": "..." } ],
  "line_items":[ ...see section 3... ],
  "market":    { "price": 39.88, "as_of": "2026-11-09", "source": "FMP quote", "currency": "USD", "logo_url": "..." },
  "debt_instruments": [ ...see section 3b... ],              // per-instrument debt facts from the last two 10-Ks
  "fmp":       { "quote": [...], "profile": [...] },          // optional: raw FMP responses, as returned
  "provider_ratios": { ... }                                  // optional: your current metrics block, unchanged
}
```

**Required:** `company`, `filings`, `line_items`.

**Strongly wanted:** `market` (without it, market cap, EV and EV/EBITDA show "not disclosed").

## 3. `line_items`: one row per reported value

```json
{ "item": "revenue",
  "tag": "RevenueFromContractWithCustomerExcludingAssessedTax", "taxonomy": "us-gaap",
  "value": 46398000000, "unit": "USD",
  "period_start": "2025-06-01", "period_end": "2026-05-31",
  "form": "10-K", "filed": "2026-07-15", "accn": "0000320187-26-000088",
  "filing_fy": 2026, "filing_fp": "FY", "frame": "CY2025",
  "source_url": "https://www.sec.gov/Archives/edgar/data/320187/000032018726000088/" }
```

| Field | Rule |
|---|---|
| `item` | Our standard name (list in section 4). Several tags can map to one item. |
| `tag` | The exact SEC tag the value came from. Never rename it: it's how we footnote. |
| `value` | Exactly as filed: full dollars (not millions), no rounding, sign as filed |
| `unit` | `USD` for money, `shares` for share counts, `pure` for rates |
| `period_start` | **`null` for balance-sheet items** (cash, debt, inventory…). These are snapshots, not periods. |
| `period_end` | ISO date |
| `form`, `filed`, `accn` | From the SEC row. Keep 10-K, 10-K/A, 10-Q and 10-Q/A. |
| `filing_fy`, `filing_fp` | Copy them, but note they describe the *filing*, not the figure |
| `source_url` | Link to the filing folder for that `accn` |

## 3b. `debt_instruments`: per-instrument debt facts (for the debt-by-type bar)

The company-wide API (companyfacts) has no per-bond detail. Download the XBRL instance file (`*_htm.xml`) of the **last two 10-Ks** from each filing folder and keep every numeric fact whose context has a debt dimension (`DebtInstrumentAxis`, `LongtermDebtTypeAxis`, `ShortTermDebtTypeAxis`, `CreditFacilityAxis`; `FinancialInstrumentAxis` and `LineOfCreditFacilityAxis` may appear alongside). Skip facts with any other dimension. `xbrl_debt.extract_debt_rows()` does exactly this.

```json
{ "concept": "LongTermDebt", "value": 839000000, "unit": "usd", "instant": "2026-01-31", "start": null, "end": null,
  "dims": { "DebtInstrumentAxis": "FixedRate6625NotesDueOctober2030Member",
            "FinancialInstrumentAxis": "WithSubsidiaryGuaranteeMember" },
  "form": "10-K", "accn": "0000701985-26-000012", "filed": "2026-03-17", "source_url": "https://www.sec.gov/Archives/..." }
```

Same rules as `line_items`: no renaming, no grouping, no seniority labels. Missing key = the bar shows "Not split".

## 4. Items and tags

Use the ranked tag lists in `memo_metrics/config.py` (`TAGS`). They start from your `FY_TAGS`, plus fallbacks we found on real companies. Keep **every** candidate tag's rows; the engine picks between them.

| Group | Items |
|---|---|
| Income statement | `revenue`, `cogs`, `gross_profit`, `sga`, `operating_income`, `net_income`, `da`, `interest_expense`, `income_tax_expense`, `pretax_income`, `net_interest_nonoperating` |
| Cash flow | `cfo`, `capex`, `interest_paid`, `taxes_paid`, `dividends`, `buybacks`, `debt_repaid`, `debt_issued` |
| Balance sheet | `cash`, `st_investments`, `receivables`, `inventory`, `payables`, `current_assets`, `current_liabilities`, `total_assets`, `total_liabilities`, `equity`, `liabilities_and_equity` |
| Debt | `ltd_total`, `ltd_noncurrent`, `ltd_current`, `debt_current`, `short_term_borrowings`, `revolver` |
| Maturities | `maturity_y1` … `maturity_y5`, `maturity_after_y5` |
| Leases | `op_lease_liability`, `op_lease_liability_current`, `op_lease_liability_noncurrent`, `op_lease_cost`, `finance_lease_liability` |
| Shares | `shares_outstanding` (dei), `diluted_shares` |

## 5. Cleaning rules: what to do and what not to do

**Do**

- Keep **all periods since 2019-01-01**: annual, quarterly, and year-to-date (6- and 9-month).
- Keep **duplicates and restatements**. The same period filed in several 10-Ks or 10-Qs stays as separate rows. The engine picks the latest filing and logs the restatement. (The sample shows a revenue figure reported in two 10-Qs.)
- Keep 10-Q cash-flow figures as filed (year-to-date).
- Record any fetch errors instead of failing the whole company.

**Don't**

- Don't calculate anything: no EBITDA, no Q4, no LTM, no ratios.
- Don't fill gaps with zeros or estimates. If a tag isn't there, the row isn't there.
- Don't convert units or round.
- Don't pick one tag per item. Send them all.

## 6. How to check your output

Run the engine on your file. If the format is right it prints a summary line, and on a full pull the self-checks should pass (the trimmed sample file is too small for them, so it shows 0/1 checks; that is expected):

```
python3 -m memo_metrics.engine your_output/NKE.json out/NKE.metrics.json
python3 -m memo_metrics.report out/NKE.metrics.json      # optional: readable HTML page
```

If the numbers match what `pull_sec_data.py NKE` gives for the same company, the handoff works.
