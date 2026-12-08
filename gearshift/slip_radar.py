"""Slip Radar: across every project, which units will arrive late, and which units have spare time?

Forecasts are honest ranges (P50 / P90) built from each vendor's own history of promised vs
actual ship dates. Small samples fall back to the equipment type, and the output says so.
"""
from __future__ import annotations

import csv
import time
from datetime import date, datetime, timedelta
from pathlib import Path

from . import __version__

DEFAULT_TRANSIT_DAYS = 10
DEFAULT_DATA_DIR = Path(__file__).resolve().parent.parent / "data" / "portfolio_demo"
DEMO_AS_OF = "2026-12-08"
MIN_SAMPLE = 5


_DATE_FORMATS = ("%Y-%m-%d", "%Y/%m/%d", "%d-%b-%y", "%d-%b-%Y", "%d %b %Y", "%d-%B-%Y", "%d %B %Y", "%b %d, %Y")


def parse_date(s: str | None, where: str = "") -> date | None:
    """ISO dates plus common P6 / Excel exports (01-Mar-27, 01 Mar 2027, 2027/03/01).
    Slash dates like 03/01/2027 are refused: they mean different days in the US and India."""
    s = (s or "").strip()
    if not s:
        return None
    if len(s) >= 10 and s[4] == "-" and s[7] == "-":
        s = s[:10]  # drop a time part, e.g. 2027-03-01 00:00:00
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"cannot read date '{s}'{' in ' + where if where else ''}; please use YYYY-MM-DD")


_d = parse_date


def _money(s) -> float:
    s = str(s or "").replace("$", "").replace(",", "").replace("USD", "").strip()
    return float(s) if s else 0.0


def _key(h: str) -> str:
    return "_".join((h or "").replace("\ufeff", "").strip().lower().replace("-", " ").replace("/", " ").split())


def _read_csv(path: Path) -> list[dict]:
    """Reads Excel-style CSVs too: BOM, 'Project ID' style headers, stray spaces."""
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = [{_key(k): (v or "").strip() for k, v in r.items() if k is not None} for r in csv.DictReader(f)]
    for i, r in enumerate(rows, start=2):  # row 1 is the header
        r["_row"] = i
        r["_file"] = path.name
    return rows


def quantile(xs: list[float], q: float) -> float:
    s = sorted(xs)
    if not s:
        return 0.0
    pos = (len(s) - 1) * q
    lo = int(pos)
    hi = min(lo + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (pos - lo)


def display_path(p: Path) -> str:
    """Path for humans and JSON output: relative to the working folder when possible, never a machine path
    for the bundled demo data."""
    try:
        return str(Path(p).resolve().relative_to(Path.cwd().resolve()))
    except ValueError:
        return "bundled demo data (data/portfolio_demo)" if Path(p) == DEFAULT_DATA_DIR else str(p)


def load_portfolio(data_dir: str | Path | None) -> dict:
    d = Path(data_dir) if data_dir else DEFAULT_DATA_DIR
    if not d.is_dir():
        raise FileNotFoundError(f"data folder not found: {d}")
    need = ["projects.csv", "equipment_register.csv", "delivery_history.csv"]
    missing = [n for n in need if not (d / n).is_file()]
    if missing:
        raise FileNotFoundError(f"missing {', '.join(missing)} in {d} (see docs/DATA_FORMAT.md)")
    lanes = _read_csv(d / "lanes.csv") if (d / "lanes.csv").is_file() else []
    projects = _read_csv(d / "projects.csv")
    register = _read_csv(d / "equipment_register.csv")
    history = _read_csv(d / "delivery_history.csv")
    for name, rows, cols in (("projects.csv", projects, ["project_id", "cost_of_delay_usd_per_day"]),
                             ("equipment_register.csv", register, ["unit_id", "project_id", "equipment_type", "status",
                                                                   "need_on_site_date"]),
                             ("delivery_history.csv", history, ["vendor", "equipment_type", "promised_ship_date",
                                                                "actual_ship_date"])):
        if rows and any(c not in rows[0] for c in cols):
            raise ValueError(f"{name} is missing column(s): {', '.join(c for c in cols if c not in rows[0])} "
                             f"(see docs/DATA_FORMAT.md)")
    return {"dir": d, "projects": {p["project_id"]: p for p in projects}, "register": register,
            "history": history, "lanes": lanes}


def slip_model(history: list[dict], vendor: str, eq_type: str) -> dict:
    def slips(rows):
        out = []
        for r in rows:
            where = f"{r['_file']} row {r['_row']}"
            p, a = _d(r.get("promised_ship_date"), where), _d(r.get("actual_ship_date"), where)
            if p and a:
                out.append(((a - p).days, r["_row"]))
        return out
    tiers = [("this vendor, this equipment type", [r for r in history if r["vendor"] == vendor and r["equipment_type"] == eq_type]),
             ("all vendors, this equipment type", [r for r in history if r["equipment_type"] == eq_type]),
             ("all history", history)]
    for basis, rows in tiers:
        s = slips(rows)
        if len(s) >= MIN_SAMPLE:
            days = [x for x, _ in s]
            conf = 0.8 if (basis.startswith("this vendor") and len(s) >= 10) else 0.65 if basis.startswith("this vendor") else 0.5
            return {"basis": basis, "n": len(s), "p50_days": round(quantile(days, 0.5)),
                    "p90_days": round(quantile(days, 0.9)), "confidence": conf,
                    "source": {"doc": "delivery_history.csv", "rows": [r for _, r in s]}}
    return {"basis": "no usable history: promised date taken as-is", "n": 0, "p50_days": 0, "p90_days": 0,
            "confidence": 0.3, "source": None}


def transit_days(lanes: list[dict], location: str, project_id: str) -> tuple[int, dict | None]:
    for r in lanes:
        if r["location"].strip().lower() == (location or "").strip().lower() and r["project_id"] == project_id:
            return int(r["transit_days"]), {"doc": "lanes.csv", "row": r["_row"]}
    return DEFAULT_TRANSIT_DAYS, None


def forecast_unit(u: dict, pf: dict, as_of: date, donor_min_spare_days: int) -> dict:
    proj = pf["projects"].get(u["project_id"], {})
    where = f"equipment_register.csv row {u['_row']}"
    cost = _money(proj.get("cost_of_delay_usd_per_day"))
    status = (u.get("status") or "").strip().lower().replace(" ", "_")
    need = _d(u.get("need_on_site_date"), where)
    t_days, t_src = transit_days(pf["lanes"], u.get("location", ""), u["project_id"])
    assumptions = [] if t_src else [f"transit to {u['project_id']} assumed {DEFAULT_TRANSIT_DAYS} days (no lane on file)"]
    if not proj:
        assumptions.append(f"project {u['project_id']} not in projects.csv: cost of delay taken as 0")
    sources = [{"doc": "equipment_register.csv", "row": u["_row"]}]
    if proj:
        sources.append({"doc": "projects.csv", "row": proj["_row"]})
    if t_src:
        sources.append(t_src)
    ship = None
    shipped_on = _d(u.get("actual_ship_date"), where)
    promised = _d(u.get("promised_ship_date"), where)
    if status == "delivered":
        arr50 = arr90 = _d(u.get("delivered_date"), where)
        basis, conf = "delivered (actual date)", 0.99
        if arr50 is None:
            assumptions.append("marked delivered but no delivered date on file")
    elif status == "shipped" and (shipped_on or promised):
        if not shipped_on:
            assumptions.append("marked shipped but no actual ship date: promised ship date used")
        ship_day = shipped_on or promised
        ship = {"p50": ship_day.isoformat(), "p90": ship_day.isoformat()}
        arr50 = ship_day + timedelta(days=t_days)
        arr90 = arr50 + timedelta(days=max(2, round(0.3 * t_days)))
        basis, conf = "shipped (ship date + transit)", 0.9
    elif promised is None:
        arr50 = arr90 = None
        basis, conf = "no promised ship date on file: cannot forecast", 0.0
        assumptions.append("no promised ship date: ask the vendor for one")
    else:
        m = slip_model(pf["history"], u.get("vendor", ""), u.get("equipment_type", ""))
        s50 = promised + timedelta(days=m["p50_days"])
        s90 = promised + timedelta(days=m["p90_days"])
        if s50 < as_of:
            assumptions.append("promised ship date has passed without shipment; ship date moved to tomorrow")
            s50 = max(s50, as_of + timedelta(days=1))
            s90 = max(s90, s50)
        ship = {"p50": s50.isoformat(), "p90": s90.isoformat()}
        arr50, arr90 = s50 + timedelta(days=t_days), s90 + timedelta(days=t_days)
        basis = (f"promised ship {promised.isoformat()} + vendor slip P50 {m['p50_days']} d / P90 {m['p90_days']} d "
                 f"({m['basis']}, n={m['n']}) + {t_days} d transit")
        conf = m["confidence"]
        if m["source"]:
            sources.append(m["source"])
    f50 = (need - arr50).days if need and arr50 else None
    f90 = (need - arr90).days if need and arr90 else None
    if status == "delivered":
        risk = "IN_HAND"
    elif f50 is None:
        risk = "UNKNOWN"
    elif f50 < 0:
        risk = "LATE"
    elif f90 < 0:
        risk = "AT_RISK"
    else:
        risk = "ON_TRACK"
    late50, late90 = max(0, -(f50 or 0)), max(0, -(f90 or 0))
    spare = (need - max(as_of, arr90)).days if need and arr90 else None
    donor = bool(spare is not None and spare >= donor_min_spare_days and risk in ("IN_HAND", "ON_TRACK")
                 and (u.get("datasheet") or "").strip())
    return {
        "unit_id": u["unit_id"], "project_id": u["project_id"], "site": proj.get("name", u["project_id"]),
        "tag": u.get("tag"), "equipment_type": u.get("equipment_type"), "description": u.get("description"),
        "vendor": u.get("vendor"), "po_number": u.get("po_number"), "status": status,
        "location": u.get("location"), "need_on_site": need.isoformat() if need else None,
        "ship": ship,
        "forecast_arrival": {"p50": arr50.isoformat() if arr50 else None, "p90": arr90.isoformat() if arr90 else None,
                             "basis": basis, "confidence": conf},
        "float_days": {"p50": f50, "p90": f90}, "risk": risk,
        "days_late": {"p50": late50, "p90": late90},
        "delay_cost_usd": {"p50": round(late50 * cost), "p90": round(late90 * cost)},
        "cost_of_delay_usd_per_day": cost,
        "spare_days": spare, "donor_candidate": donor,
        "datasheet": (u.get("datasheet") or "").strip() or None, "slot_spec": (u.get("slot_spec") or "").strip() or None,
        "feeds": [x.strip() for x in (u.get("feeds") or "").split(";") if x.strip()],
        "fed_by": [x.strip() for x in (u.get("fed_by") or "").split(";") if x.strip()],
        "assumptions": assumptions, "sources": sources,
    }


def run(data_dir: str | None = None, as_of: str | None = None, donor_min_spare_days: int = 60) -> dict:
    t0 = time.time()
    pf = load_portfolio(data_dir)
    day = _d(as_of) if as_of else (_d(DEMO_AS_OF) if pf["dir"] == DEFAULT_DATA_DIR else date.today())
    units = [forecast_unit(u, pf, day, donor_min_spare_days) for u in pf["register"]]
    late = sorted([u for u in units if u["risk"] == "LATE"], key=lambda u: -u["delay_cost_usd"]["p50"])
    at_risk = sorted([u for u in units if u["risk"] == "AT_RISK"], key=lambda u: -u["delay_cost_usd"]["p90"])
    donors = sorted([u for u in units if u["donor_candidate"]], key=lambda u: -(u["spare_days"] or 0))
    cost50 = sum(u["delay_cost_usd"]["p50"] for u in late)
    summary = (f"{len(late)} unit(s) forecast late at P50 and {len(at_risk)} more at risk at P90, across "
               f"{len(pf['projects'])} projects. Delay cost at P50: ${cost50:,.0f} (if those units are on the critical path). "
               f"{len(donors)} unit(s) have at least {donor_min_spare_days} days of spare time and could be lent to another site.")
    top = late[0] if late else (at_risk[0] if at_risk else None)
    return {
        "tool": "slip_radar", "version": __version__, "as_of": day.isoformat(), "data_dir": display_path(pf["dir"]),
        "summary": summary,
        "late_units": [u["unit_id"] for u in late], "at_risk_units": [u["unit_id"] for u in at_risk],
        "donor_candidates": [u["unit_id"] for u in donors],
        "units": units,
        "next_step": (f"Run screen_donors for {top['unit_id']} to see which donors can safely stand in."
                      if top and donors else "Nothing to act on."),
        "notes": ["P50/P90 come from each vendor's promised-vs-actual ship history; sample size is shown per unit.",
                  "Delay cost = days late x the project's cost of delay per day, and assumes the unit is on the critical path."],
        "run_stats": {"latency_ms": int((time.time() - t0) * 1000), "llm_calls": 0},
    }
