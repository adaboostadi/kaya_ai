"""Independent re-derivation of every number GearShift reports, written WITHOUT GearShift's own helpers.

Different code paths on purpose: statistics.quantiles instead of our quantile(), math written out by hand,
dates recomputed from the CSVs. Any disagreement is printed and the script exits non-zero.
Run: python tests/independent_check.py
"""
import csv
import math
import os
import statistics
import sys
from datetime import date, timedelta
from pathlib import Path

os.environ["GEARSHIFT_NO_LLM"] = "1"
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from gearshift import screen, slip_radar, twin_check  # noqa: E402  (only to read the outputs we compare against)

AS_OF = date(2026, 12, 8)
problems: list[str] = []
checked = 0


def same(label, ours, theirs, tol=0.0):
    global checked
    checked += 1
    ok = (abs(ours - theirs) <= tol) if isinstance(ours, (int, float)) and isinstance(theirs, (int, float)) else ours == theirs
    if not ok:
        problems.append(f"{label}: GearShift={theirs!r} independent={ours!r}")


def rows(p):
    with open(p, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def pct(xs, q):
    """90th/50th percentile, linear interpolation between closest ranks (same definition as numpy's default)."""
    if q == 0.5:
        return statistics.median(xs)
    return statistics.quantiles(xs, n=10, method="inclusive")[8]


def check_portfolio(folder: Path):
    projects = {r["project_id"]: r for r in rows(folder / "projects.csv")}
    reg = rows(folder / "equipment_register.csv")
    hist = rows(folder / "delivery_history.csv")
    lanes = {(r["location"].lower(), r["project_id"]): int(r["transit_days"]) for r in rows(folder / "lanes.csv")}
    radar = {u["unit_id"]: u for u in slip_radar.run(str(folder), AS_OF.isoformat())["units"]}
    mine = {}
    for u in reg:
        uid = u["unit_id"]
        need = date.fromisoformat(u["need_on_site_date"])
        transit = lanes.get((u["location"].lower(), u["project_id"]), 10)
        if u["status"] == "delivered":
            a50 = a90 = date.fromisoformat(u["delivered_date"])
            s50 = s90 = None
        elif u["status"] == "shipped":
            s50 = s90 = date.fromisoformat(u["actual_ship_date"])
            a50 = s50 + timedelta(days=transit)
            a90 = a50 + timedelta(days=max(2, round(0.3 * transit)))
        else:
            slips = [(date.fromisoformat(h["actual_ship_date"]) - date.fromisoformat(h["promised_ship_date"])).days
                     for h in hist if h["vendor"] == u["vendor"] and h["equipment_type"] == u["equipment_type"]]
            if len(slips) < 5:
                slips = [(date.fromisoformat(h["actual_ship_date"]) - date.fromisoformat(h["promised_ship_date"])).days
                         for h in hist if h["equipment_type"] == u["equipment_type"]]
            p50, p90 = round(pct(slips, 0.5)), round(pct(slips, 0.9))
            promised = date.fromisoformat(u["promised_ship_date"])
            s50, s90 = promised + timedelta(days=p50), promised + timedelta(days=p90)
            a50, a90 = s50 + timedelta(days=transit), s90 + timedelta(days=transit)
        f50, f90 = (need - a50).days, (need - a90).days
        risk = "IN_HAND" if u["status"] == "delivered" else "LATE" if f50 < 0 else "AT_RISK" if f90 < 0 else "ON_TRACK"
        cost = float(projects[u["project_id"]]["cost_of_delay_usd_per_day"])
        spare = (need - max(AS_OF, a90)).days
        mine[uid] = dict(a50=a50, a90=a90, s50=s50, s90=s90, need=need, late50=max(0, -f50), cost=cost)
        r = radar[uid]
        same(f"{folder.name}/{uid} arrival P50", a50.isoformat(), r["forecast_arrival"]["p50"])
        same(f"{folder.name}/{uid} arrival P90", a90.isoformat(), r["forecast_arrival"]["p90"])
        same(f"{folder.name}/{uid} float P50", f50, r["float_days"]["p50"])
        same(f"{folder.name}/{uid} risk", risk, r["risk"])
        same(f"{folder.name}/{uid} delay cost P50", max(0, -f50) * cost, r["delay_cost_usd"]["p50"])
        same(f"{folder.name}/{uid} spare days", spare, r["spare_days"])
    return projects, reg, lanes, mine


def fla(kva, v):
    return kva * 1000 / (math.sqrt(3) * v)


def check_fault_currents():
    demo = ROOT / "data" / "portfolio_demo"
    held = ROOT / "data" / "portfolio_heldout"
    cases = [  # (base, candidate, spec, connected, kva, volts, z used, rating kA)
        (demo, "TX-B1", "specs/SITE-A_26-12-19_transformers.txt", "SWGR-A2", 2500, 480, 4.50, 65),       # tested Z
        (demo, "TX-B3", "specs/SITE-A_26-12-19_transformers.txt", "SWGR-A2", 2500, 480, 5.75 * 0.925, 65),  # nominal less 7.5 %
        (demo, "TX-A1", "specs/SITE-A_26-12-19_transformers.txt", "SWGR-A2", 2500, 480, 5.82, 65),
        (demo, "TX-B1", "specs/SITE-B_26-12-19_transformers.txt", "SWGR-B1", 2500, 480, 4.50, 85),
        (held, "SWGR-Y2", "specs/SITE-X_26-23-00_switchgear.txt", "TX-X1", 3000, 480, 5.75 * 0.925, 65),
        (held, "SWGR-Z1", "specs/SITE-X_26-23-00_switchgear.txt", "TX-X1", 3000, 480, 5.75 * 0.925, 100),
    ]
    for base, cand, spec, conn, kva, v, z, rating in cases:
        res = twin_check.run(f"datasheets/{cand}.txt", spec, [f"datasheets/{conn}.txt"], base_dir=str(base), use_llm=False)
        fc = next(c for c in res["checks"] if c["check"] == "system.fault_current")
        isc_ka = fla(kva, v) / (z / 100) / 1000
        shown = float(fc["actual"].split()[0]) if fc["layer"] == "system" and "kA" in fc["actual"] and cand.startswith("TX") \
            else float(fc["required"].split()[1])
        same(f"fault current {cand} -> {spec.split('/')[-1]}", round(isc_ka, 1), shown, tol=0.05)
        same(f"fault current verdict {cand} -> {spec.split('/')[-1]}", "PASS" if isc_ka <= rating else "FAIL", fc["status"])
        amp = next(c for c in res["checks"] if c["check"] == "system.ampacity")
        same(f"full-load amps {cand}", round(fla(kva, v)), int(amp["math"].split("=")[-1].replace("A", "").replace(",", "").strip()))


def check_swaps(folder, late_id):
    projects, reg, lanes, mine = check_portfolio(folder)
    out = screen.run(str(folder), late_id, AS_OF.isoformat(), use_llm=False)
    late = next(u for u in reg if u["unit_id"] == late_id)
    L = mine[late_id]
    for o in out["options"]:
        d = next(u for u in reg if u["unit_id"] == o["donor"])
        D = mine[o["donor"]]
        if d["status"] == "delivered":
            r50 = r90 = AS_OF + timedelta(days=2)
        else:
            r50, r90 = D["s50"], D["s90"]
        t = lanes.get((d["location"].lower(), late["project_id"]), 10)
        a50, a90 = r50 + timedelta(days=t), r90 + timedelta(days=t)
        removed = max(0, min((L["a50"] - a50).days, L["late50"]))
        h = lanes.get((late["location"].lower(), d["project_id"]), 10)
        home90 = (L["s90"] or L["a90"]) + timedelta(days=h)
        short = max(0, (home90 - D["need"]).days)
        same(f"swap {o['donor']} arrival P50", a50.isoformat(), o["timing"]["arrival_at_need_site"]["p50"])
        same(f"swap {o['donor']} arrival P90", a90.isoformat(), o["timing"]["arrival_at_need_site"]["p90"])
        same(f"swap {o['donor']} days removed", removed, o["timing"]["days_of_delay_removed"])
        same(f"swap {o['donor']} home shortfall", short, o["donor_home_site"]["shortfall_days_p90"])
        if o["recommendation"].startswith("PROPOSE"):
            same(f"swap {o['donor']} value", removed * L["cost"] - short * D["cost"], o["value_usd"])


check_fault_currents()
check_swaps(ROOT / "data" / "portfolio_demo", "TX-A2")
check_swaps(ROOT / "data" / "portfolio_heldout", "SWGR-X1")
print(f"{checked} values re-derived independently; {len(problems)} disagreement(s)")
for p in problems:
    print("  MISMATCH", p)
sys.exit(1 if problems else 0)
