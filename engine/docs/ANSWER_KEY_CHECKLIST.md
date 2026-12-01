# Answer Key Checklist

This file is the accuracy evidence for Ashley. For each company, open the 10-K and compare the six figures in `tests/answer_key.json` with the filing. If they all match, put your name in that company's `verified_by`. The test then runs for that company on every change.

The figures were taken from SEC's tagged data by script, not typed by hand. This check confirms that the tagged data matches the document.

## How to check

1. Open the `filing` link for the company. It is the same for all six items.
2. For each item, go to the place named in `where_in_filing` and compare the number. The key stores full dollars; the 10-K shows millions or thousands.
3. All six match: set `"verified_by": "Daksh Madhu, <date>"`.
4. Anything differs: don't edit the number. Note it and tell the team, because it means the tagged data or our tag choice is wrong.

## What to check

| Company | Fiscal year | Revenue | Operating income | D&A | Total funded debt | Cash | Next-year principal |
|---|---|---|---|---|---|---|---|
| AAPL | FY2026 (ended 26 Sep 2026) | $478,834m | $158,063m | $13,423m | $80,111m | $36,305m | $9,991m |
| BBWI | FY2025 (ended 31 Jan 2026) | $7,291m | $1,126m | $254m | $3,892m | $953m | $284m |
| YETI | FY2025 (ended 3 Jan 2026) | $1,868.494m | $213.557m | $54.232m | $73.828m | $188.342m | $4.219m |

**What "total funded debt" means for each company:**

- **AAPL:** total term debt ($78,114m) plus commercial paper ($1,997m).
- **BBWI and YETI:** total long-term debt including the current portion. Neither has commercial paper or short-term borrowings.
