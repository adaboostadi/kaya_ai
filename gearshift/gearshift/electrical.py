"""Deterministic electrical screening math. No AI here: every number can be re-derived by hand."""
from __future__ import annotations

import math

SQRT3 = math.sqrt(3.0)


def full_load_amps(kva: float, v_ll: float) -> float:
    """Three-phase full-load current: I = kVA * 1000 / (sqrt(3) * V_LL)."""
    return kva * 1000.0 / (SQRT3 * v_ll)


def infinite_bus_fault_amps(kva: float, v_ll: float, z_pct: float) -> float:
    """Worst-case bolted three-phase fault current at the transformer secondary,
    assuming an infinite utility source: I_sc = I_FL / (Z% / 100)."""
    return full_load_amps(kva, v_ll) / (z_pct / 100.0)


def min_impedance_for_rating(kva: float, v_ll: float, rating_ka: float) -> float:
    """Smallest transformer %Z that keeps infinite-bus fault current at or below rating_ka."""
    return full_load_amps(kva, v_ll) / (rating_ka * 1000.0) * 100.0


def fault_current_math(kva: float, v_ll: float, z_pct: float) -> str:
    fla = full_load_amps(kva, v_ll)
    isc = fla / (z_pct / 100.0)
    return (f"I_FL = {kva:,.0f} kVA x 1000 / (1.732 x {v_ll:,.0f} V) = {fla:,.0f} A; "
            f"I_SC = {fla:,.0f} A / ({z_pct:.3f}% / 100) = {isc / 1000:,.1f} kA (infinite bus)")
