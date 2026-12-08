"""Twin Check: can this unit safely stand in for that slot?

Two layers of checks, each citing the document lines it used:
  1. Spec compliance  - every requirement in the slot's spec section vs the candidate's datasheet.
  2. System fit       - how the candidate behaves *in the receiving system*: available fault current
                        against the connected equipment's short-circuit rating, ampacity, voltage.
A unit can pass its own site's spec and still be unsafe somewhere else. Layer 2 catches that.
"""
from __future__ import annotations

import time

from . import __version__, llm
from . import electrical as el
from .docs import Doc, load_doc
from .extract import (FIELDS, TYPE_FIELDS, Found, Requirement, design_basis, detect_type, extract_fields,
                      extract_requirements, fmt_value)

BORDERLINE = 0.03  # within 3% of a limit -> lower confidence and say so
HEADLINE_FIELDS = {"transformer": ["kva", "primary_v", "secondary_v", "impedance_pct"],
                   "switchgear": ["voltage_v", "main_bus_a", "sccr_ka"]}


def _chk(check_id: str, layer: str, title: str, status: str, severity: str, confidence: float, *,
         required=None, actual=None, math: str | None = None, sources=None, note: str | None = None) -> dict:
    return {"check": check_id, "layer": layer, "title": title, "status": status, "severity": severity,
            "required": required, "actual": actual, "math": math, "note": note,
            "confidence": round(confidence, 2), "sources": [s for s in (sources or []) if s]}


def _fmt(v, unit: str) -> str:
    return fmt_value(v, unit)


def _compare(req: Requirement, f: Found | None):
    """-> (status, confidence, note)"""
    fd = FIELDS[req.field]
    if f is None:
        return "UNKNOWN", 0.5, "not stated in the candidate's document"
    a = f.value
    conf = min(req.confidence, f.confidence)
    if req.op == "required":
        if a is True:
            return "PASS", conf, None
        return "FAIL", conf, "spec requires it; candidate document says it is not provided"
    if req.op == "in":
        ok = a in req.value
        return ("PASS" if ok else "FAIL"), conf, None
    a = float(a)
    limit = float(req.value)
    if req.op == "eq":
        tol = 0.01 if fd.kind == "voltage" else 0.005
        ok = abs(a - limit) <= tol * abs(limit)
        return ("PASS" if ok else "FAIL"), conf, None
    if req.op == "range":
        ok = req.lo - 1e-9 <= a <= req.hi + 1e-9
        edge = min(abs(a - req.lo) / req.lo, abs(a - req.hi) / req.hi)
    elif req.op == "ge":
        ok = a >= limit - 1e-9
        edge = abs(a - limit) / limit if limit else 1
    else:  # le
        ok = a <= limit + 1e-9
        edge = abs(a - limit) / limit if limit else 1
    note = None
    if 0 < edge < BORDERLINE:
        conf *= 0.85
        note = "within 3% of the limit"
    return ("PASS" if ok else "FAIL"), conf, note


def _connected(docs: list[Doc], want: str, stats, use_llm) -> tuple[Doc | None, dict[str, Found]]:
    """First connected document that looks like `want` (switchgear / transformer) and its fields."""
    for d in docs:
        t = detect_type(d.text) or want
        if t != want:
            continue
        fields, _ = extract_fields(d, want, stats, use_llm)
        return d, fields
    return None, {}


DEFAULT_TOL = {"liquid": 7.5, "dry": 10.0}  # ANSI/IEEE liquid-filled +/-7.5 %; UL-listed dry-type +/-10 %


def _z_used(z: Found, tol_pct: float | None, basis: dict, fluid: str | None = None):
    """Impedance to use for maximum fault current, with the reason. Always the conservative end."""
    if z.flags.get("basis") == "tested":
        return z.value, "tested impedance from the transformer's own document", False
    if basis.get("use_min_impedance") and tol_pct:
        return (z.value * (1 - tol_pct / 100),
                f"nominal {z.value}% less the {tol_pct:g}% tolerance, as the spec's design basis requires", False)
    if tol_pct:
        return z.value * (1 - tol_pct / 100), f"nominal {z.value}% less the {tol_pct:g}% tolerance (worst case)", False
    tol = DEFAULT_TOL["dry" if fluid == "dry" else "liquid"]
    return (z.value * (1 - tol / 100),
            f"nominal {z.value}% less a default {tol:g}% tolerance (no tolerance stated; "
            f"{'UL dry-type' if fluid == 'dry' else 'ANSI/IEEE liquid-filled'} convention)", True)


def run(candidate_datasheet: str, slot_spec: str, connected_datasheets: list[str] | None = None,
        equipment_type: str | None = None, base_dir: str | None = None, candidate_label: str | None = None,
        slot_label: str | None = None, use_llm: bool = True) -> dict:
    t0 = time.time()
    stats = llm.LLMStats()
    cand = load_doc(candidate_datasheet, base_dir)
    spec = load_doc(slot_spec, base_dir)
    conn_docs = [load_doc(c, base_dir) for c in (connected_datasheets or []) if c]
    cand_type, spec_type = detect_type(cand.text), detect_type(spec.text)
    eq_type = (equipment_type or cand_type or spec_type or "").lower()
    cand_name = candidate_label or cand.doc_id.rsplit(".", 1)[0]
    slot_name = slot_label or f"the slot specified in {spec.doc_id.rsplit('.', 1)[0]}"
    if not equipment_type and cand_type and spec_type and cand_type != spec_type:
        return {"tool": "twin_check", "version": __version__, "verdict": "NEEDS_HUMAN", "confidence": 0.0,
                "needs_human": True, "checks": [],
                "summary": f"{cand_name} looks like a {cand_type} but the slot's spec covers a {spec_type}. "
                           "Check the inputs, or pass equipment_type if this is intended.",
                "next_step": "Confirm which documents belong together.",
                "run_stats": {"latency_ms": int((time.time() - t0) * 1000)}}
    if eq_type not in TYPE_FIELDS:
        return {"tool": "twin_check", "version": __version__, "verdict": "NEEDS_HUMAN", "confidence": 0.0,
                "needs_human": True, "summary": f"Equipment type '{eq_type or 'unknown'}' is not supported yet "
                f"(supported: {', '.join(TYPE_FIELDS)}). A person must review this substitution.",
                "checks": [], "run_stats": {"latency_ms": int((time.time() - t0) * 1000)}}

    found, rejected = extract_fields(cand, eq_type, stats, use_llm)
    reqs = extract_requirements(spec, eq_type, stats, use_llm)
    basis = design_basis(spec)
    checks: list[dict] = []

    # ---- layer 1: spec compliance
    tol_pct = None
    for r in reqs:
        if r.op == "required" and r.value is False:
            continue  # spec says not required: nothing to check
        if r.field == "impedance_pct" and r.tolerance_pct:
            tol_pct = r.tolerance_pct
        f = found.get(r.field)
        status, conf, note = _compare(r, f)
        sev = FIELDS[r.field].severity
        if status == "FAIL" and r.advisory:
            sev, note = "minor", "the spec allows the manufacturer's standard; the engineer of record should confirm"
        if status == "FAIL" and sev == "minor":
            status = "DEVIATION"
        if r.note and not note:
            note = r.note
        checks.append(_chk(f"spec.{r.field}", "spec", FIELDS[r.field].label, status, sev, conf,
                           required=r.text(), actual=_fmt(f.value, f.unit) if f else None,
                           sources=[r.source, f.source if f else None], note=note))
    tol_pct = tol_pct or basis.get("tolerance_pct")

    # ---- layer 2: system fit in the receiving slot
    system_run = False
    if eq_type == "transformer":
        gear_doc, gear = _connected(conn_docs, "switchgear", stats, use_llm)
        if gear_doc is not None:
            system_run = True
            checks += _transformer_into_gear(found, gear, gear_doc, tol_pct, basis, cand_name)
    else:
        xf_doc, xf = _connected(conn_docs, "transformer", stats, use_llm)
        if xf_doc is not None:
            system_run = True
            checks += _gear_under_transformer(found, xf, xf_doc, tol_pct, basis, cand_name)

    # ---- verdict
    fails = [c for c in checks if c["status"] == "FAIL"]
    devs = [c for c in checks if c["status"] == "DEVIATION"]
    unk_hi = [c for c in checks if c["status"] == "UNKNOWN" and c["severity"] in ("critical", "major")]
    unk_lo = [c for c in checks if c["status"] == "UNKNOWN" and c["severity"] == "minor"]
    confs = [c["confidence"] for c in checks] or [0.5]
    if fails:
        verdict, conf = "FAIL", max(c["confidence"] for c in fails)
    elif unk_hi:
        verdict, conf = "NEEDS_HUMAN", min(0.5, min(confs))
    elif devs or unk_lo:
        verdict, conf = "CONDITIONAL", min(confs) * 0.9
    else:
        verdict, conf = "PASS", min(confs) * (1.0 if system_run else 0.85)
    if not reqs:
        verdict, conf = "NEEDS_HUMAN", 0.3
    stated = {r.field for r in reqs}
    spec_gaps = [FIELDS[f].label for f in HEADLINE_FIELDS[eq_type] if f not in stated]
    if spec_gaps and verdict in ("PASS", "CONDITIONAL"):
        conf *= 0.9

    rank = {"critical": 0, "major": 1, "minor": 2}
    blocking = sorted(fails, key=lambda c: (rank[c["severity"]], c["layer"] != "system"))
    headline = _headline(eq_type, reqs, found)
    summary = _summary(verdict, cand_name, slot_name, blocking, devs, unk_hi, checks, headline, system_run)
    if spec_gaps:
        summary += f" The spec does not state {', '.join(spec_gaps)}, so those were not compared."
    return {
        "tool": "twin_check", "version": __version__,
        "candidate": {"label": cand_name, "doc": cand.doc_id, "equipment_type": eq_type,
                      "fields": {k: v.as_dict() for k, v in found.items()}, "document_note": cand.note},
        "slot": {"label": slot_name, "spec": spec.doc_id, "requirements": [r.as_dict() for r in reqs],
                 "design_basis": basis, "connected_documents": [d.doc_id for d in conn_docs]},
        "verdict": verdict,
        "confidence": round(conf, 2),
        "needs_human": verdict in ("NEEDS_HUMAN", "CONDITIONAL") or conf < 0.7,
        "decision_owner": "Engineer of record" if verdict in ("CONDITIONAL", "NEEDS_HUMAN") or
                          any(c["layer"] == "system" for c in fails) else "Procurement lead",
        "headline_match": headline,
        "system_checks_run": system_run,
        "spec_gaps": spec_gaps,
        "summary": summary,
        "blocking_issues": [_issue(c) for c in blocking],
        "checks": checks,
        "next_step": _next_step(verdict, blocking, unk_hi, system_run),
        "rejected_llm_values": rejected,
        "run_stats": {"latency_ms": int((time.time() - t0) * 1000), "extractor": "regex" + ("+llm" if stats.calls else ""),
                      **stats.as_dict()},
        "disclaimer": "Screening only. A licensed engineer of record must approve any substitution.",
    }


def _transformer_into_gear(x: dict[str, Found], gear: dict[str, Found], gear_doc: Doc, tol_pct, basis, name) -> list[dict]:
    out = []
    kva, sec, z = x.get("kva"), x.get("secondary_v"), x.get("impedance_pct")
    sccr, bus, gv = gear.get("sccr_ka"), gear.get("main_bus_a"), gear.get("voltage_v")
    gname = gear_doc.doc_id.rsplit(".", 1)[0]
    if sec and gv:
        ok = gv.value >= sec.value - 1e-9
        out.append(_chk("system.voltage", "system", f"Voltage into {gname}", "PASS" if ok else "FAIL", "critical",
                        min(sec.confidence, gv.confidence), required=f"<= {_fmt(gv.value, 'V')} ({gname} rating)",
                        actual=_fmt(sec.value, "V"), sources=[sec.source, gv.source]))
    if kva and sec and z and sccr:
        fl = x.get("fluid")
        z_used, why, assumed = _z_used(z, tol_pct, basis, fl.value if fl else None)
        isc = el.infinite_bus_fault_amps(kva.value, sec.value, z_used)
        limit = sccr.value * 1000
        ok = isc <= limit
        conf = min(kva.confidence, sec.confidence, z.confidence, sccr.confidence)
        edge = abs(isc - limit) / limit
        if edge < BORDERLINE:
            conf *= 0.85
        if assumed:
            conf *= 0.9
        z_need = el.min_impedance_for_rating(kva.value, sec.value, sccr.value)
        note = (f"{name} would put {isc / 1000:.1f} kA into {gname}, which is rated {sccr.value:g} kA. "
                if not ok else f"{isc / 1000:.1f} kA available vs {sccr.value:g} kA rating ({(1 - isc / limit) * 100:.0f}% margin). ")
        note += f"Impedance used: {why}. Minimum impedance that keeps this within rating: {z_need:.2f}%"
        if z.flags.get("basis") != "tested" and tol_pct:
            note += f" (as a nominal value before the {tol_pct:g}% tolerance: {z_need / (1 - tol_pct / 100):.2f}%)"
        note += "."
        out.append(_chk("system.fault_current", "system", f"Available fault current at {gname}",
                        "PASS" if ok else "FAIL", "critical", conf,
                        required=f"<= {sccr.value:g} kA ({gname} short-circuit rating)",
                        actual=f"{isc / 1000:.1f} kA", math=el.fault_current_math(kva.value, sec.value, z_used),
                        note=note, sources=[kva.source, sec.source, z.source, sccr.source, *basis.get("sources", [])]))
    else:
        missing = [n for n, v in (("candidate kVA", kva), ("candidate secondary voltage", sec),
                                  ("candidate impedance", z), (f"{gname} short-circuit rating", sccr)) if v is None]
        out.append(_chk("system.fault_current", "system", f"Available fault current at {gname}", "UNKNOWN",
                        "critical", 0.4, note="cannot compute; missing " + ", ".join(missing)))
    if kva and sec and bus:
        fla = el.full_load_amps(kva.value, sec.value)
        ok = fla <= bus.value
        out.append(_chk("system.ampacity", "system", f"Full-load current vs {gname} main bus",
                        "PASS" if ok else "FAIL", "critical", min(kva.confidence, sec.confidence, bus.confidence),
                        required=f"<= {bus.value:,.0f} A", actual=f"{fla:,.0f} A",
                        math=f"I_FL = {kva.value:,.0f} kVA x 1000 / (1.732 x {sec.value:,.0f} V) = {fla:,.0f} A",
                        sources=[kva.source, sec.source, bus.source]))
    return out


def _gear_under_transformer(g: dict[str, Found], xf: dict[str, Found], xf_doc: Doc, tol_pct, basis, name) -> list[dict]:
    out = []
    kva, sec, z = xf.get("kva"), xf.get("secondary_v"), xf.get("impedance_pct")
    sccr, bus, gv = g.get("sccr_ka"), g.get("main_bus_a"), g.get("voltage_v")
    xname = xf_doc.doc_id.rsplit(".", 1)[0]
    if sec and gv:
        ok = gv.value >= sec.value - 1e-9
        out.append(_chk("system.voltage", "system", f"Rating vs {xname} secondary", "PASS" if ok else "FAIL",
                        "critical", min(sec.confidence, gv.confidence), required=f">= {_fmt(sec.value, 'V')}",
                        actual=_fmt(gv.value, "V"), sources=[gv.source, sec.source]))
    if kva and sec and z and sccr:
        fl = xf.get("fluid")
        z_used, why, assumed = _z_used(z, tol_pct, basis, fl.value if fl else None)
        isc = el.infinite_bus_fault_amps(kva.value, sec.value, z_used)
        limit = sccr.value * 1000
        ok = isc <= limit
        conf = min(kva.confidence, sec.confidence, z.confidence, sccr.confidence)
        if abs(isc - limit) / limit < BORDERLINE:
            conf *= 0.85
        if assumed:
            conf *= 0.9
        note = (f"{xname} can deliver {isc / 1000:.1f} kA; {name} is rated {sccr.value:g} kA. " if not ok else
                f"{isc / 1000:.1f} kA available vs {sccr.value:g} kA rating ({(1 - isc / limit) * 100:.0f}% margin). ")
        note += f"Impedance used: {why}."
        out.append(_chk("system.fault_current", "system", f"Short-circuit rating vs fault current from {xname}",
                        "PASS" if ok else "FAIL", "critical", conf, required=f">= {isc / 1000:.1f} kA",
                        actual=f"{sccr.value:g} kA", math=el.fault_current_math(kva.value, sec.value, z_used),
                        note=note, sources=[sccr.source, kva.source, sec.source, z.source, *basis.get("sources", [])]))
    else:
        missing = [n for n, v in ((f"{xname} kVA", kva), (f"{xname} secondary voltage", sec),
                                  (f"{xname} impedance", z), ("candidate short-circuit rating", sccr)) if v is None]
        out.append(_chk("system.fault_current", "system", f"Short-circuit rating vs fault current from {xname}",
                        "UNKNOWN", "critical", 0.4, note="cannot compute; missing " + ", ".join(missing),
                        sources=[s.source for s in (kva, sec, z) if s]))
    if kva and sec and bus:
        fla = el.full_load_amps(kva.value, sec.value)
        ok = bus.value >= fla
        out.append(_chk("system.ampacity", "system", f"Main bus vs {xname} full-load current", "PASS" if ok else "FAIL",
                        "critical", min(kva.confidence, sec.confidence, bus.confidence),
                        required=f">= {fla:,.0f} A", actual=f"{bus.value:,.0f} A",
                        math=f"I_FL = {kva.value:,.0f} kVA x 1000 / (1.732 x {sec.value:,.0f} V) = {fla:,.0f} A",
                        sources=[bus.source, kva.source, sec.source]))
    return out


def _issue(c: dict) -> str:
    if c["required"] == "must be provided":
        return f"{c['title']}: {c['actual'] or 'not stated'} (the spec requires it)"
    return f"{c['title']}: found {c['actual']}, required {c['required']}"


def _headline(eq_type: str, reqs: list[Requirement], found: dict[str, Found]) -> bool | None:
    keys = ["kva", "primary_v", "secondary_v"] if eq_type == "transformer" else ["voltage_v", "main_bus_a"]
    rmap = {r.field: r for r in reqs}
    results = []
    for k in keys:
        r, f = rmap.get(k), found.get(k)
        if r is None or f is None:
            continue
        results.append(_compare(r, f)[0] == "PASS")
    return all(results) if results else None


def _summary(verdict, cand, slot, blocking, devs, unk_hi, checks, headline, system_run) -> str:
    n_pass = sum(c["status"] == "PASS" for c in checks)
    if verdict == "FAIL":
        worst = blocking[0]
        s = f"{cand} cannot stand in for {slot}: {len(blocking)} blocking issue(s). Worst: {_issue(worst)}."
        if headline:
            s += " It matches on the headline ratings, so it looks like a twin, but it is not."
        return s
    if verdict == "NEEDS_HUMAN":
        return (f"{cand} for {slot}: cannot decide. Missing: " + ", ".join(c["title"] for c in unk_hi) +
                ". A person must get the data or review it.")
    if verdict == "CONDITIONAL":
        return (f"{cand} fits {slot} on all safety checks, with {len(devs)} minor deviation(s) the engineer of "
                f"record must accept: " + ", ".join(c["title"] for c in devs) + ".")
    s = f"{cand} can stand in for {slot}: {n_pass} of {len(checks)} checks pass."
    if not system_run:
        s += (" System fit was NOT checked; pass the connected switchgear/transformer datasheet to check fault "
              "current and ampacity.")
    return s


def _next_step(verdict, blocking, unk_hi, system_run) -> str:
    if verdict == "FAIL":
        if any(c["check"] == "system.fault_current" for c in blocking):
            return ("Do not use this unit here. Pick a donor whose impedance meets the minimum shown, or ask the "
                    "engineer of record about higher-rated switchgear or current-limiting protection.")
        return "Do not use this unit here. Fix or replace the failing items, or choose another donor."
    if verdict == "NEEDS_HUMAN":
        return "Ask the vendor for the missing data (" + ", ".join(c["title"] for c in unk_hi) + ") or have an engineer review."
    if verdict == "CONDITIONAL":
        return "Send the deviation list to the engineer of record for acceptance before any swap."
    if not system_run:
        return "Run again with the connected equipment's datasheet so system fit is checked."
    return "Screening passed. The engineer of record signs off before any swap; no action has been taken."
