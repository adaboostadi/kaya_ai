"""Run: python -m unittest discover -s tests -v   (no API key needed; LLM calls are mocked)"""
import os
import unittest
from pathlib import Path
from unittest import mock

os.environ["GEARSHIFT_NO_LLM"] = "1"

from gearshift import electrical as el  # noqa: E402
from gearshift import extract, llm, screen, slip_radar, twin_check  # noqa: E402
from gearshift.docs import load_doc  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DEMO = ROOT / "data" / "portfolio_demo"
HELD = ROOT / "data" / "portfolio_heldout"


def tc(cand, spec, conn, base):
    return twin_check.run(f"datasheets/{cand}.txt", spec, [f"datasheets/{c}.txt" for c in conn], base_dir=str(base),
                          candidate_label=cand, use_llm=False)


def check(res, cid):
    return next(c for c in res["checks"] if c["check"] == cid)


class Electrical(unittest.TestCase):
    def test_numbers_match_hand_calculation(self):
        self.assertAlmostEqual(el.full_load_amps(2500, 480), 3007, delta=1)
        self.assertAlmostEqual(el.infinite_bus_fault_amps(2500, 480, 5.75) / 1000, 52.3, delta=0.1)
        self.assertAlmostEqual(el.infinite_bus_fault_amps(2500, 480, 4.5) / 1000, 66.8, delta=0.1)
        self.assertAlmostEqual(el.min_impedance_for_rating(2500, 480, 65), 4.63, delta=0.01)


class Extraction(unittest.TestCase):
    def test_varied_formats(self):
        f, _ = extract.extract_fields(load_doc(str(HELD / "datasheets" / "TX-X1.txt")), "transformer", use_llm=False)
        self.assertEqual(f["primary_v"].value, 13200)   # "13.2 kV Delta - 480Y/277 V" on one line
        self.assertEqual(f["secondary_v"].value, 480)
        self.assertEqual(f["bil_kv"].value, 95)         # BIL values never read as voltages
        f, _ = extract.extract_fields(load_doc(str(DEMO / "datasheets" / "TX-B3.txt")), "transformer", use_llm=False)
        self.assertAlmostEqual(f["weight_lb"].value, 16204, delta=1)  # kg converted
        self.assertEqual(f["impedance_pct"].flags.get("basis"), "nominal")
        f, _ = extract.extract_fields(load_doc(str(HELD / "datasheets" / "SWGR-Y2.txt")), "switchgear", use_llm=False)
        self.assertEqual((f["voltage_v"].value, f["main_bus_a"].value, f["sccr_ka"].value), (480, 4000, 65))
        self.assertEqual((f["width_in"].value, f["depth_in"].value, f["height_in"].value), (190, 70, 92))

    def test_every_value_cites_a_real_line(self):
        for folder in (DEMO, HELD):
            for p in folder.glob("datasheets/*.txt"):
                d = load_doc(str(p))
                f, _ = extract.extract_fields(d, extract.detect_type(d.text), use_llm=False)
                for fd in f.values():
                    line = next(ln for ln in d.lines if ln.no == fd.source["line"])
                    self.assertIn(fd.match.lower(), line.text.lower(), f"{p.name}:{fd.field}")

    def test_spec_requirements(self):
        reqs = {r.field: r for r in extract.extract_requirements(
            load_doc(str(DEMO / "specs" / "SITE-A_26-12-19_transformers.txt")), "transformer", use_llm=False)}
        self.assertEqual(reqs["impedance_pct"].op, "range")
        self.assertAlmostEqual(reqs["impedance_pct"].lo, 5.319, places=2)
        self.assertEqual(reqs["bil_kv"].op, "ge")
        self.assertEqual(reqs["weight_lb"].op, "le")
        self.assertFalse(reqs["seismic"].value)


class TwinCheck(unittest.TestCase):
    SPEC_A = "specs/SITE-A_26-12-19_transformers.txt"

    def test_lookalike_is_blocked_by_fault_current(self):
        r = tc("TX-B1", self.SPEC_A, ["SWGR-A2"], DEMO)
        self.assertEqual(r["verdict"], "FAIL")
        self.assertTrue(r["headline_match"])
        fc = check(r, "system.fault_current")
        self.assertEqual(fc["status"], "FAIL")
        self.assertEqual(fc["actual"], "66.8 kA")

    def test_same_unit_passes_at_its_own_site(self):
        r = tc("TX-B1", "specs/SITE-B_26-12-19_transformers.txt", ["SWGR-B1"], DEMO)
        self.assertEqual(r["verdict"], "PASS")

    def test_good_donor_passes_with_tolerance_applied(self):
        r = tc("TX-B3", self.SPEC_A, ["SWGR-A2"], DEMO)
        self.assertEqual(r["verdict"], "PASS")
        self.assertEqual(check(r, "system.fault_current")["actual"], "56.5 kA")  # 5.75% less 7.5% tolerance

    def test_voltage_mismatch(self):
        r = tc("TX-C2", self.SPEC_A, ["SWGR-A2"], DEMO)
        self.assertEqual(r["verdict"], "FAIL")
        self.assertEqual(check(r, "spec.primary_v")["status"], "FAIL")

    def test_heldout_switchgear_cases(self):
        spec = "specs/SITE-X_26-23-00_switchgear.txt"
        expected = {"SWGR-Y2": ("FAIL", "system.fault_current"), "SWGR-Y3": ("FAIL", "system.ampacity"),
                    "SWGR-Z1": ("PASS", None), "SWGR-Z2": ("FAIL", "spec.seismic"), "SWGR-Z3": ("NEEDS_HUMAN", None)}
        for cand, (verdict, failing) in expected.items():
            r = tc(cand, spec, ["TX-X1"], HELD)
            self.assertEqual(r["verdict"], verdict, cand)
            if failing:
                self.assertEqual(check(r, failing)["status"], "FAIL", cand)

    def test_raw_text_inputs_and_no_system_context(self):
        r = twin_check.run("Rated power: 2500 kVA\nPrimary voltage: 13.8 kV\nSecondary: 480Y/277 V\n"
                           "Impedance: 5.9% (tested)", "The transformer shall be rated 2500 kVA.\n"
                           "Primary voltage shall be 13.8 kV.\nSecondary voltage shall be 480Y/277 V.",
                           use_llm=False)
        self.assertEqual(r["verdict"], "PASS")
        self.assertFalse(r["system_checks_run"])
        self.assertLess(r["confidence"], 0.9)


class LLMIsVerified(unittest.TestCase):
    def test_invented_quote_is_rejected(self):
        fake = {"items": [{"field": "sccr_ka", "value": 100, "line": 3, "quote": "Short-circuit rating: 100 kA"}]}
        with mock.patch.object(llm, "available", return_value=True), \
             mock.patch.object(llm, "complete_json", return_value=fake):
            r = twin_check.run("datasheets/SWGR-Z3.txt", "specs/SITE-X_26-23-00_switchgear.txt",
                               ["datasheets/TX-X1.txt"], base_dir=str(HELD), use_llm=True)
        self.assertEqual(r["verdict"], "NEEDS_HUMAN")
        self.assertTrue(any(x["reason"] == "quote not found in document" for x in r["rejected_llm_values"]))

    def test_real_quote_is_accepted_and_parsed_by_code(self):
        doc = load_doc("Assembly data\nBus: 4,000 A continuous\nRated voltage: 480 V\nSCCR: 100 kA")
        fake = {"items": [{"field": "main_bus_a", "value": 9999, "line": 2, "quote": "4,000 A continuous"}]}
        with mock.patch.object(llm, "available", return_value=True), \
             mock.patch.object(llm, "complete_json", return_value=fake):
            f, rej = extract.extract_fields(doc, "switchgear", use_llm=True)
        self.assertEqual(f["main_bus_a"].value, 4000)     # value parsed from the quote, not the LLM's number
        self.assertEqual(f["main_bus_a"].method, "llm+verified")


class Radar(unittest.TestCase):
    def test_demo_portfolio(self):
        r = slip_radar.run()
        u = {x["unit_id"]: x for x in r["units"]}
        self.assertEqual(r["late_units"], ["TX-A2"])
        self.assertEqual(u["TX-A2"]["days_late"]["p50"], 98)
        self.assertEqual(u["TX-A2"]["forecast_arrival"]["p50"], "2027-06-07")
        self.assertIn("n=12", u["TX-A2"]["forecast_arrival"]["basis"])
        self.assertEqual(u["GEN-A1"]["risk"], "AT_RISK")
        for d in ("TX-B1", "TX-B3", "TX-C2", "TX-A1"):
            self.assertIn(d, r["donor_candidates"])
        self.assertNotIn("TX-C1", r["donor_candidates"])


class Screen(unittest.TestCase):
    def test_demo(self):
        s = screen.run(use_llm=False)
        rec = {o["donor"]: o["recommendation"] for o in s["options"]}
        self.assertEqual(s["recommended"], "TX-B3")
        self.assertEqual(rec, {"TX-B3": "PROPOSE", "TX-A1": "NOT_WORTH_IT", "TX-B1": "BLOCKED", "TX-C2": "BLOCKED"})
        self.assertEqual(s["actions_taken"], [])
        self.assertTrue(s["approval_required"])

    def test_heldout(self):
        s = screen.run(str(HELD), as_of="2026-12-08", use_llm=False)
        rec = {o["donor"]: o["recommendation"] for o in s["options"]}
        self.assertEqual(s["recommended"], "SWGR-Z1")
        self.assertEqual(rec["SWGR-Z3"], "HOLD")
        self.assertEqual([rec[k] for k in ("SWGR-Y2", "SWGR-Y3", "SWGR-Z2")], ["BLOCKED"] * 3)


if __name__ == "__main__":
    unittest.main()
