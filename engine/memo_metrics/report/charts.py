"""Inline SVG charts. Pure functions: list of points in, SVG text out. A null value is a gap, never a zero."""
from html import escape

from .format import fmt_value

W, H = 600, 230
PAD_L, PAD_R, PAD_TOP, PAD_BOT = 12, 12, 26, 44


def bar_chart(points: list[dict], value_key: str, *, unit: str, top_key: str | None = None,
              top_unit: str = "fraction", highlight_max: bool = False, marker_key: str | None = None,
              marker_unit: str | None = None) -> str:
    n = max(len(points), 1)
    vals = [p.get(value_key) for p in points]
    marks = [p.get(marker_key) for p in points] if marker_key else []
    nums = [v for v in vals + marks if v is not None]
    hi_v, lo_v = max(nums + [0]), min(nums + [0])
    span = (hi_v - lo_v) or 1
    plot_h = H - PAD_TOP - PAD_BOT
    y = lambda v: PAD_TOP + (hi_v - v) / span * plot_h
    slot = (W - PAD_L - PAD_R) / n
    bw = slot * 0.62
    best = max((v for v in vals if v is not None), default=None)
    out = [f'<svg viewBox="0 0 {W} {H}" class="chart" role="img" xmlns="http://www.w3.org/2000/svg">',
           f'<line class="axis" x1="{PAD_L}" x2="{W - PAD_R}" y1="{y(0):.1f}" y2="{y(0):.1f}"/>']
    for i, p in enumerate(points):
        cx = PAD_L + slot * i + slot / 2
        v = vals[i]
        out.append(f'<text class="lbl" x="{cx:.1f}" y="{H - 24}" text-anchor="middle">{escape(str(p.get("label", "")))}</text>')
        if v is None:
            out.append(f'<text class="gap" x="{cx:.1f}" y="{y(0) - 6:.1f}" text-anchor="middle">n/a</text>')
            continue
        top, bot = (y(v), y(0)) if v >= 0 else (y(0), y(v))
        cls = "bar hi" if highlight_max and v == best else ("bar est" if p.get("status") == "estimated" else "bar")
        out.append(f'<rect class="{cls}" x="{cx - bw / 2:.1f}" y="{top:.1f}" width="{bw:.1f}" height="{max(bot - top, 0.5):.1f}"/>')
        out.append(f'<text class="val" x="{cx:.1f}" y="{H - 8}" text-anchor="middle">{escape(fmt_value(v, unit))}</text>')
        if "hi" in cls:
            out.append(f'<text class="tag" x="{cx:.1f}" y="{top - 5:.1f}" text-anchor="middle">largest</text>')
        elif top_key and p.get(top_key) is not None:
            out.append(f'<text class="top" x="{cx:.1f}" y="{top - 5:.1f}" text-anchor="middle">'
                       f'{escape(fmt_value(p[top_key], top_unit))}</text>')
        if marker_key and marks[i] is not None:
            out.append(f'<circle class="marker" cx="{cx:.1f}" cy="{y(marks[i]):.1f}" r="4">'
                       f'<title>{escape(fmt_value(marks[i], marker_unit or unit))}</title></circle>')
    out.append("</svg>")
    return "".join(out)


def seg_title(seg: dict) -> str:
    lines = [f'{seg["name"]}: {fmt_value(seg["value"], "usd")}']
    lines += [f'  {i["name"]}: {fmt_value(i["value"], "usd")}' for i in seg.get("instruments", [])]
    return "\n".join(lines)


def legend_label(seg: dict) -> str:
    if seg["name"] in ("Not classified", "Not split"):
        return seg["name"]
    prefix = {"senior": "Senior", "junior": "Junior"}.get(seg.get("seniority"), "Seniority not stated")
    return f'{prefix} · {seg["name"]}'


def stacked_bar_chart(bars: list[dict], *, unit: str = "usd") -> str:
    """One stacked bar per period; segments bottom-up in the order given. Same block name = same colour in every bar."""
    names = []
    for b in bars:
        for s in b["segments"]:
            if s["name"] not in names:
                names.append(s["name"])
    colour = {n: ("grey" if n in ("Not classified", "Not split") else f"s{i % 5}") for i, n in enumerate(names)}
    n = max(len(bars), 1)
    top_v = max([b["total"] or 0 for b in bars] + [1])
    plot_h = H - PAD_TOP - PAD_BOT
    slot = (W - PAD_L - PAD_R) / n
    bw = slot * 0.5
    base = PAD_TOP + plot_h
    out = [f'<svg viewBox="0 0 {W} {H}" class="chart" role="img" xmlns="http://www.w3.org/2000/svg">',
           f'<line class="axis" x1="{PAD_L}" x2="{W - PAD_R}" y1="{base:.1f}" y2="{base:.1f}"/>']
    for i, b in enumerate(bars):
        cx = PAD_L + slot * i + slot / 2
        out.append(f'<text class="lbl" x="{cx:.1f}" y="{H - 24}" text-anchor="middle">{escape(str(b["label"]))}</text>')
        if b["total"] is None:
            out.append(f'<text class="gap" x="{cx:.1f}" y="{base - 6:.1f}" text-anchor="middle">n/a</text>')
            continue
        y = base
        for s in b["segments"]:
            if s["value"] <= 0:   # a "Less: discounts..." adjustment is listed, not drawn
                continue
            h = s["value"] / top_v * plot_h
            y -= h
            out.append(f'<rect class="seg {colour[s["name"]]}" x="{cx - bw / 2:.1f}" y="{y:.1f}" width="{bw:.1f}" '
                       f'height="{max(h, 0.5):.1f}"><title>{escape(seg_title(s))}</title></rect>')
        out.append(f'<text class="top" x="{cx:.1f}" y="{y - 5:.1f}" text-anchor="middle">'
                   f'{escape(fmt_value(b["total"], unit))}</text>')
    out.append("</svg>")
    seen = {}
    for b in bars:
        for s in b["segments"]:
            seen.setdefault(s["name"], s)
    out.append('<div class="legend">' + "".join(
        f'<span><span class="sw {colour[nm]}"></span>{escape(legend_label(s))}</span>' for nm, s in seen.items())
        + "</div>")
    return "".join(out)
