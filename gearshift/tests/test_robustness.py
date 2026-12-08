"""Edge cases found during verification, and the optional LLM path tested against a local mock API.
Run: python -m unittest discover -s tests -v"""
import json
import os
import shutil
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

os.environ["GEARSHIFT_NO_LLM"] = "1"

from gearshift import extract, llm, screen, slip_radar, twin_check  # noqa: E402
from gearshift.docs import load_doc  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DEMO = ROOT / "data" / "portfolio_demo"


class Portfolio:
    """Copy of the demo portfolio that a test can edit."""

    def __init__(self, edits: dict[str, list[tuple[str, str]]]):
        self.tmp = Path(tempfile.mkdtemp())
        self.dir = self.tmp / "p"
        shutil.copytree(DEMO, self.dir)
        for name, pairs in edits.items():
            p = self.dir / name
            text = p.read_text(encoding="utf-8")
            for old, new in pairs:
                assert old in text, old
                text = text.replace(old, new)
            p.write_text(text, encoding="utf-8")

    def __enter__(self):
        return str(self.dir)

    def __exit__(self, *a):
        shutil.rmtree(self.tmp, ignore_errors=True)


class RealWorldData(unittest.TestCase):
    def test_shipped_donor_is_screened(self):
        edit = {"equipment_register.csv": [("PO-B-2103,in_fabrication,2027-01-18,,",
                                            "PO-B-2103,shipped,2026-12-05,2026-12-06,")]}
        with Portfolio(edit) as d:
            s = screen.run(d, "TX-A2", "2026-12-08", use_llm=False)
        best = next(o for o in s["options"] if o["donor"] == "TX-B3")
        self.assertEqual(best["recommendation"], "PROPOSE")
        self.assertEqual(best["timing"]["arrival_at_need_site"]["p50"], "2026-12-12")  # shipped 12-06 + 6 days

    def test_excel_style_csv(self):
        edit = {"projects.csv": [("project_id,name,location,energization_date,cost_of_delay_usd_per_day,notes",
                                  "﻿Project ID,Name,Location,Energization Date,Cost of delay USD per day,Notes"),
                                 (",375000,", ',"$375,000",')]}
        with Portfolio(edit) as d:
            r = slip_radar.run(d, "2026-12-08")
        u = next(x for x in r["units"] if x["unit_id"] == "TX-A2")
        self.assertEqual(u["delay_cost_usd"]["p50"], 98 * 375000)

    def test_missing_promised_date_is_unknown_not_a_crash(self):
        edit = {"equipment_register.csv": [("PO-A-1301,in_fabrication,2027-03-22,", "PO-A-1301,not_released,,")]}
        with Portfolio(edit) as d:
            r = slip_radar.run(d, "2026-12-08")
        u = next(x for x in r["units"] if x["unit_id"] == "GEN-A1")
        self.assertEqual(u["risk"], "UNKNOWN")
        self.assertIn("no promised ship date", " ".join(u["assumptions"]))

    def test_p6_dates_and_ambiguous_dates(self):
        self.assertEqual(slip_radar.parse_date("01-Mar-27").isoformat(), "2027-03-01")
        self.assertEqual(slip_radar.parse_date("2027-03-01 00:00:00").isoformat(), "2027-03-01")
        with self.assertRaises(ValueError) as e:
            slip_radar.parse_date("03/01/2027", "equipment_register.csv row 3")
        self.assertIn("row 3", str(e.exception))

    def test_at_risk_unit_is_valued_on_p90(self):
        edit = {"equipment_register.csv": [("PO-A-1102,in_fabrication,2027-05-24", "PO-A-1102,in_fabrication,2027-02-01")]}
        with Portfolio(edit) as d:
            s = screen.run(d, "TX-A2", "2026-12-08", use_llm=False)
        self.assertEqual(s["late_unit"]["risk"], "AT_RISK")
        best = next(o for o in s["options"] if o["donor"] == "TX-B3")
        self.assertEqual(best["recommendation"], "PROPOSE")
        self.assertEqual(best["timing"]["days_removed_basis"], "P90")


class DocumentFormats(unittest.TestCase):
    def test_catalog_list_is_not_read_as_a_rating(self):
        f, _ = extract.extract_fields(load_doc("CATALOG\nAvailable ratings: 75, 150, 300, 500, 1000, 2500 kVA\n"
                                               "Primary voltages: 4160, 12470, 13200, 13800 V"), "transformer", use_llm=False)
        self.assertNotIn("kva", f)
        self.assertNotIn("primary_v", f)

    def test_voltage_formats(self):
        cases = {"Primary Voltage 13800 Delta": 13800, "Primary Voltage: 13800": 13800, "HV: 12470GrdY/7200": 12470,
                 "13.8 kV delta, BIL 95 kV": 13800, "Secondary Voltage 480Y/277": 480, "Voltage rating 480VAC 3PH": 480}
        for text, volts in cases.items():
            self.assertEqual(extract.voltages(text)[0][0], volts, text)
        for text in ("Primary BIL 95 kV", "Primary voltage taps: 2 x 2.5%", "Year of manufacture 2026"):
            self.assertEqual(extract.voltages(text), [], text)

    def test_table_style_datasheet(self):
        doc = load_doc("ACME (FICTIONAL) PAD-MOUNTED TRANSFORMER\nkVA Rating 2500 kVA\nPrimary Voltage 13800 Delta\n"
                       "Secondary Voltage 480Y/277\nImpedance 5.75% ± 7.5%\nPrimary BIL 95 kV\nFluid Envirotemp FR3\n"
                       "Winding Material Copper / Copper\nApprox. Weight 16,800 lbs\n"
                       "Overall Dimensions (W x D x H) 90 x 85 x 80 in")
        f, _ = extract.extract_fields(doc, "transformer", use_llm=False)
        self.assertEqual({k: f[k].value for k in ("kva", "primary_v", "secondary_v", "impedance_pct", "bil_kv")},
                         {"kva": 2500, "primary_v": 13800, "secondary_v": 480, "impedance_pct": 5.75, "bil_kv": 95})
        self.assertEqual((f["fluid"].value, f["winding"].value, f["weight_lb"].value), ("natural_ester", "copper", 16800))

    def test_dual_cooling_rating_uses_base_rating(self):
        f, _ = extract.extract_fields(load_doc("Rating: 2500/2800 kVA ONAN/ONAF"), "transformer", use_llm=False)
        self.assertEqual(f["kva"].value, 2500)

    def test_label_and_value_on_separate_lines(self):
        doc = load_doc("TRANSFORMER DATA\nRated power\n2500 kVA\nImpedance (%Z)\n5.75 %\nSecondary voltage\n480Y/277 V")
        f, _ = extract.extract_fields(doc, "transformer", use_llm=False)
        self.assertEqual(f["impedance_pct"].value, 5.75)
        self.assertEqual(f["impedance_pct"].flags["joined_lines"], [4, 5])
        self.assertEqual(f["impedance_pct"].confidence, 0.7)
        self.assertEqual(f["secondary_v"].value, 480)

    def test_spec_range_between(self):
        reqs = extract.extract_requirements(load_doc("Impedance shall be between 5.5% and 6.0%."), "transformer",
                                            use_llm=False)
        r = reqs[0]
        self.assertEqual((r.op, r.lo, r.hi), ("range", 5.5, 6.0))

    def test_type_detection_uses_title(self):
        self.assertEqual(extract.detect_type("ACME TRANSFORMER SUBMITTAL\nFeeds switchgear SWGR-1\n2500 kVA"), "transformer")

    def test_default_tolerance_when_spec_is_silent(self):
        r = twin_check.run("Rated power: 2500 kVA\nSecondary: 480Y/277 V\nImpedance: 5.0% nominal\nPrimary voltage: 13.8 kV",
                           "TRANSFORMER SPEC\nThe transformer shall be rated 2500 kVA.\nSecondary voltage shall be 480Y/277 V.",
                           [str(DEMO / "datasheets" / "SWGR-A2.txt")], use_llm=False)
        fc = next(c for c in r["checks"] if c["check"] == "system.fault_current")
        self.assertEqual(fc["actual"], "65.0 kA")   # 3,007 A / (5.0% x 0.925) = 65.0 kA: conservative default
        self.assertIn("default 7.5% tolerance", fc["note"])

    def test_type_mismatch_asks_a_person(self):
        r = twin_check.run(str(DEMO / "datasheets" / "SWGR-A2.txt"),
                           str(DEMO / "specs" / "SITE-A_26-12-19_transformers.txt"), use_llm=False)
        self.assertEqual(r["verdict"], "NEEDS_HUMAN")

    def test_only_document_files_are_opened(self):
        d = load_doc("/etc/hostname")
        self.assertIsNone(d.path)  # treated as text, the file is never read


FIX = ROOT / "tests" / "fixtures"


class RealPublicFormats(unittest.TestCase):
    """Formats copied from public US documents (see tests/fixtures/README.md)."""

    def test_eaton_outline_drawing_block(self):
        f, _ = extract.extract_fields(load_doc(str(FIX / "eaton_outline_2500kva.txt")), "transformer", use_llm=False)
        self.assertEqual({k: f[k].value for k in ("kva", "primary_v", "secondary_v", "bil_kv", "impedance_pct",
                                                  "fluid", "weight_lb")},
                         {"kva": 2500, "primary_v": 12470, "secondary_v": 480, "bil_kv": 95, "impedance_pct": 5.75,
                          "fluid": "natural_ester", "weight_lb": 14452})
        f, _ = extract.extract_fields(load_doc(str(FIX / "eaton_outline_112kva.txt")), "transformer", use_llm=False)
        self.assertEqual((f["kva"].value, f["secondary_v"].value, f["impedance_pct"].value), (112.5, 208, 3.5))

    def test_university_spec_section(self):
        reqs = {r.field: r for r in extract.extract_requirements(load_doc(str(FIX / "txstate_26_12_19_excerpt.txt")),
                                                                  "transformer", use_llm=False)}
        self.assertEqual(reqs["primary_v"].value, 12470)          # "12,470 Delta 95KV BIL primary"
        self.assertEqual(reqs["bil_kv"].value, 95)
        self.assertTrue(reqs["impedance_pct"].advisory)          # "or manufacturer's standard"
        self.assertEqual(reqs["fluid"].value, ["natural_ester"])  # "FR-3 oil"

    def test_real_documents_end_to_end(self):
        def run(gear):
            return twin_check.run(str(FIX / "eaton_outline_2500kva.txt"), str(FIX / "txstate_26_12_19_excerpt.txt"),
                                  [str(FIX / gear)], use_llm=False)
        ok, bad = run("lv_switchgear_65ka.txt"), run("lv_switchgear_42ka.txt")
        self.assertEqual(ok["verdict"], "PASS")
        self.assertEqual(ok["spec_gaps"], ["Rated power", "Secondary voltage"])  # the spec leaves these per project
        self.assertEqual(bad["verdict"], "FAIL")
        self.assertEqual(next(c for c in bad["checks"] if c["check"] == "system.fault_current")["actual"], "56.5 kA")

    def test_iec_catalog_option_lists_are_not_guessed(self):
        # Option lists in the style of an IEC ring-main-unit catalog (e.g. Schneider RM6): a family, not one unit
        rm6_style = ("RING MAIN UNIT CATALOG (IEC) - GENERAL CHARACTERISTICS\nRated voltage Ur: 12 / 17.5 / 24 kV\n"
                     "Busbars rated current: 400/630 A\nShort-time withstand current: 12.5 / 16 / 20 / 21 / 25 kA")
        r = twin_check.run(rm6_style, str(ROOT / "data" / "portfolio_heldout" / "specs" / "SITE-X_26-23-00_switchgear.txt"),
                           equipment_type="switchgear", use_llm=False)
        self.assertEqual(r["verdict"], "NEEDS_HUMAN")
        self.assertEqual(r["candidate"]["fields"], {})

    def test_thousands_separators_in_voltages(self):
        self.assertEqual(extract.voltages("Primary voltage: 13,800 V")[0][0], 13800)
        self.assertEqual(extract.voltages("HV: 12,470Y/7,200")[0][0], 12470)


class _MockAPI(BaseHTTPRequestHandler):
    last: dict = {}
    reply_items = [{"field": "main_bus_a", "value": 4000, "line": 2, "quote": "4,000 A continuous"}]

    def do_POST(self):  # noqa: N802
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        # header names are case-insensitive in HTTP; urllib sends e.g. "X-api-key"
        _MockAPI.last = {"path": self.path, "headers": {k.lower(): v for k, v in self.headers.items()}, "body": body}
        items = json.dumps({"items": _MockAPI.reply_items})
        if self.path.startswith("/fail"):
            out, code = {"error": {"message": "overloaded"}}, 500
        elif self.path.endswith("/v1/messages"):
            out, code = {"content": [{"type": "text", "text": items}],
                         "usage": {"input_tokens": 123, "output_tokens": 45}}, 200
        else:
            out, code = {"choices": [{"message": {"content": f"```json\n{items}\n```"}}],
                         "usage": {"prompt_tokens": 100, "completion_tokens": 20}}, 200
        data = json.dumps(out).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass


class LLMOverHTTP(unittest.TestCase):
    DOC = "Assembly data\nBus: 4,000 A continuous\nRated voltage: 480 V\nSCCR: 100 kA"

    @classmethod
    def setUpClass(cls):
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), _MockAPI)
        cls.url = f"http://127.0.0.1:{cls.srv.server_address[1]}"
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def _run(self, env):
        clean = {k: v for k, v in os.environ.items()
                 if k not in ("GEARSHIFT_NO_LLM", "ANTHROPIC_API_KEY", "OPENAI_API_KEY", "LLM_BASE_URL", "LLM_MODEL",
                              "LLM_PROVIDER", "ANTHROPIC_BASE_URL")}
        with mock.patch.dict(os.environ, {**clean, **env}, clear=True):
            stats = llm.LLMStats()
            f, _ = extract.extract_fields(load_doc(self.DOC), "switchgear", stats, use_llm=True)
        return f, stats

    def test_anthropic_request_and_parsing(self):
        f, stats = self._run({"ANTHROPIC_API_KEY": "test-key", "ANTHROPIC_BASE_URL": self.url})
        req = _MockAPI.last
        self.assertEqual(req["path"], "/v1/messages")
        self.assertEqual(req["headers"].get("x-api-key"), "test-key")
        self.assertEqual(req["headers"].get("anthropic-version"), llm.ANTHROPIC_VERSION)
        self.assertNotIn("temperature", req["body"])  # rejected by API version 2026-10-21
        self.assertEqual(req["body"]["model"], llm.DEFAULT_ANTHROPIC_MODEL)
        self.assertEqual(req["body"]["messages"][0]["role"], "user")
        self.assertIn("max_tokens", req["body"])
        self.assertEqual(f["main_bus_a"].value, 4000)
        self.assertEqual(f["main_bus_a"].method, "llm+verified")
        self.assertEqual((stats.calls, stats.input_tokens, stats.output_tokens), (1, 123, 45))

    def test_openai_compatible_request_and_fenced_json(self):
        f, stats = self._run({"LLM_BASE_URL": self.url + "/v1", "LLM_MODEL": "local-model", "OPENAI_API_KEY": "k"})
        req = _MockAPI.last
        self.assertEqual(req["path"], "/v1/chat/completions")
        self.assertEqual(req["headers"].get("authorization"), "Bearer k")
        self.assertEqual(req["body"]["model"], "local-model")
        self.assertEqual([m["role"] for m in req["body"]["messages"]], ["system", "user"])
        self.assertNotIn("temperature", req["body"])  # some reasoning models reject it; only sent if configured
        self.assertEqual(f["main_bus_a"].value, 4000)
        self.assertEqual(stats.input_tokens, 100)

    def test_api_error_is_recorded_not_raised(self):
        f, stats = self._run({"ANTHROPIC_API_KEY": "k", "ANTHROPIC_BASE_URL": self.url + "/fail"})
        self.assertNotIn("main_bus_a", f)
        self.assertTrue(any("HTTP 500" in e for e in stats.errors))

    def test_unreachable_api_is_recorded_not_raised(self):
        f, stats = self._run({"ANTHROPIC_API_KEY": "k", "ANTHROPIC_BASE_URL": "http://127.0.0.1:9"})
        self.assertNotIn("main_bus_a", f)
        self.assertEqual(len(stats.errors), 1)


if __name__ == "__main__":
    unittest.main()
