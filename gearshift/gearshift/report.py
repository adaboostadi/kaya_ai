"""Self-contained HTML report for a screen_donors or twin_check result (for demos and reviewers)."""
from __future__ import annotations

import html

BADGE = {"PASS": "#1a7f37", "FAIL": "#cf222e", "UNKNOWN": "#9a6700", "DEVIATION": "#9a6700",
         "PROPOSE": "#1a7f37", "PROPOSE_WITH_CONDITIONS": "#2f6f4f", "HOLD": "#9a6700", "NOT_WORTH_IT": "#57606a",
         "BLOCKED": "#cf222e", "CONDITIONAL": "#9a6700", "NEEDS_HUMAN": "#9a6700", "LATE": "#cf222e",
         "AT_RISK": "#9a6700"}

CSS = """
body{font-family:-apple-system,Segoe UI,Roboto,Helvetica,Arial,sans-serif;margin:0;background:#f6f8fa;color:#1f2328}
main{max-width:1100px;margin:0 auto;padding:28px 20px 60px}
h1{font-size:26px;margin:0 0 4px}h2{font-size:18px;margin:28px 0 10px}
.sub{color:#57606a;font-size:14px}
.card{background:#fff;border:1px solid #d0d7de;border-radius:10px;padding:16px 18px;margin:14px 0}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:12px}
.k{font-size:12px;color:#57606a;text-transform:uppercase;letter-spacing:.04em}.v{font-size:20px;font-weight:600}
.badge{display:inline-block;color:#fff;border-radius:999px;padding:2px 10px;font-size:12px;font-weight:600}
.banner{border-left:6px solid #1a7f37}.warn{border-left:6px solid #cf222e}
table{width:100%;border-collapse:collapse;font-size:14px;background:#fff}
th,td{text-align:left;padding:8px 10px;border-bottom:1px solid #d8dee4;vertical-align:top}
th{background:#f6f8fa;font-size:12px;text-transform:uppercase;color:#57606a}
details{margin:8px 0}summary{cursor:pointer;font-weight:600}
code,.src{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:12px;color:#57606a}
.math{font-family:ui-monospace,Menlo,monospace;font-size:12px;background:#f6f8fa;padding:4px 6px;border-radius:6px;display:block;margin-top:4px}
footer{color:#57606a;font-size:12px;margin-top:30px}
"""


def _e(x) -> str:
    return html.escape("" if x is None else str(x))


def _badge(s: str) -> str:
    return f'<span class="badge" style="background:{BADGE.get(s, "#57606a")}">{_e(s.replace("_", " "))}</span>'


def _sources(srcs) -> str:
    out = []
    for s in srcs or []:
        if "line" in s:
            pg = f" p{s['page']}" if s.get("page") else ""
            out.append(f'<div class="src">{_e(s["doc"])}{pg} line {s["line"]}: &ldquo;{_e(s.get("quote", ""))}&rdquo;</div>')
        elif "row" in s:
            out.append(f'<div class="src">{_e(s["doc"])} row {s["row"]}</div>')
        elif "rows" in s:
            out.append(f'<div class="src">{_e(s["doc"])} rows {_e(", ".join(map(str, s["rows"])))}</div>')
    return "".join(out)


def _checks_table(checks) -> str:
    rows = []
    for c in checks:
        extra = ""
        if c.get("math"):
            extra += f'<span class="math">{_e(c["math"])}</span>'
        if c.get("note"):
            extra += f"<div>{_e(c['note'])}</div>"
        rows.append(f"<tr><td>{_badge(c['status'])}</td><td><b>{_e(c['title'])}</b><div class='src'>{_e(c['layer'])} "
                    f"&middot; {_e(c['severity'])} &middot; conf {c['confidence']}</div></td><td>{_e(c['required'])}</td>"
                    f"<td>{_e(c['actual'])}</td><td>{extra}{_sources(c.get('sources'))}</td></tr>")
    return ("<table><tr><th>Status</th><th>Check</th><th>Required</th><th>Found</th><th>Why / source</th></tr>"
            + "".join(rows) + "</table>")


def screen_html(res: dict) -> str:
    late = res["late_unit"]
    best = next((o for o in res.get("options", []) if o["donor"] == res.get("recommended")), None)
    fa = late["forecast_arrival"]
    parts = [f"<h1>GearShift: donor screening for {_e(late['unit_id'])}</h1>",
             f"<div class='sub'>{_e(late['site'])} &middot; as of {_e(res.get('as_of'))} &middot; "
             f"sample data, all projects and vendors are fictional</div>",
             "<div class='card'><div class='grid'>",
             f"<div><div class='k'>Status</div><div class='v'>{_badge(late['risk'])}</div></div>",
             f"<div><div class='k'>Needed on site</div><div class='v'>{_e(late['need_on_site'])}</div></div>",
             f"<div><div class='k'>Forecast arrival</div><div class='v' style='font-size:16px'>P50 {_e(fa['p50'])}<br>P90 {_e(fa['p90'])}</div></div>",
             f"<div><div class='k'>Days late (P50)</div><div class='v'>{late['days_late']['p50']}</div></div>",
             f"<div><div class='k'>Delay cost at P50*</div><div class='v'>${late['delay_cost_usd']['p50']:,.0f}</div></div>",
             f"</div><div class='src' style='margin-top:10px'>Forecast basis: {_e(fa['basis'])} &middot; confidence "
             f"{fa['confidence']}</div>{_sources(late.get('sources'))}</div>"]
    if best:
        parts.append(f"<div class='card banner'><div class='k'>Recommended (needs approval)</div><div class='v'>"
                     f"{_e(best['donor'])} from {_e(best['donor_site'])}: removes "
                     f"{best['timing']['days_of_delay_removed']} days ({best['timing']['days_removed_basis']}) &middot; ${best['value_usd']:,.0f}</div>"
                     f"<div>{_e(best['reason'])}.</div><div class='sub' style='margin-top:6px'>{_e(res.get('next_step'))}</div></div>")
    else:
        parts.append(f"<div class='card warn'><div class='v'>No safe donor found</div><div>{_e(res.get('next_step'))}</div></div>")
    parts.append("<h2>All donors checked</h2><table><tr><th>Donor</th><th>Twin Check</th><th>Recommendation</th>"
                 "<th>Reason</th><th>Arrival P50 / P90</th><th>Confidence</th></tr>")
    for o in res.get("options", []):
        t = o["timing"]["arrival_at_need_site"]
        look = " <span class='src'>(looks identical on headline ratings)</span>" if (
            o["twin_check"]["headline_match"] and o["recommendation"] == "BLOCKED") else ""
        parts.append(f"<tr><td><b>{_e(o['donor'])}</b><div class='src'>{_e(o['donor_site'])} &middot; "
                     f"{_e(o['donor_status'])}</div></td><td>{_badge(o['twin_check']['verdict'])}{look}</td>"
                     f"<td>{_badge(o['recommendation'])}</td><td>{_e(o['reason'])}</td>"
                     f"<td>{_e(t['p50'])} / {_e(t['p90'])}</td><td>{o['confidence']}</td></tr>")
    parts.append("</table><h2>Evidence for each donor</h2>")
    for o in res.get("options", []):
        parts.append(f"<details {'open' if o['recommendation'] in ('PROPOSE', 'BLOCKED') and o['twin_check']['headline_match'] else ''}>"
                     f"<summary>{_e(o['donor'])}: {_e(o['twin_check']['summary'])}</summary>"
                     f"{_checks_table(o['twin_check']['checks'])}</details>")
    parts.append("<footer>* Delay cost assumes the unit is on the critical path. Screening only: a licensed engineer of "
                 "record approves any substitution. GearShift proposes; it never orders, ships or emails anything."
                 f"<br>Round 2: {_e(res.get('round_2', ''))}</footer>")
    return f"<!DOCTYPE html><html><head><meta charset='utf-8'><title>GearShift report</title><style>{CSS}</style></head><body><main>{''.join(parts)}</main></body></html>"


def twin_html(res: dict) -> str:
    parts = [f"<h1>Twin Check: {_e(res['candidate']['label'])}</h1>",
             f"<div class='sub'>for {_e(res['slot']['label'])}</div>",
             f"<div class='card {'banner' if res['verdict'] == 'PASS' else 'warn'}'><div class='v'>{_badge(res['verdict'])} "
             f"confidence {res['confidence']}</div><div>{_e(res['summary'])}</div><div class='sub'>{_e(res['next_step'])}</div></div>",
             _checks_table(res["checks"]),
             f"<footer>{_e(res.get('disclaimer', ''))}</footer>"]
    return f"<!DOCTYPE html><html><head><meta charset='utf-8'><title>Twin Check</title><style>{CSS}</style></head><body><main>{''.join(parts)}</main></body></html>"
