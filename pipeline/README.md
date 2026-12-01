# pipeline

Builds `data/bundles/<TICKER>/`, the folder the memo app reads (contract: `docs/INTEGRATION.md`).
`run.py` and `batch_test.py` use only the Python standard library (3.10+); the scripts they call need the packages below.

## Setup

```
python3 -m pip install -r pipeline/requirements.txt
```

Put keys in `<repo>/.env.local` or `<repo>/.env` (`KEY=value`, `#` comments). Real environment variables win over
both files, `.env.local` wins over `.env`. The merged values are passed to every step; secret values are masked in
logs and in `manifest.json`.

| Variable | Needed for |
|---|---|
| `SEC_USER_AGENT` | **Required** for live runs (pull, context, reputation, source_check). EDGAR wants a name and contact email. |
| `LLM_API_KEY` | Optional. Dom's reputation summary (Gemini). Without it the flag/headlines are still written, summary says "Not summarized". |
| `LLM_BASE_URL` | `https://generativelanguage.googleapis.com/v1beta/openai/` |
| `LLM_MODEL` | `gemini-3.5-flash-lite` |
| `FMP_API_KEY` | Optional. Market data (price, market cap) in the pull; also used by source_check. |

## One company

```
python3 pipeline/run.py BBWI
python3 pipeline/run.py BBWI YETI AAPL
python3 pipeline/run.py BBWI --raw engine/data/BBWI.json --skip-context --skip-reputation   # offline
```

Flags: `--raw PATH` (use a saved raw SEC JSON instead of pulling; a folder of `<TICKER>.json` works for several
tickers), `--skip-context`, `--skip-reputation`, `--cross-check` (also run `source_check.py` and compare),
`--bundles-dir DIR` (default `data/bundles`), `--python EXE` (interpreter for the steps), `--timeout SECONDS`
(per step, default 300), `--quiet`.

Exit code 0 when every ticker's required steps (pull, engine) succeeded, else 1. One summary line per ticker.

## Many companies

```
python3 pipeline/batch_test.py                                   # AAPL BBWI COST NKE TSLA YETI WMT MSFT KO F DAL HD
python3 pipeline/batch_test.py KO DAL F --skip-reputation
python3 pipeline/batch_test.py --file my_tickers.txt
python3 pipeline/batch_test.py --raw-dir engine/data --skip-context --skip-reputation   # offline
python3 pipeline/batch_test.py --summary-only AAPL BBWI          # re-summarize existing bundles
```

Writes `data/bundles/_batch_summary.md` and `_batch_summary.csv`: steps ok/failed, engine checks passed and
which failed, headline FY, revenue, EBITDA (+status), total funded debt, gross leverage, FCCR, number of
unavailable metrics in the headline year, debt composition status, context excerpts, reputation level.

## Output: `data/bundles/<TICKER>/`

| File | From | |
|---|---|---|
| `manifest.json` | pipeline | `{ticker, created_at, ok, raw_source, steps: {step: {ok, seconds, error, output}}}` (output = last ~800 chars) |
| `raw.json` | `engine/pull_sec_data.py` | raw SEC facts (required) |
| `metrics.json` | `memo_metrics.engine` | every number in the memo (required) |
| `report.html` | `memo_metrics.report` | Daksh's standalone report |
| `context.json` | `context.py` | Saksham's verbatim filing excerpts |
| `reputation.json` | `reputation.py` | Dom's flag, headlines, summary |
| `source_check.json` | `source_check.py` (`--cross-check`) | Saksham's multi-source JSON |
| `cross_check.json` | pipeline (`--cross-check`) | engine vs source_check on FY revenue, EBITDA, debt, cash; `flag` is `diff` when >2% apart |

A missing optional file means that step failed or was skipped (see `manifest.json`).

How it stays safe for the app: each bundle is built in `data/bundles/<TICKER>.tmp.*` and swapped in only when pull
and engine succeed. If a required step fails, the previous bundle is kept and the failed run is recorded in
`data/bundles/<TICKER>.failed.json` (deleted on the next success).

## Tests (offline)

```
python3 -m pytest -q pipeline/tests
```

They use raw JSON files from `$PIPELINE_RAW_DIR`, else `engine/data/` (skipped if neither has `BBWI.json`).
