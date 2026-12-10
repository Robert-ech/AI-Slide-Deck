# context.py: how to use

Pulls short verbatim excerpts from a company's latest 10-K (and the latest 10-Q if it is newer) so the LLM has text to explain the metrics from `source_check.py`. SEC only, nothing is summarized.

## Setup (once)

```
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

In `.env` next to the script:

```
SEC_USER_AGENT=Saksham Arora sakshamarora1202@gmail.com
```

## Run

```
python context.py GOOGL                  # writes context_GOOGL.json
python context.py GOOGL --out ctx.json   # custom path
```

It prints the company, the number of excerpts and the topics found. If the filings can't be fetched, it exits with an error and writes no file.

## Output

```
{"company": {"name", "ticker", "cik"},
 "filing_text": [{"id", "topic", "supports", "form", "period_end", "section", "filing", "text"}]}
```

- `supports` lists the metric names the excerpt explains (for example `interest_expense`), so the LLM can pair an excerpt with a metric.
- `filing` is the URL of the source document, for citations.
- Join with the metrics file (`output_<TICKER>.json`) on ticker or CIK.

## Known limits

- Companies that put MD&A in an exhibit (EX-13) have no MD&A excerpts.
- Amended filings (10-K/A, 10-Q/A) are ignored.
- Customers and seasonality, and interest and tax, can be noisy.
