"""screen_donors: Slip Radar -> Twin Check, for one late unit.

Lists every donor with spare time, checks whether it can safely stand in for the late unit's
slot, works out how much delay it removes, and whether the donor's own site stays covered if it
takes the late unit instead. It proposes; it never moves anything. A person approves.
(Round 2: the Rebalancer optimises across the whole portfolio and drafts the paperwork.)
"""
from __future__ import annotations

import time
from datetime import date, timedelta

from . import __version__, slip_radar, twin_check

HANDLING_DAYS = 2  # load-out time for a unit already sitting in a yard

ORDER = {"PROPOSE": 0, "PROPOSE_WITH_CONDITIONS": 1, "HOLD": 2, "NOT_WORTH_IT": 3, "BLOCKED": 4}


def _d(s):
    return date.fromisoformat(s) if s else None


def run(data_dir: str | None = None, late_unit_id: str | None = None, as_of: str | None = None,
        donor_min_spare_days: int = 60, use_llm: bool = True) -> dict:
    t0 = time.time()
    radar = slip_radar.run(data_dir, as_of, donor_min_spare_days)
    pf = slip_radar.load_portfolio(data_dir)
    base = str(pf["dir"])  # absolute folder for reading documents; the JSON shows a display path only
    day = _d(radar["as_of"])
    units = {u["unit_id"]: u for u in radar["units"]}
    if late_unit_id:
        if late_unit_id not in units:
            raise ValueError(f"unit {late_unit_id} not in the equipment register")
        late = units[late_unit_id]
    else:
        pick = radar["late_units"] or radar["at_risk_units"]
        if not pick:
            return {"tool": "screen_donors", "version": __version__, "summary": "No late or at-risk units.",
                    "options": [], "recommended": None, "approval_required": False, "actions_taken": []}
        late = units[pick[0]]
    base_out = {"tool": "screen_donors", "version": __version__, "as_of": radar["as_of"], "late_unit": late,
                "approval_required": True, "actions_taken": []}
    if not late.get("slot_spec"):
        return {**base_out, "options": [], "recommended": None, "needs_human": True,
                "summary": f"{late['unit_id']} has no spec section on file, so substitutes cannot be checked."}

    links = late["feeds"] if late["equipment_type"] == "transformer" else late["fed_by"]
    connected = [units[x]["datasheet"] for x in links if x in units and units[x].get("datasheet")]
    pf_lanes = pf["lanes"]
    late_cost = late["cost_of_delay_usd_per_day"]
    late_arr50 = _d(late["forecast_arrival"]["p50"])
    late_arr90 = _d(late["forecast_arrival"]["p90"])
    need = _d(late["need_on_site"])
    if late_arr50 is None or need is None:
        return {**base_out, "options": [], "recommended": None, "needs_human": True,
                "summary": f"{late['unit_id']} has no forecast or need date, so swaps cannot be valued."}
    late_ship90 = _d((late.get("ship") or {}).get("p90")) or late_arr90
    # late at P50 -> value the P50 delay removed; only at risk at P90 -> value the P90 delay risk removed
    basis = "P50" if late["days_late"]["p50"] > 0 else "P90"

    options = []
    donors = [units[x] for x in radar["donor_candidates"]
              if units[x]["equipment_type"] == late["equipment_type"] and x != late["unit_id"]]
    for dn in donors:
        tc = twin_check.run(dn["datasheet"], late["slot_spec"], connected, late["equipment_type"], base_dir=base,
                            candidate_label=dn["unit_id"], slot_label=f"{late['unit_id']}'s slot at {late['project_id']}",
                            use_llm=use_llm)
        # timing: when could the donor reach the late unit's site?
        if dn["status"] == "delivered":
            r50 = r90 = day + timedelta(days=HANDLING_DAYS)
        else:
            r50, r90 = _d(dn["ship"]["p50"]), _d(dn["ship"]["p90"])
        t_days, t_src = slip_radar.transit_days(pf_lanes, dn["location"], late["project_id"])
        a50, a90 = r50 + timedelta(days=t_days), r90 + timedelta(days=t_days)
        if basis == "P50":
            avoided = max(0, min((late_arr50 - a50).days, late["days_late"]["p50"]))
        else:
            avoided = max(0, min((late_arr90 - a90).days, late["days_late"]["p90"]))
        # donor's home site: does it stay covered if it takes the late unit instead?
        h_days, h_src = slip_radar.transit_days(pf_lanes, late["location"], dn["project_id"])
        home_arr90 = late_ship90 + timedelta(days=h_days)
        home_need = _d(dn["need_on_site"])
        shortfall = max(0, (home_arr90 - home_need).days)
        home_cost = dn["cost_of_delay_usd_per_day"]
        value = avoided * late_cost - shortfall * home_cost
        v = tc["verdict"]
        if v == "FAIL":
            rec, why = "BLOCKED", tc["blocking_issues"][0] if tc["blocking_issues"] else "fails Twin Check"
        elif v == "NEEDS_HUMAN":
            rec, why = "HOLD", tc["summary"]
        elif avoided == 0 or value <= 0:
            rec = "NOT_WORTH_IT"
            why = (f"moves the delay: {dn['unit_id']}'s own slot at {dn['project_id']} would then be "
                   f"{shortfall} days late at P90" if shortfall else "does not arrive earlier than the late unit")
        else:
            rec = "PROPOSE" if v == "PASS" else "PROPOSE_WITH_CONDITIONS"
            why = (f"arrives {a50.isoformat()} at P50 ({(need - a50).days} days before need) and removes "
                   f"{avoided} days of {'delay' if basis == 'P50' else 'P90 delay risk'}; {dn['project_id']} stays "
                   f"covered by taking {late['unit_id']} ({(home_need - home_arr90).days} days to spare at P90)")
        conf = min(tc["confidence"], late["forecast_arrival"]["confidence"], dn["forecast_arrival"]["confidence"])
        options.append({
            "donor": dn["unit_id"], "donor_site": dn["project_id"], "donor_status": dn["status"],
            "donor_location": dn["location"], "recommendation": rec, "reason": why,
            "value_usd": round(value) if rec.startswith("PROPOSE") else 0,
            "value_basis": f"{basis} days of delay removed x site cost of delay, minus any shortfall at the donor's site",
            "confidence": round(conf, 2),
            "twin_check": {"verdict": v, "confidence": tc["confidence"], "summary": tc["summary"],
                           "headline_match": tc["headline_match"], "blocking_issues": tc["blocking_issues"],
                           "checks": tc["checks"], "decision_owner": tc["decision_owner"]},
            "timing": {"arrival_at_need_site": {"p50": a50.isoformat(), "p90": a90.isoformat()},
                       "covers_need_date_at_p90": a90 <= need, "days_of_delay_removed": avoided,
                       "days_removed_basis": basis,
                       "transit_days": t_days, "transit_source": t_src or "assumed default"},
            "donor_home_site": {"needs_unit_by": dn["need_on_site"],
                                f"{late['unit_id']}_arrival_if_redirected_p90": home_arr90.isoformat(),
                                "shortfall_days_p90": shortfall, "transit_source": h_src or "assumed default"},
        })
    # proposals by value; among blocked donors, show the look-alikes (headline ratings match) first
    options.sort(key=lambda o: (ORDER[o["recommendation"]], -o["value_usd"], not o["twin_check"]["headline_match"]))
    best = next((o for o in options if o["recommendation"].startswith("PROPOSE")), None)
    return {**base_out, "options": options, "recommended": best["donor"] if best else None,
            "needs_human": True,
            "summary": _summary(late, options, best),
            "next_step": (f"A person approves the {best['donor']} swap: the engineer of record signs off the Twin Check, "
                          f"then procurement changes the ship-to on {best['donor']}'s PO and redirects {late['unit_id']} "
                          f"to {best['donor_site']}. GearShift has not changed anything."
                          if best else "No safe donor found: expedite with the vendor or source new equipment."),
            "round_2": "Rebalancer: optimise swaps across the whole portfolio (chains of swaps), draft the PO "
                       "changes and transfer notes, and re-plan as new slips arrive.",
            "run_stats": {"latency_ms": int((time.time() - t0) * 1000), "donors_checked": len(options)}}


def _summary(late, options, best) -> str:
    s = (f"{late['unit_id']} ({late['site']}) is forecast {late['days_late']['p50']} days late at P50 "
         f"(${late['delay_cost_usd']['p50']:,.0f} if it is on the critical path). Checked {len(options)} donor(s). ")
    if best:
        s += f"Best: {best['donor']} from {best['donor_site']}, which {best['reason']}. "
    blocked = [o for o in options if o["recommendation"] == "BLOCKED"]
    if blocked:
        s += "Blocked: " + "; ".join(f"{o['donor']} ({o['reason']})" for o in blocked) + ". "
    nw = [o for o in options if o["recommendation"] == "NOT_WORTH_IT"]
    if nw:
        s += "Not worth it: " + "; ".join(f"{o['donor']} ({o['reason']})" for o in nw) + ". "
    hold = [o for o in options if o["recommendation"] == "HOLD"]
    if hold:
        s += "On hold for missing data: " + ", ".join(o["donor"] for o in hold) + "."
    return s.strip()
