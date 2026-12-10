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

It prints the company, the number of excerpts and the topics found, and warns about topics with no text. If the filings can't be fetched, it exits with an error and writes no file.

## Output

```
{"company": {"name", "ticker", "cik", "industry", "description"},
 "filing_text": [{"id", "topic", "supports", "form", "period_end", "filed", "accession", "section", "filing", "text"}]}
```

- `industry` is the SEC's SIC description (can be broad: Alphabet is "Services-Computer Programming, Data Processing, Etc."). Use `business_overview` for what the company does.
- `description` is the opening sentences of the 10-K business overview (verbatim, up to 500 characters), for a one-line "what the company does" under the company name. It skips openers that do not describe the company (e.g. Alphabet's founders' quote). `null` if there is no overview.
- `business_overview`, `competition` and `key_risks` come from the 10-K only (Items 1 and 1A). `key_risks` is usually the risk statements, not the paragraphs under them.
- `supports` lists the metric names the excerpt explains (for example `interest_expense`), so the LLM can pair an excerpt with a metric. It is empty for `key_risks` and `recent_developments`.
- `filing` is the URL of the source document, for citations. `filed` is its filing date and `accession` its SEC accession number.
- `strategy_and_outlook` and `recent_developments` (acquisitions, divestitures, new debt, restructurings, subsequent events) come from MD&A and the subsequent-events note. `supports` is empty for `recent_developments`.
- Join with the metrics file (`output_<TICKER>.json`) on ticker or CIK.

## Known limits

- Companies that put MD&A in an exhibit (EX-13) have no MD&A excerpts.
- Amended filings (10-K/A, 10-Q/A) are ignored.
- Customers and seasonality, and interest and tax, can be noisy.
- `strategy_and_outlook` often picks up capital spending, dividend or debt-issuance paragraphs, and is missing for companies whose MD&A has no strategy discussion (Apple, JPMorgan).
