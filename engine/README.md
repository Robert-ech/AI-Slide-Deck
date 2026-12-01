# memo_metrics — credit memo metrics engine

Turns one company's raw SEC JSON (from `pull_sec_data.py`) into every number the credit memo needs. Each number comes with its status, formula, inputs and SEC source.

```
pip install pytest
python -m pytest -q                                       # 80 tests; 3 answer-key tests skip until verified
python -m memo_metrics.engine data/BBWI.json out/BBWI.metrics.json
```

- **Spec:** `docs/specs/2026-11-09-metrics-engine-design.md`
- **Plan:** `docs/plans/2026-11-09-metrics-engine-plan.md`
- **Accuracy checklist:** `docs/ANSWER_KEY_CHECKLIST.md`. Fill in `verified_by` in `tests/answer_key.json` once checked.
- **Settings:** all of Ashley's definitions live in `memo_metrics/config.py`.
