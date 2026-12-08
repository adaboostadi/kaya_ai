"""Command line: python -m gearshift <radar|twin|screen|demo|serve> ..."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import report, screen, slip_radar, twin_check


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="gearshift", description="Find long-lead equipment you already own.")
    ap.add_argument("--no-llm", action="store_true", help="regex extraction only (no API calls)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("radar", help="forecast every unit and list late units and donors")
    r.add_argument("--data", help="portfolio folder (default: bundled demo data)")
    r.add_argument("--as-of", help="YYYY-MM-DD")
    r.add_argument("--min-spare", type=int, default=60)

    t = sub.add_parser("twin", help="check one candidate against one slot")
    t.add_argument("--candidate", required=True, help="datasheet path (.txt/.md/.pdf)")
    t.add_argument("--spec", required=True, help="spec section path for the slot")
    t.add_argument("--connected", nargs="*", default=[], help="datasheets of equipment wired to the slot")
    t.add_argument("--type", choices=["transformer", "switchgear"])
    t.add_argument("--base", help="folder that relative paths are resolved from")
    t.add_argument("--html", help="also write an HTML report here")

    s = sub.add_parser("screen", help="radar + twin check every donor for one late unit")
    s.add_argument("--data")
    s.add_argument("--unit", help="late unit id (default: costliest late unit)")
    s.add_argument("--as-of")
    s.add_argument("--min-spare", type=int, default=60)
    s.add_argument("--html", help="also write an HTML report here")

    d = sub.add_parser("demo", help="screen the demo portfolio and write report.html")
    d.add_argument("--html", default="report.html")

    sub.add_parser("serve", help="start the MCP server (stdio)")

    a = ap.parse_args(argv)
    use_llm = not a.no_llm
    if a.cmd == "radar":
        out = slip_radar.run(a.data, a.as_of, a.min_spare)
    elif a.cmd == "twin":
        out = twin_check.run(a.candidate, a.spec, a.connected, a.type, base_dir=a.base, use_llm=use_llm)
        if a.html:
            Path(a.html).write_text(report.twin_html(out), encoding="utf-8")
    elif a.cmd in ("screen", "demo"):
        if a.cmd == "demo":
            out = screen.run(use_llm=use_llm)
        else:
            out = screen.run(a.data, a.unit, a.as_of, a.min_spare, use_llm=use_llm)
        html_path = a.html
        if html_path and out.get("late_unit"):
            Path(html_path).write_text(report.screen_html(out), encoding="utf-8")
            print(f"wrote {html_path}", file=sys.stderr)
    else:
        from .server import main as serve
        serve([])  # stdio; for HTTP run: python -m gearshift.server --http --port 8000
        return 0
    print(json.dumps(out, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
