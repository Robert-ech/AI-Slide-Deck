# Fieldnote: local credit research memo

Fieldnote is a private, single-analyst Next.js workbench for public- and private-company credit research. It turns collected evidence into a cited memo. Walmart and Microsoft FY2026 are fixed, manually reconciled two-page previews; public memos generated through the integrated metrics pipeline add a third credit-detail page.

## Run locally

~~~sh
npm install
cp .env.example .env.local
npm run dev
~~~

Open the local address printed by Next.js. The server binds to 127.0.0.1. You can inspect either fixed pilot without credentials. For a fresh memo, set SEC_USER_AGENT in .env.local to a project name and real contact email, or use the sidebar to import the official SEC companyfacts and submissions JSON files. The app links to the official downloads. Imported JSON and SQLite data stay in ignored data/.

## Workbench and memo

1. Search by company name or ticker and select a company. The fixed Walmart and Microsoft preview buttons are design and reconciliation references.
2. Generate a draft through the [integrated pipeline](docs/INTEGRATION.md), which collects SEC data and builds the metrics bundle. The calculator retains concept, unit, period, accession, filed date, and source URL for selected filing facts and shows an explicit N/A reason when a calculation is unsupported.
3. Review the letter-sized memo pages. Page 1 shows supported measures, annual revenue bars and gross-margin values, debt maturities, Google search interest, and a dated credit rating when supported. Page 2 covers business drivers, risks, opportunities, industry context, dated public evidence, and a numbered source register. Engine memos add page 3 for detailed credit measures and checks.
4. Add and review evidence in the workbench. Team 1 can supply dated earnings-transcript notes alongside news and company releases to support explanations of financial changes. Maturity schedules, dated ratings, and Google Trends CSV exports are manual, source-linked imports. The Trends import stores the query, geography, period, retrieval date, and parsed index series, not the original CSV. Public industry context can be added with a source and analyst review; licensed IBISWorld context is optional when your account permits it.
5. Edit draft insights and review their cited sources. A memo cannot be marked reviewed until the source and insight checks pass. Without an OpenAI key, the app creates editable local observations; with a key, it drafts public-evidence insights through the Responses API with store disabled. Analyst review is still required.
6. For a private company, load a Team 1 evidence JSON bundle in the sidebar. The private memo presents the business, founders, funding, investors, competitors, and only supported financial measures. The [handoff contract](docs/private-handoff.md) and fictional example show the expected shape.
7. Use Print / Save as PDF. The app checks that all two or three memo pages fit before opening the browser print dialog. Choose Save as PDF there; there is no automated PDF service.

Fixed charge coverage in the engine memo is a provisional screening calculation pending Ashley's approval of the formula and inputs; the fixed previews keep it unavailable. Unsupported figures and sections are omitted from the printed memo; the calculator retains reasons for unavailable values. The app does not manufacture a value or claim that Google Trends or rating agencies are queried automatically. The headline measures and writing density are provisional pending Ashley's feedback.

## Verification

~~~sh
npm run typecheck
npm test
npm run check:pilots:fixed
npm run build
~~~

The fixed check reconciles both bundled FY2026 previews without network access. Run npm run check:pilots after SEC access works or after importing the official JSON files; it checks fresh calculator output and does not silently substitute the fixed previews. [Pilot benchmarks](docs/pilot-benchmarks.md) give the filing arithmetic and maturity-basis differences. [Metric rules](docs/metric-spec.md) define formulas and N/A behavior. [Evidence imports](docs/evidence-imports.md) describe manual source and review requirements. [Memo improvement list](docs/memo-improvements.md) tracks the latest frontend feedback and remaining memo decisions; [Ashley review brief](docs/ashley-review.md) gives the questions behind them.

## Local data and access

The repository is public; do not commit confidential evidence bundles. .gitignore excludes credentials, SQLite, downloaded SEC data, licensed reports, source extracts, generated PDFs, and local visual-check output. The app accepts local write requests only from loopback origins and expected content types. API keys and passwords are read by server routes, not embedded in the browser bundle. A configured SEC, IBISWorld, or OpenAI integration sends the inputs needed for that service; local storage does not mean those enabled services are offline.

Before setting IBISWORLD_LICENSE_CONFIRMED=true, verify that your account permits API retrieval and local display of the chosen report. Licensed text is excluded from OpenAI prompts. A public source link added by an analyst is a citation to review, not automated verification of its contents.

The FY2026 pilot previews are dated examples, not live filing refreshes. SEC requests may return HTTP 403 in some environments even with a valid user agent; use the official JSON import path then. Ashley's metric ranking, fixed-charge-coverage definition, and writing examples remain review items.

## Standalone presentation demo

The self-contained **DS3 × J.P. Morgan frontend demo** lives in [`frontend/`](frontend/). It uses the same dated Walmart and Microsoft FY2026 pilot examples, needs no credentials, and does not make live research requests. Run it separately from the analyst workbench:

~~~sh
cd frontend
npm ci
npm run dev
~~~

For a static production preview, run `npm run build` and `npm start` in `frontend/`; the preview server defaults to `http://127.0.0.1:8767`. The root workbench is the functional memo-generation prototype, while the frontend folder is the presentation preview. The two interfaces are not wired together. The J.P. Morgan wordmark assets in `frontend/public/brand/` are for this project demo and remain the owner's trademarks.

The Python data-collection scripts on `main` (`source_check.py`, `context.py`, and `reputation.py`) are separate from both web interfaces. Create a virtual environment and install `requirements.txt` as shown in [`context_usage.md`](context_usage.md) before running them. Review script outputs before using them as memo evidence; no automatic transfer into the workbench is implemented.
