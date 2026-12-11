"""python -m memo_metrics.report <metrics.json> [-o out.html]"""
import argparse
import json
from pathlib import Path

from .render import render_report


def main() -> None:
    ap = argparse.ArgumentParser(description="Render a metrics JSON as an HTML preview page")
    ap.add_argument("metrics_json")
    ap.add_argument("-o", "--out")
    a = ap.parse_args()
    data = json.loads(Path(a.metrics_json).read_text())
    out = Path(a.out or f"reports/{data['company'].get('ticker') or 'company'}.report.html")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render_report(data))
    print(out)


if __name__ == "__main__":
    main()
