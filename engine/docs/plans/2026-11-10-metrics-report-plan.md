# Metrics Report Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A self-contained HTML metrics preview page for each company, generated from the engine's metrics JSON.

**Architecture:** Pure functions in three layers. `format.py` turns one metric dict into display text. `charts.py` turns a list of series points into an SVG string. `render.py` assembles the page's 8 sections. A CLI writes the file. The report reads the JSON only.

**Tech Stack:** Python 3.11+ standard library (`html`, `json`, `argparse`), `pytest`.

**Spec:** `docs/specs/2026-11-10-metrics-report-design.md`

## Global Constraints

- The report only reads the metrics JSON. No calculation beyond formatting.
- No invented data. Display text by status:

  | Status | Shown as |
  |---|---|
  | `unavailable` | "not disclosed" |
  | `not_meaningful` | "n.m." |
  | `not_applicable` | "n/a" |

  The page must never contain the text "None" or "nan".
- One self-contained HTML file: inline CSS and SVG, no external URLs except the SEC filing links in Sources.
- Banner text, exactly: `Metrics preview — not the client memo`
- FCCR label: `screening only`. Implied rate label: `not a contractual coupon`.
- Formats:

  | Unit | Example |
  |---|---|
  | `usd` | $7.29bn / $284m / $950 |
  | `x` | 2.8x |
  | `fraction` | 12.8% |
  | `bp` | +35bp |
  | `days` | 78 days |

- All text from the JSON goes through `html.escape`.

## Review Focus

1. **A company where every market metric is unavailable** (all current fixtures): the reasons appear in Data quality and the page still renders. Test in Task 3.
2. **A series with null values:** the chart shows a gap labelled "n/a", not a zero bar. Test in Task 2.
3. **Negative values** (net leverage, FCF): a minus sign, and bars drawn below or flagged without breaking the SVG. Test in Task 1 (format) and Task 2 (negative bar).
4. **A bank output** where most metrics are `not_applicable`: renders "n/a" with no crash. Test in Task 3.
5. **Company names with `&` or `<`** (e.g. "Bath & Body Works"): escaped correctly. Test in Task 3.

---

### Task 1: Formatting

**Files:** Create `memo_metrics/report/__init__.py`, `memo_metrics/report/format.py`. Test: `tests/test_report.py`.

**Interfaces:**
- `fmt(m: dict) -> str`, where `m` is one metric record (value, unit, status, …).
- `fmt_value(value: float | None, unit: str) -> str`
- `status_class(status: str) -> str`, returning `"ok" | "est" | "na"`.
- `title_for(m: dict) -> str`: hover text with the formula, inputs, flags and reason.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.parametrize("v,u,out", [(7_291_000_000,"usd","$7.29bn"),(284_000_000,"usd","$284m"),(950,"usd","$950"),
    (-14_045_000_000,"usd","-$14.05bn"),(2.8203,"x","2.8x"),(-0.978,"x","-1.0x"),(0.12823,"fraction","12.8%"),
    (35.36,"bp","+35bp"),(-1.97,"bp","-2bp"),(78.2,"days","78 days")])
def test_fmt_value(v,u,out): assert fmt_value(v,u) == out

def test_fmt_status_text():
    assert fmt({"value": None, "unit": "x", "status": "unavailable", "reason": "r"}) == "not disclosed"
    assert fmt({"value": None, "unit": "x", "status": "not_meaningful"}) == "n.m."
    assert fmt({"value": None, "unit": "x", "status": "not_applicable"}) == "n/a"
    assert fmt({"value": 2.0, "unit": "x", "status": "estimated"}) == "2.0x"
    assert status_class("estimated") == "est" and status_class("unavailable") == "na"

def test_title_lists_formula_flags_reason():
    t = title_for({"formula": "a / b", "inputs": {"a": 1}, "flags": ["f1"], "reason": "why"})
    assert "a / b" in t and "f1" in t and "why" in t
```

- [ ] **Step 2:** Run `python3 -m pytest tests/test_report.py -q`. Expected: FAIL (import error).
- [ ] **Step 3:** Implement per the Interfaces block.
- [ ] **Step 4:** Run the suite. Expected: PASS.
- [ ] **Step 5:** Commit: `feat: report formatting`

### Task 2: Charts

**Files:** Create `memo_metrics/report/charts.py`. Test: `tests/test_report.py`.

**Interfaces:**
- `bar_chart(points: list[dict], value_key: str, *, unit: str, top_key: str | None = None, highlight_max: bool = False, marker_key: str | None = None) -> str`
  - Returns `<svg …>…</svg>`.
  - One `<rect class="bar">` per point that has a non-null value, in the order given.
  - A null value gives `<text class="gap">n/a</text>`.
  - Each point's `label` appears as an axis label. When `top_key` is set, its value is formatted above the bar.
  - `fmt_value(value, unit)` is written under each bar.
  - `marker_key` draws a circle (`class="marker"`) for that point, e.g. net leverage.
  - `highlight_max` gives the largest bar `class="bar hi"`.
  - Negative values draw downward from a zero baseline.

- [ ] **Step 1: Write the failing tests**

```python
def test_bar_count_and_order():
    s = bar_chart([{"label":"A","v":1},{"label":"B","v":2}], "v", unit="usd")
    assert s.count('class="bar') == 2 and s.index(">A<") < s.index(">B<")

def test_null_is_gap_not_bar():   # Review Focus 2
    s = bar_chart([{"label":"A","v":None},{"label":"B","v":2}], "v", unit="usd")
    assert s.count('class="bar') == 1 and 'class="gap"' in s

def test_negative_bar_renders():  # Review Focus 3
    s = bar_chart([{"label":"A","v":-1.0},{"label":"B","v":2.0}], "v", unit="x")
    assert s.count('class="bar') == 2 and "-1.0x" in s

def test_highlight_and_marker():
    s = bar_chart([{"label":"A","v":1,"m":0.5},{"label":"B","v":3,"m":1}], "v", unit="x", highlight_max=True, marker_key="m")
    assert 'class="bar hi"' in s and s.count('class="marker"') == 2
```

- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Implement. Fixed viewBox 600×220; bar width = plot width ÷ n; colours from CSS variables (`var(--bar)`, `var(--hi)`, `var(--marker)`).
- [ ] **Step 4:** Run the suite. Expected: PASS.
- [ ] **Step 5:** Commit: `feat: report SVG charts`

### Task 3: Page renderer and CLI

**Files:** Create `memo_metrics/report/render.py`, `memo_metrics/report/__main__.py`. Test: `tests/test_report.py`.

**Interfaces:**
- `render_report(metrics: dict) -> str`: the full HTML document with sections 1–8 in spec order. Section ids: `key`, `revenue`, `margins`, `debt`, `liquidity`, `cashflow`, `quality`, `sources`.
  - Each number is `<span class="v {status_class}" title="{title_for}">{fmt}</span>`.
  - Source superscripts link `#S3` to `<li id="S3">` in Sources.
- CLI: `python -m memo_metrics.report <metrics.json> [-o out.html]`. The default output is `reports/<TICKER>.report.html`; it creates the folder and prints the path.

- [ ] **Step 1: Write the failing tests** (fixtures go through `compute_metrics(load(t))`):

```python
@pytest.mark.parametrize("t", ["AAPL","BBWI","YETI"])
def test_page_complete(t):
    out = compute_metrics(load(t)); html = render_report(out)
    assert "Metrics preview — not the client memo" in html
    assert "None" not in html and "nan" not in html
    for k in ["revenue","gross_leverage","fccr","current_ratio"]:
        for p in out["periods"]["columns"]:
            assert fmt(out["metrics"][k][p]) in html
    for sid in set(re.findall(r'href="#(S\d+)"', html)):
        assert f'id="{sid}"' in html
    for m in out["metrics"].values():
        for rec in m.values():
            if rec["status"] == "unavailable":
                assert html_mod.escape(rec["reason"]) in html     # Review Focus 1

def test_name_escaped():  # Review Focus 5
    out = compute_metrics(load("BBWI")); out["company"]["name"] = "A & <B>"
    assert "A &amp; &lt;B&gt;" in render_report(out)

def test_bank_renders_na():  # Review Focus 4
    rows = [{"item":"revenue","value":100,"period_start":"2025-01-01","period_end":"2025-12-31"},
            {"item":"current_assets","value":1,"period_end":"2025-12-31"}]
    html = render_report(compute_metrics(make_raw(rows, sic="6021")))
    assert "n/a" in html and "None" not in html

def test_cli_writes_report(tmp_path):
    src = tmp_path/"m.json"; src.write_text(json.dumps(compute_metrics(load("YETI"))))
    dst = tmp_path/"r.html"
    subprocess.run([sys.executable,"-m","memo_metrics.report",str(src),"-o",str(dst)], check=True)
    assert dst.read_text().startswith("<!DOCTYPE html>")
```

- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Implement per the Interfaces block and spec section 2. The CSS defines `--bar --hi --marker --ok --est --na --bg --fg`, with a dark-mode override, plus `@media print`.
- [ ] **Step 4:** Run the full suite, then `python3 -m memo_metrics.report out/BBWI.metrics.json`. Expected: all PASS and the file is written.
- [ ] **Step 5:** Commit: `feat: metrics report page and CLI`
