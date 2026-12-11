# Integration: one memo from four pieces of work

Local branch `daksh/integration` (not pushed). It combines:

| Piece | Owner | Where | Status in this branch |
|---|---|---|---|
| Memo app "Fieldnote" (Next.js) | Vidit | `src/`, `tests/`, `scripts/` | Unchanged except the additions listed below |
| Metrics engine (`memo_metrics`) | Daksh | `engine/` | Copied in whole; **replaces** Vidit's `buildFinancials()` as the source of every number |
| `context.py` (filing excerpts) | Saksham | repo root | Unchanged; run by the pipeline |
| `source_check.py` (multi-source table) | Saksham | repo root | Unchanged; optional cross-check (`--cross-check`) |
| `reputation.py` (legal + news + Gemini) | Dom | repo root | Unchanged (from `dom/free-llm`); run by the pipeline |

Teammates' files are byte-identical to their branches. Vidit's `src/lib/financials.ts` stays in the repo (his tests and the fixed pilot previews still use it); the memo route just no longer calls it.

## Flow

```
python3 pipeline/run.py BBWI            (or: Generate in the app, which runs the same command)
   1. engine/pull_sec_data.py BBWI      -> raw SEC facts + 10-K debt instruments
   2. python -m memo_metrics.engine     -> metrics.json   (all numbers, 10-K only, 3 FY columns)
   3. python -m memo_metrics.report     -> report.html    (Daksh's standalone report)
   3b. logo from the FMP profile        -> logo.png       (needs FMP_API_KEY; only FMP image hosts are fetched)
   4. context.py BBWI --out ...         -> context.json   (Saksham's verbatim filing excerpts)
   5. reputation.py BBWI                -> reputation.json (Dom: Item 3 + 90-day news + Gemini flag; retried up to 3x)
   6. (optional) source_check.py BBWI fy --out ... -> source_check.json + cross_check.json
   writes data/bundles/BBWI/ + manifest.json (what ran, what failed, how long)

App: POST /api/memos {ticker}
   -> loads data/bundles/BBWI (runs the pipeline first if the bundle is missing or refresh=true)
   -> src/lib/engine-bundle.ts converts it to Vidit's Memo shape
   -> Vidit's generateInsights() writes the narrative (filing excerpts and headlines are its sources)
   -> Vidit's MemoView pages 1-2 + new page 3 "Credit detail"
```

## Bundle contract: `data/bundles/<TICKER>/`

| File | Producer | Required | Shape |
|---|---|---|---|
| `manifest.json` | pipeline | yes | `{ticker, created_at, steps: {<step>: {ok, seconds, error?, output?}}}` |
| `metrics.json` | Daksh's engine | yes | Engine output (spec section 6): `company, periods, market, latest_10q, metrics, series, sources, checks, restatements, config_used` |
| `raw.json` | `pull_sec_data.py` | yes | Raw SEC facts (input to the engine) |
| `report.html` | engine report | no | Daksh's HTML report |
| `logo.png` | pipeline | no | Company logo from FMP, embedded in the memo and shown in every page header |
| `context.json` | `context.py` | no | `{company, filing_text: [{id, topic, supports, form, period_end, section, filing, text}]}` |
| `reputation.json` | `reputation.py` | no | `{reputation_flag, headlines, reputation_summary}` |
| `source_check.json` | `source_check.py` | no | Saksham's memo JSON |
| `cross_check.json` | pipeline | no | Engine vs source_check differences > 2% on revenue, EBITDA, debt, cash |

A missing optional file means that section is left out of the memo with a note; it is never filled with a guess.

## Mapping decisions (adapter, `src/lib/engine-bundle.ts`)

- App metric ids Vidit's page 1 already reads: `revenue`, `revenue-growth`, `gross-margin`, `ebitda`, `cash`, `debt` (= total funded debt), `leverage` (= gross leverage, total funded debt / EBITDA), `fccr`. Every other engine metric is carried as `engine.<name>`.
- Units: engine `fraction` -> app `percent` (x100), `bp` -> `percent` points (/100), `x` -> `multiple`, `usd` -> `USD`, `days` -> `days`.
- Status: engine `estimated` -> `estimated` (amber); `ok` with a `reported (...)` formula -> `reported`, other `ok` -> `calculated`; `unavailable` keeps the engine's reason.
- Sources: each engine source becomes `sec:<accession>` (same id style as Vidit's calculator). Each metric value gets one fact per source it used, so Vidit's citation markers work unchanged.
- Maturities: engine `series.maturities` fill Vidit's maturity panel as scheduled principal from the 10-K (seniority per year is not reported, so all "unclassified"). A manual import through Vidit's maturity route still replaces it.
- Seniority split: engine `series.debt_composition` is drawn on page 3 (stacked bar per FY, "Not split" when blocks don't reconcile).
- Failed engine checks: red alert at the top of page 1 and in the warnings list.
- Saksham's `supports` names are mapped to engine metric names (table in `engine-bundle.ts`) so each excerpt tells the writer which metric it explains.
- Dom's headlines become `public-news` sources (dated), so Vidit's "Dated public evidence" block and the writer can cite them. The flag and summary are shown on page 3.

## Open decisions for the team

1. Page count: Vidit's print check required exactly two pages; this branch allows a third "Credit detail" page when engine data is present.
2. Narrative model: Vidit's `generateInsights()` uses the OpenAI Responses API (`OPENAI_API_KEY`). Reputation uses Gemini (`LLM_API_KEY`). Without `OPENAI_API_KEY` the app writes local draft observations.

## How to run (on your Mac, in VS Code)

```
git switch daksh/integration
python3 -m pip install -r pipeline/requirements.txt
npm install                                    # no new npm packages; refreshes the lockfile state
# .env.local: SEC_USER_AGENT (already set), optional LLM_API_KEY / LLM_BASE_URL / LLM_MODEL for Gemini
python3 pipeline/run.py BBWI                   # build one bundle (about a minute: SEC + filing text + news)
npm run dev                                    # Generate draft memo for BBWI
python3 pipeline/batch_test.py                 # 12 companies -> data/bundles/_batch_summary.md
```

Tests: `npx tsx --test tests/engine-bundle.test.ts` (adapter, 6 real engine outputs), `npm test` (Vidit's suite),
`python3 -m pytest -q pipeline/tests`, `cd engine && python3 -m pytest -q`.

## Who built what in this branch

- Merges of `main` (Saksham) and `dom/free-llm` (Dom) into Vidit's app branch: history kept, files unchanged. One conflict in `.gitignore` resolved by keeping both sides.
- `engine/`: copy of Daksh's local "JPM Metrics" folder (no `.env`, data or outputs).
- `pipeline/`: built by a helper agent against this contract (15 offline tests).
- `src/lib/engine-*.ts`, `src/components/EngineCreditDetail.tsx`, `src/app/engine.css`, `tests/engine-bundle.test.ts`: new.
- Edits to Vidit's files, all additive and marked "Local integration": `src/app/api/memos/route.ts` (the one replacement), `src/lib/types.ts` (optional `engine` field), `src/components/MemoView.tsx` (page 3, check alert, amber, page count), `src/components/Workbench.tsx` (print check allows page 3), `src/app/layout.tsx` (stylesheet), `.env.example` (appended), `.gitignore` (exceptions appended).
