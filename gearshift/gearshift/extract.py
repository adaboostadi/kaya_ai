"""Read ratings out of datasheets and requirements out of specs, with a citation for every value.

Two stages:
  1. Regex finders (deterministic, free, offline). They read every line and keep the best match.
  2. Optional LLM pass for fields the regex could not find. The LLM only *locates* the line and
     quote; code checks the quote is really in the document and parses the value itself.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from . import llm
from .docs import Doc, Line, find_quote

NUM = r"(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)"
NUMNC = r"(?:\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)"
PRIMARY_KW = r"\bprimary\b|\bHV\b|high[- ]voltage|\bH\.V\."
SECONDARY_KW = r"\bsecondary\b|\bLV\b|low[- ]voltage|\bL\.V\."
DESIGN_BASIS_LINE = r"fault current|design basis|infinite[- ]bus"


def _num(s: str) -> float:
    return float(s.replace(",", ""))


def fmt_value(v, unit: str = "") -> str:
    """Human-readable value: 13800 V -> 13.8 kV, True -> provided."""
    if isinstance(v, bool):
        return "provided" if v else "not provided"
    if isinstance(v, list):
        return " or ".join(str(x).replace("_", " ") for x in v)
    if isinstance(v, str):
        return v.replace("_", " ")
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    if unit == "V" and v >= 1000:
        return f"{v / 1000:g} kV"
    if unit == "%":
        return f"{round(v, 3):g}%"
    if isinstance(v, float):
        v = round(v, 2)
    if isinstance(v, (int, float)) and abs(v) >= 1000 and unit not in ("V",):
        return f"{v:,} {unit}".strip()
    return f"{v} {unit}".strip()


def _has(pat: str, text: str) -> bool:
    return re.search(pat, text, re.I) is not None


@dataclass
class FieldDef:
    name: str
    label: str
    kind: str        # number | voltage | enum | bool
    unit: str
    severity: str    # what a mismatch means: critical | major | minor
    hint: str


FIELDS: dict[str, FieldDef] = {f.name: f for f in [
    FieldDef("kva", "Rated power", "number", "kVA", "major", "transformer kVA rating"),
    FieldDef("primary_v", "Primary voltage", "voltage", "V", "critical", "high-voltage / primary winding voltage"),
    FieldDef("secondary_v", "Secondary voltage", "voltage", "V", "critical", "low-voltage / secondary voltage, line-to-line"),
    FieldDef("impedance_pct", "Percent impedance", "number", "%", "major", "transformer impedance %Z (note if tested or nominal)"),
    FieldDef("bil_kv", "Primary BIL", "number", "kV", "critical", "basic impulse level of the primary winding"),
    FieldDef("fluid", "Insulating fluid", "enum", "", "major", "natural ester (FR3), mineral oil, silicone, or dry-type"),
    FieldDef("winding", "Winding material", "enum", "", "minor", "copper or aluminum windings"),
    FieldDef("voltage_v", "Rated voltage", "voltage", "V", "critical", "switchgear rated / system voltage"),
    FieldDef("main_bus_a", "Main bus rating", "number", "A", "critical", "main bus ampacity"),
    FieldDef("sccr_ka", "Short-circuit rating", "number", "kA", "critical", "short-circuit current rating / withstand / interrupting rating in kA"),
    FieldDef("seismic", "Seismic certification", "bool", "", "major", "whether the unit is seismically certified"),
    FieldDef("width_in", "Width", "number", "in", "major", "overall width"),
    FieldDef("depth_in", "Depth", "number", "in", "major", "overall depth"),
    FieldDef("height_in", "Height", "number", "in", "major", "overall height"),
    FieldDef("weight_lb", "Shipping weight", "number", "lb", "major", "shipping or total weight"),
]}

TYPE_FIELDS: dict[str, list[str]] = {
    "transformer": ["kva", "primary_v", "secondary_v", "impedance_pct", "bil_kv", "fluid", "winding", "seismic",
                    "width_in", "depth_in", "height_in", "weight_lb"],
    "switchgear": ["voltage_v", "main_bus_a", "sccr_ka", "seismic", "width_in", "depth_in", "height_in", "weight_lb"],
}
DIM_FIELDS = ("width_in", "depth_in", "height_in")


def detect_type(text: str) -> str | None:
    """Score transformer vs switchgear signals; the first three lines (title) count extra.
    A transformer datasheet that merely mentions the switchgear it feeds stays a transformer."""
    t = text.lower()
    head = "\n".join(t.splitlines()[:3])

    def score(pats):
        return sum(len(re.findall(p, t)) + 3 * len(re.findall(p, head)) for p in pats)
    xf = score([r"transformer", r"\bkva\b", r"impedance", r"\bbil\b", r"winding"])
    sw = score([r"switchgear", r"switchboard", r"main bus", r"\bsccr\b", r"short[- ]?circuit", r"breaker"])
    if xf > sw:
        return "transformer"
    if sw > xf:
        return "switchgear"
    return None


# ---------------------------------------------------------------- value finders (one line in, candidates out)
# each finder returns a list of (value, matched_text, priority, flags)

_WYE = re.compile(r"(\d{1,3}(?:,\d{3})+|\d{3,6}(?:\.\d+)?)\s*(?:Grd\.?\s*)?Y\s*/\s*(\d{1,3}(?:,\d{3})+|\d{2,5})", re.I)
_VOLT = re.compile(NUM + r"\s*(kV|V)(?:AC)?\b", re.I)
# "13800 Delta", "12,470 Delta", "12470D": no unit written, value in volts
_CONN = re.compile(r"(\d{1,3}(?:,\d{3})+|\d{3,6})\s*(?:Delta|Δ|Wye|GrdY|Grd\.?\s*Y|D(?![A-Za-z]))", re.I)
_VOLT_LABEL = r"voltage|\bHV\b|\bLV\b|\bprimary\b|\bsecondary\b"
_SEG_SPLIT = re.compile(r"([;|]|,(?!\d{3}(?!\d)))")  # commas inside numbers like 12,470 are not separators


def _bil_related(seg: str, m) -> bool:
    """A value is an insulation level, not a system voltage, if BIL/impulse is named before it in the same
    segment ('BIL: 95 kV') or right after it ('95 kV BIL')."""
    return bool(re.search(r"\bBIL\b|impulse", seg[:m.start()], re.I) or
                re.match(r"\s*(?:BIL\b|impulse)", seg[m.end():], re.I))


def _free(m, spans) -> bool:
    """True if match m does not overlap a span already read."""
    return not any(a <= m.start() < b or m.start() <= a < m.end() for a, b in spans)


def voltages(text: str) -> list[tuple[float, str]]:
    """All voltages on a line, in order, ignoring BIL / impulse values. 480Y/277 -> 480 (line-to-line).
    Unit-less values are read only in forms datasheets use for volts: '13800 Delta', 'Primary Voltage 13800'."""
    found: list[tuple[int, float, str]] = []
    offset = 0
    for seg in _SEG_SPLIT.split(text):
        if seg in (",", ";", "|"):
            offset += len(seg)
            continue
        spans: list[tuple[int, int]] = []  # every match, BIL ones included, so they are not read twice
        for m in _WYE.finditer(seg):
            spans.append((m.start(), m.end()))
            if not _bil_related(seg, m):
                found.append((offset + m.start(), _num(m.group(1)), m.group(0)))
        for m in _VOLT.finditer(seg):
            if _free(m, spans):
                spans.append((m.start(), m.end()))
                if not _bil_related(seg, m):
                    v = _num(m.group(1)) * (1000.0 if m.group(2).lower() == "kv" else 1.0)
                    found.append((offset + m.start(), v, m.group(0)))
        for m in _CONN.finditer(seg):
            if _free(m, spans) and _num(m.group(1)) >= 120:
                spans.append((m.start(), m.end()))
                if not _bil_related(seg, m):
                    found.append((offset + m.start(), _num(m.group(1)), m.group(0)))
        if not spans and _has(_VOLT_LABEL, seg) and not _has(r"\bBIL\b|impulse", seg):
            m = re.search(r"(\d{1,3}(?:,\d{3})+|\d{3,6})\s*$", seg)  # "Primary Voltage 13800" at line end
            if m and _num(m.group(1)) >= 120:
                found.append((offset + m.start(), _num(m.group(1)), m.group(0)))
        offset += len(seg)
    found.sort(key=lambda x: x[0])
    return [(v, s) for _, v, s in found]


def _enumerated(t: str, unit: str, ranges: bool = True, slash: bool = True) -> bool:
    """A list or range of values before a unit (catalog / selection table): '75, 150, 300 kVA', '65 to 100 kA',
    '12 / 17.5 / 24 kV', '400/630 A'. Such a line does not describe one unit, so no value is read from it.
    (kVA passes slash=False: '2500/2800 kVA' is one unit's dual cooling rating.)"""
    sep = r"\s*(?:" + unit + r")?\s*(?:,|;|\bor\b|\band\b)\s*"
    if re.search(r"(?:" + NUMNC + sep + r"){2,}" + NUMNC + r"\s*" + unit, t, re.I):
        return True
    if slash and re.search(r"(?<![\w/])" + NUMNC + r"(?:\s*/\s*" + NUMNC + r")+\s*" + unit, t, re.I):
        return True
    if not ranges:
        return False
    return bool(re.search(NUMNC + r"\s*(?:" + unit + r")?\s*(?:\bto\b|–|—|-)\s*" + NUMNC + r"\s*" + unit, t, re.I))


_VOLT_UNIT = r"(?:kV|V)(?:AC)?\b"


def f_kva(t):
    if _enumerated(t, r"kVA\b", slash=False):
        return []
    m = re.search(NUM + r"((?:\s*/\s*" + NUMNC + r"){1,3})?\s*kVA\b", t, re.I)
    if not m:
        return []
    pri = 2 if _has(r"rat(ed|ing)|power|capacity|nameplate", t) else 1
    flags = {}
    if m.group(2):  # e.g. 2500/2800 kVA ONAN/ONAF: the first value is the self-cooled base rating
        flags = {"multiple_ratings": m.group(0).strip(), "used": "first value (self-cooled / base rating)"}
    return [(_num(m.group(1)), m.group(0), pri, flags)]


def f_primary(t):
    vs = voltages(t)
    if not vs or len({v for v, _ in vs}) >= 3 or _enumerated(t, _VOLT_UNIT, ranges=False):  # catalog list
        return []
    p, s = _has(PRIMARY_KW, t), _has(SECONDARY_KW, t)
    if p and not s:
        return [(vs[0][0], vs[0][1], 3, {})]
    if len(vs) >= 2 and (_has(r"voltage", t) or (p and s)):
        v = max(vs, key=lambda x: x[0])
        return [(v[0], v[1], 1, {"heuristic": "higher of two voltages on one line"})]
    return []


def f_secondary(t):
    vs = voltages(t)
    if not vs or len({v for v, _ in vs}) >= 3 or _enumerated(t, _VOLT_UNIT, ranges=False):
        return []
    p, s = _has(PRIMARY_KW, t), _has(SECONDARY_KW, t)
    if s and not p:
        return [(vs[0][0], vs[0][1], 3, {})]
    if len(vs) >= 2 and (_has(r"voltage", t) or (p and s)):
        v = min(vs, key=lambda x: x[0])
        return [(v[0], v[1], 1, {"heuristic": "lower of two voltages on one line"})]
    return []


_IMP_KW = r"impedance|%\s*I?Z\b|\bI?Z\s*%|\(%Z\)"


def f_impedance(t):
    if not _has(_IMP_KW, t):
        return []
    rng = re.search(r"(?:between|from)\s*" + NUM + r"\s*%?\s*(?:and|to)\s*" + NUM + r"\s*%", t, re.I)
    if rng:  # a spec range; on a datasheet this is ambiguous and gets dropped
        lo, hi = _num(rng.group(1)), _num(rng.group(2))
        return [((lo + hi) / 2, rng.group(0), 2, {"range": [lo, hi]})]
    if _enumerated(t, r"%"):
        return []
    for m in re.finditer(NUM + r"\s*%", t):
        pre = t[max(0, m.start() - 8):m.start()]
        if re.search(r"±|\+/-|\+/−|plus or minus", pre, re.I):
            continue
        v = _num(m.group(1))
        if not 0.5 <= v <= 30:
            continue
        flags: dict = {}
        if _has(r"\btested\b|measured|test report", t):
            flags["basis"] = "tested"
        elif _has(r"nominal|design", t):
            flags["basis"] = "nominal"
        tol = re.search(r"(?:±|\+/-|\+/−|plus or minus)\s*" + NUM + r"\s*%", t, re.I)
        if tol:
            flags["tolerance_pct"] = _num(tol.group(1))
        if _has(r"manufacturer'?s? standard|\btypical\b|\bapprox", t):
            flags["advisory"] = True  # e.g. "5.75% Impedance or manufacturer's standard"
        return [(v, m.group(0), 2, flags)]
    m = re.search(r"%\s*I?Z\b[^\d\n]{0,10}" + NUM, t)  # "%Z: 5.75" (no % sign after the number)
    if m and 0.5 <= _num(m.group(1)) <= 30:
        return [(_num(m.group(1)), m.group(0), 1, {})]
    return []


def f_bil(t):
    if not _has(r"\bBIL\b|impulse", t):
        return []
    for seg in _SEG_SPLIT.split(t):
        if seg in (",", ";", "|") or not _has(r"\bBIL\b|impulse", seg):
            continue
        m = re.search(NUM + r"\s*kV", seg, re.I)
        if m:
            if _has(PRIMARY_KW, seg) or (_has(PRIMARY_KW, t) and not _has(SECONDARY_KW, t)):
                pri = 3
            elif _has(PRIMARY_KW, t) and _has(SECONDARY_KW, t):
                pri = 2
            else:
                pri = 1
            return [(_num(m.group(1)), m.group(0), pri, {})]
    return []


_FLUIDS = [("natural_ester", r"natural ester|\bFR-?3\b|vegetable|seed[- ]oil"), ("silicone", r"silicone"),
           ("mineral_oil", r"mineral oil|\bmineral\b"), ("dry", r"dry[- ]type|cast[- ]coil|\bVPI\b|cast resin")]


def f_fluid(t):
    if not _has(r"fluid|oil|ester|dielectric|liquid|insulat|cooling|dry[- ]type|cast|\bFR-?3\b", t):
        return []
    hits = []
    for name, pat in _FLUIDS:
        m = re.search(pat, t, re.I)
        if m:
            hits.append((m.start(), name, m.group(0)))
    if not hits:
        return []
    _, name, txt = min(hits)
    return [(name, txt, 2, {})]


def f_winding(t):
    if not _has(r"winding|conductor", t):
        return []
    hits = []
    for name, pat in (("copper", r"\bcopper\b|\bCu\b"), ("aluminum", r"\balumin(?:i)?um\b|\bAl\b")):
        m = re.search(pat, t, re.I)
        if m:
            hits.append((m.start(), name, m.group(0)))
    if not hits:
        return []
    _, name, txt = min(hits)
    return [(name, txt, 2, {})]


def f_seismic(t):
    if not _has(r"seismic", t):
        return []
    if _has(r"\bnot\b|\bnone\b|\bno\b|n/a|without|excluded", t):
        return [(False, t.strip(), 2, {})]
    if _has(r"certif|\bIBC\b|OSHPD|\bOSP\b|qualified|compliant|\byes\b|provided", t):
        return [(True, t.strip(), 2, {})]
    return []


def f_gear_voltage(t):
    if not _has(r"voltage", t) or _has(PRIMARY_KW + "|" + SECONDARY_KW, t):
        return []
    vs = voltages(t)
    if len({v for v, _ in vs}) >= 3 or _enumerated(t, _VOLT_UNIT, ranges=False):
        return []
    return [(vs[0][0], vs[0][1], 2, {})] if vs else []


def f_main_bus(t):
    if not _has(r"main\s*bus|bus\s*rating|bus\s*ampacity|horizontal\s*bus", t):
        return []
    if _enumerated(t, r"A(?:mps?)?\b"):
        return []
    m = re.search(NUM + r"\s*A(?:mps?)?\b", t, re.I)
    return [(_num(m.group(1)), m.group(0), 2, {})] if m else []


def f_sccr(t):
    if not _has(r"short[- ]?circuit|SCCR|withstand|interrupting|\bAIC\b|kAIC", t):
        return []
    if _enumerated(t, r"kA(?:IC)?\b"):
        return []
    m = re.search(NUM + r"\s*kA(?:IC)?\b", t, re.I)
    return [(_num(m.group(1)), m.group(0), 2, {})] if m else []


def f_weight(t):
    if not _has(r"weight|\bwt\b", t):
        return []
    m = re.search(NUM + r"\s*(lb|lbs|pounds|kg)\b", t, re.I)
    if not m:
        return []
    v, u = _num(m.group(1)), m.group(2).lower()
    flags = {"as_written": m.group(0)}
    if u == "kg":
        v = round(v * 2.20462, 1)
        flags["converted"] = "kg to lb (x 2.20462)"
    return [(v, m.group(0), 2, flags)]


_UNIT = r"\s*(in|inches|mm|\")(?![A-Za-z])"


def _to_in(v: float, u: str | None) -> float:
    return round(v / 25.4, 1) if u and u.lower() == "mm" else v


def f_dims(t) -> dict[str, tuple[float, str]]:
    if not _has(r"dimension|dims|footprint|width|depth|height|\bW\s*x|wide|deep|outline", t):
        return {}
    out: dict[str, tuple[float, str]] = {}
    m = re.search(NUM + r"\s*[x×]\s*" + NUM + r"\s*[x×]\s*" + NUM + r"(?:" + _UNIT + r")?", t, re.I)
    if m:
        letters = ["W", "D", "H"]
        lab = re.search(r"\(\s*([WDHL])\s*[x×]\s*([WDHL])\s*[x×]\s*([WDHL])\s*\)", t, re.I)
        if lab:
            letters = [g.upper() for g in lab.groups()]
        key = {"W": "width_in", "D": "depth_in", "L": "depth_in", "H": "height_in"}
        for i, letter in enumerate(letters):
            out[key[letter]] = (_to_in(_num(m.group(i + 1)), m.group(4)), m.group(0))
        return out
    pats = {
        "width_in": [r"width[^\d\n]{0,25}" + NUM + _UNIT, NUM + _UNIT + r"\s*(?:W\b|wide\b|width)"],
        "depth_in": [r"depth[^\d\n]{0,25}" + NUM + _UNIT, NUM + _UNIT + r"\s*(?:D\b|deep\b|depth)"],
        "height_in": [r"height[^\d\n]{0,25}" + NUM + _UNIT, NUM + _UNIT + r"\s*(?:H\b|high\b|height)"],
    }
    for k, plist in pats.items():
        for p in plist:
            mm = re.search(p, t, re.I)
            if mm:
                out[k] = (_to_in(_num(mm.group(1)), mm.group(2)), mm.group(0))
                break
    return out


FINDERS = {
    "kva": f_kva, "primary_v": f_primary, "secondary_v": f_secondary, "impedance_pct": f_impedance,
    "bil_kv": f_bil, "fluid": f_fluid, "winding": f_winding, "seismic": f_seismic,
    "voltage_v": f_gear_voltage, "main_bus_a": f_main_bus, "sccr_ka": f_sccr, "weight_lb": f_weight,
}


# ---------------------------------------------------------------- results

@dataclass
class Found:
    field: str
    value: object
    unit: str
    source: dict           # {"doc","line","quote"(+page)}
    match: str             # the exact text the value was read from
    method: str            # regex | llm+verified
    confidence: float
    flags: dict = field(default_factory=dict)
    priority: int = 0

    def as_dict(self) -> dict:
        d = {"value": self.value, "unit": self.unit, "source": self.source, "read_from": self.match,
             "method": self.method, "confidence": self.confidence}
        if self.flags:
            d["notes"] = self.flags
        return d


@dataclass
class Requirement:
    field: str
    op: str                # eq | ge | le | range | in | required
    value: object
    unit: str
    source: dict
    method: str
    confidence: float
    lo: float | None = None
    hi: float | None = None
    tolerance_pct: float | None = None
    advisory: bool = False   # spec allows "or manufacturer's standard": a miss is a deviation, not a failure
    note: str | None = None

    def text(self) -> str:
        u = "%" if self.unit == "%" else (f" {self.unit}" if self.unit else "")
        if self.op == "range":
            extra = " or manufacturer's standard" if self.advisory else ""
            return (f"{fmt_value(self.value, self.unit)} +/-{self.tolerance_pct:g}% ({self.lo:.2f} to {self.hi:.2f}{u})"
                    f"{extra}")
        if self.op == "ge":
            return f">= {fmt_value(self.value, self.unit)}"
        if self.op == "le":
            return f"<= {fmt_value(self.value, self.unit)}"
        if self.op == "required":
            return "must be provided" if self.value else "not required"
        return fmt_value(self.value, self.unit)

    def as_dict(self) -> dict:
        return {"field": self.field, "requirement": self.text(), "op": self.op, "value": self.value,
                "unit": self.unit, "source": self.source, "method": self.method, "confidence": self.confidence}


def _scan(doc: Doc, fields: list[str], skip_design_basis: bool) -> dict[str, tuple[Line, tuple]]:
    """Best (line, candidate) per field. Higher priority wins; earlier line wins ties."""
    best: dict[str, tuple[Line, tuple]] = {}
    for line in doc.lines:
        t = line.text
        if not t.strip() or (skip_design_basis and _has(DESIGN_BASIS_LINE, t)):
            continue
        for f in fields:
            if f in DIM_FIELDS:
                continue
            for cand in FINDERS[f](t):
                if f not in best or cand[2] > best[f][1][2]:
                    best[f] = (line, cand)
        dims = f_dims(t)
        for k, (v, txt) in dims.items():
            if k in fields and k not in best:
                best[k] = (line, (v, txt, 2, {}))
    # PDF tables often put the label on one line and the value on the next ("Impedance (%Z)" / "5.75 %").
    rows = [ln for ln in doc.lines if ln.text.strip()]
    for a, b in zip(rows, rows[1:], strict=False):
        if re.search(r"\d", a.text) or len(a.text.strip()) > 60 or len(b.text.strip()) > 40:
            continue
        if skip_design_basis and (_has(DESIGN_BASIS_LINE, a.text) or _has(DESIGN_BASIS_LINE, b.text)):
            continue
        joined = f"{a.text.strip()}: {b.text.strip()}"
        for f in fields:
            if f in best or f in DIM_FIELDS:
                continue
            cands = FINDERS[f](joined)
            if cands:
                v, txt, _, flags = cands[0]
                if txt not in b.text:
                    txt = b.text.strip()
                best[f] = (b, (v, txt, 0, {**flags, "joined_lines": [a.no, b.no], "label": a.text.strip(),
                                           "joined_text": joined}))
    return best


def _conf(priority: int) -> float:
    return 0.95 if priority >= 2 else 0.8 if priority == 1 else 0.7


def extract_fields(doc: Doc, eq_type: str, stats: llm.LLMStats | None = None,
                   use_llm: bool = True) -> tuple[dict[str, Found], list[dict]]:
    """Ratings stated in a datasheet. Returns (fields, rejected_llm_values)."""
    fields = TYPE_FIELDS[eq_type]
    found: dict[str, Found] = {}
    rejected: list[dict] = []
    for f, (line, (v, txt, pri, flags)) in _scan(doc, fields, skip_design_basis=False).items():
        if "range" in flags:
            rejected.append({"field": f, "reason": "a range, not one unit's rating", "source": doc.ref(line)})
            continue
        found[f] = Found(f, v, FIELDS[f].unit, doc.ref(line), txt, "regex", _conf(pri), flags, pri)
    missing = [f for f in fields if f not in found]
    if missing and use_llm and llm.available() and doc.lines:
        got, rej = _llm_locate(doc, eq_type, missing, stats or llm.LLMStats(), want="fields")
        found.update(got)
        rejected.extend(rej)
    return found, rejected


def _parse_requirement(f: str, line: Line, doc: Doc, cand: tuple, method: str, conf: float) -> Requirement:
    v, txt, pri, flags = cand
    t = flags.get("joined_text", line.text)
    fd = FIELDS[f]
    if "range" in flags:
        lo, hi = flags["range"]
        return Requirement(f, "range", v, fd.unit, doc.ref(line), method, conf, lo=lo, hi=hi,
                           tolerance_pct=round((hi - lo) / (hi + lo) * 100, 2))
    if fd.kind == "bool":
        return Requirement(f, "required", bool(v), "", doc.ref(line), method, conf)
    if fd.kind == "enum":
        return Requirement(f, "in", [v], "", doc.ref(line), method, conf)
    if f == "impedance_pct":
        # an impedance always carries a manufacturing tolerance: exact equality is never the intent
        tol = flags.get("tolerance_pct") or 7.5
        note = None if flags.get("tolerance_pct") else "no tolerance stated: the usual +/-7.5% applied"
        return Requirement(f, "range", v, fd.unit, doc.ref(line), method, conf, lo=v * (1 - tol / 100),
                           hi=v * (1 + tol / 100), tolerance_pct=tol, advisory=bool(flags.get("advisory")),
                           note=note)
    if re.search(r"not less than|no less than|minimum|at least|or greater|or higher|or more|≥|>=", t, re.I):
        op = "ge"
    elif re.search(r"maximum|not (?:to )?exceed|not more than|no more than|or less|≤|<=|\bmax\.", t, re.I):
        op = "le"
    else:
        op = "ge" if f == "voltage_v" else "eq"   # a 600 V-class assembly is fine on a 480 V system
    return Requirement(f, op, v, fd.unit, doc.ref(line), method, conf)


def extract_requirements(doc: Doc, eq_type: str, stats: llm.LLMStats | None = None,
                         use_llm: bool = True) -> list[Requirement]:
    """Requirements a spec section states for this equipment type."""
    fields = TYPE_FIELDS[eq_type]
    reqs = [_parse_requirement(f, line, doc, cand, "regex", _conf(cand[2]))
            for f, (line, cand) in _scan(doc, fields, skip_design_basis=True).items()]
    if len(reqs) < 3 and use_llm and llm.available() and doc.lines:
        got, _ = _llm_locate(doc, eq_type, [f for f in fields if f not in {r.field for r in reqs}],
                             stats or llm.LLMStats(), want="requirements")
        for f, fnd in got.items():
            line = next(ln for ln in doc.lines if ln.no == fnd.source["line"])
            reqs.append(_parse_requirement(f, line, doc, (fnd.value, fnd.match, 2, fnd.flags), "llm+verified", 0.85))
    order = {f: i for i, f in enumerate(fields)}
    return sorted(reqs, key=lambda r: order.get(r.field, 99))


def design_basis(doc: Doc) -> dict:
    """How the spec says to calculate available fault current."""
    basis = {"method": "infinite_bus", "stated_in_spec": False, "use_min_impedance": False,
             "tolerance_pct": None, "sources": []}
    for line in doc.lines:
        t = line.text
        if _has(r"infinite[- ]bus|infinite source|utility (?:source )?impedance neglected", t):
            basis["stated_in_spec"] = True
            basis["sources"].append(doc.ref(line))
        if _has(r"minimum (?:transformer )?impedance", t):
            basis["use_min_impedance"] = True
            if doc.ref(line) not in basis["sources"]:
                basis["sources"].append(doc.ref(line))
            m = re.search(r"(\d+(?:\.\d+)?)\s*%\s*tolerance", t) or re.search(r"tolerance[^\d\n]{0,20}(\d+(?:\.\d+)?)\s*%", t)
            if m:
                basis["tolerance_pct"] = float(m.group(1))
    return basis


# ---------------------------------------------------------------- LLM locate + code verify

_KEY_PREFIX = {"kva": "", "primary_v": "primary ", "secondary_v": "secondary ", "impedance_pct": "impedance ",
               "bil_kv": "BIL ", "fluid": "fluid ", "winding": "winding ", "seismic": "seismic ",
               "voltage_v": "voltage ", "main_bus_a": "main bus ", "sccr_ka": "SCCR ", "weight_lb": "weight ",
               "width_in": "width ", "depth_in": "depth ", "height_in": "height "}


def _parse_quote(f: str, text: str):
    """Parse a value for field f from text the LLM pointed at. The keyword prefix lets the normal
    finders work on a short quote that does not repeat the field name."""
    prefix = _KEY_PREFIX[f]
    t = prefix + text
    if f in DIM_FIELDS:
        parsed = f_dims(t).get(f)
        return (parsed[0], parsed[1].replace(prefix, "", 1), 2, {}) if parsed else None
    cands = FINDERS[f](t)
    if not cands:
        return None
    v, txt, pri, flags = cands[0]
    if prefix and txt.startswith(prefix):
        txt = txt[len(prefix):]
    return (v, txt, pri, flags)


def _llm_locate(doc: Doc, eq_type: str, wanted: list[str], stats: llm.LLMStats, want: str):
    listing = "\n".join(f"- {f}: {FIELDS[f].label} ({FIELDS[f].unit or 'text'}). {FIELDS[f].hint}" for f in wanted)
    what = ("ratings this document states for the unit" if want == "fields"
            else "requirements this specification states (what the unit SHALL be)")
    system = ("You read construction equipment documents for a procurement team. Report only what is explicitly "
              "written. Never guess, convert units, or compute. Copy quotes exactly as written. Reply with JSON only.")
    user = (f"Equipment type: {eq_type}\nFind the {what} for these fields, and omit any field the document does "
            f"not state:\n{listing}\n\nDocument '{doc.doc_id}' with line numbers:\n{doc.numbered()}\n\n"
            'Reply as JSON: {"items": [{"field": "<field name>", "value": <as written>, "line": <line number>, '
            '"quote": "<exact text copied from that line that contains the value and its unit>"}]}')
    data = llm.complete_json(system, user, stats)
    got: dict[str, Found] = {}
    rejected: list[dict] = []
    items = (data or {}).get("items", []) if isinstance(data, dict) else []
    for it in items:
        f = str(it.get("field", ""))
        if f not in wanted or f in got:
            continue
        quote = str(it.get("quote", ""))
        line = find_quote(doc, quote, it.get("line") if isinstance(it.get("line"), int) else None)
        if line is None:
            rejected.append({"field": f, "reason": "quote not found in document", "llm_output": it})
            continue
        cand = _parse_quote(f, quote) or _parse_quote(f, line.text)
        if cand is None:
            rejected.append({"field": f, "reason": "value could not be parsed from the quoted line", "llm_output": it})
            continue
        got[f] = Found(f, cand[0], FIELDS[f].unit, doc.ref(line), cand[1], "llm+verified", 0.85, cand[3], 2)
    return got, rejected
