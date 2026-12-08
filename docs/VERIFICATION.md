# Verification record

**Date:** 8 December 2026, about 15:45-17:00 IST
**What:** a full re-check of the code, the numbers, the claims and the sources, run from a clean copy of the repo.
**Environment:** Linux; Python 3.11.18, 3.12.3 and 3.13.18; MCP Python SDK 2.3.0; pypdf 6.17.0; ruff; headless Chrome
(used only to make test PDFs and screenshots). No internet access from the code sandbox, so live API calls could not
be made (see "Not verified here").

## Result in one paragraph

Everything that could be run here passes: 39 automated tests on Python 3.11, 3.12 and 3.13; an independent script
that re-derives 152 reported numbers with separate code (0 disagreements); the MCP server over stdio and over
streamable HTTP with a real MCP client; every README command; packaging with `pip install -e .`; `ruff` with no
findings. The check found and fixed 20 problems, most of them in how real-world inputs are handled (Excel CSVs,
P6 dates, shipped donors, table PDFs, catalog sheets). 15 external facts and figures were re-checked against their
sources; all hold, with two caveats recorded (lead times vary by equipment class; PwC's portfolio examples are not
equipment swaps). The Claude API request was aligned with Anthropic's current docs.

## 1. What was run

| Check | Command | Result |
|---|---|---|
| Unit and robustness tests | `python3.11 / 3.12 / 3.13 -m unittest discover -s tests` | 39 tests, OK on all three (34 at the first pass, 5 added in the addendum) |
| Independent re-derivation | `python tests/independent_check.py` | 152 values, 0 disagreements |
| Sensitivity of that check | same script with a 2% error injected into full-load amps, then a 3-day shift injected into the slip forecast | both caught (exit code 1, mismatches listed) |
| MCP over stdio | `python tests/mcp_smoke.py` | 3 tools listed and called; bad path returns a clear error, no crash |
| MCP over HTTP | `python -m gearshift.server --http --port 8765` + MCP streamable-HTTP client | tools listed with read-only annotations; `screen_donors` returned TX-B3 |
| README commands | `demo`, `radar`, `screen --data data/portfolio_heldout ...`, `twin ...` | all ran; outputs match the README tables |
| Packaging | `pip install --no-build-isolation --no-deps -e .` | `gearshift` and `gearshift-mcp` entry points installed and run |
| Lint | `ruff check gearshift tests --select E,F,W,B --ignore E501` | no findings (6 style findings fixed) |
| Run from another folder | `cd /tmp && python -m gearshift radar` | finds the bundled demo data |
| Real-format PDFs | two table-style datasheet PDFs rendered with Chrome, then `twin_check` | 2-column table: PASS, all fields read, page cited. Stacked table: values read across lines; NEEDS_HUMAN because that sheet has no BIL, fluid, size or weight (correct) |
| Reports | `report.html`, `heldout.html` opened in headless Chrome | render correctly, no console errors |

## 2. Independent re-derivation

`tests/independent_check.py` recomputes, without using GearShift's helpers: slip percentiles
(Python `statistics` instead of our `quantile`), P50/P90 arrival dates, float, risk, delay cost and spare days for
every unit in both portfolios; fault current and full-load amps by hand for six transformer/switchgear pairings;
and, for every donor option, arrival dates, days of delay removed, the donor site's shortfall and the swap value.

Hand checks of the headline numbers:

* 2,500 kVA at 480 V: I_FL = 2,500,000 / (1.732 x 480) = 3,007 A.
* TX-B1 (tested 4.50%): 3,007 / 0.045 = 66.8 kA, above 65 kA, so FAIL.
* TX-B3 (5.75% nominal less 7.5%: 5.319%): 3,007 / 0.05319 = 56.5 kA, so PASS.
* 3,000 kVA TX-X1 (5.319%): I_FL 3,608 A, fault current 67.8 kA.
* TX-A2: promised ship 2027-05-24 + P50 slip 7 days + 7 days transit = 2027-06-07; need 2027-03-01, so 98 days late.
  The P90 slip of 34 days comes from 12 past orders (28 + 0.9 x (35 - 28) = 34.3).

## 3. Problems found and fixed

| # | Problem | Fix | Test |
|---|---|---|---|
| 1 | `screen_donors` crashed when a donor was already shipped (no ship dates in the forecast) | Shipped units carry their ship date; redirect timing uses it | `test_shipped_donor_is_screened` |
| 2 | Excel CSVs failed: UTF-8 BOM, `Project ID` style headers, `$375,000` costs | Headers normalised, BOM ignored, money cleaned, missing columns named in the error | `test_excel_style_csv` |
| 3 | A unit with no promised ship date crashed Slip Radar | Marked `UNKNOWN` with "ask the vendor for a date" | `test_missing_promised_date_is_unknown_not_a_crash` |
| 4 | P6-style dates (`01-Mar-27`) crashed | Common export formats read; ambiguous slash dates refused with file and row | `test_p6_dates_and_ambiguous_dates` |
| 5 | A unit late only at P90 made every donor "not worth it" | Valued on P90 delay risk removed, and labelled as such | `test_at_risk_unit_is_valued_on_p90` |
| 6 | Catalog lines ("75, 150 ... 2500 kVA"; "4160, 12470, 13200, 13800 V") were read as one unit's rating | Lists and ranges of values are ignored | `test_catalog_list_is_not_read_as_a_rating` |
| 7 | Dual cooling rating "2500/2800 kVA" read as 2800 | Base (self-cooled) rating used and noted | `test_dual_cooling_rating_uses_base_rating` |
| 8 | PDF tables with label and value on separate lines were missed | Read across the two lines, both cited, confidence 0.7 | `test_label_and_value_on_separate_lines` |
| 9 | Unit-less voltages ("13800 Delta", "Primary Voltage: 13800") were missed | Read in those labelled forms only | `test_voltage_formats`, `test_table_style_datasheet` |
| 10 | A transformer sheet that mentions its switchgear was classed as switchgear | Type scored from title and keywords | `test_type_detection_uses_title` |
| 11 | Switchgear sheet checked against a transformer spec gave a misleading FAIL | Returns NEEDS_HUMAN: inputs do not match | `test_type_mismatch_asks_a_person` |
| 12 | The tool would open any existing file path (e.g. `/etc/hostname`) | Only `.pdf/.txt/.md` documents up to 25 MB are opened | `test_only_document_files_are_opened` |
| 13 | LLM request sent `temperature`, which Claude API version 2026-10-21 rejects (and some OpenAI reasoning models too) | Removed (optional for OpenAI-compatible servers); API version set to 2026-10-21; `max_tokens` 8000 because thinking tokens count toward it; cut-off answers recorded | `test_anthropic_request_and_parsing`, `test_openai_compatible_request_and_fenced_json` |
| 14 | Network errors other than URLError (e.g. connection reset) could crash a run | All network errors recorded in `run_stats`, run continues | `test_api_error_is_recorded_not_raised`, `test_unreachable_api_is_recorded_not_raised` |
| 15 | With no impedance tolerance in the spec, nominal impedance was used (not worst case) | Default 7.5% (liquid-filled) or 10% (dry-type) applied, flagged, confidence lowered | `test_default_tolerance_when_spec_is_silent` |
| 16 | A spec missing a headline requirement (e.g. no kVA line) passed silently | Listed in `spec_gaps`, stated in the summary, confidence lowered | covered by `test_raw_text_inputs_and_no_system_context` |
| 17 | Older MCP SDKs without tool annotations would fail at start-up; no remote transport | Decorator falls back; `--http` streamable-HTTP mode added | HTTP run in section 1 |
| 18 | `python -m gearshift serve` passed its own arguments to the server's parser | Fixed | manual run |
| 19 | Awkward wording ("found not provided, required must be provided"; "4.5 %") | "Seismic certification: not provided (the spec requires it)"; "4.5%" | visual check |
| 20 | Lint: ambiguous names, an unused variable, a closure inside a loop | Fixed | `ruff` clean |

Data files were not changed; all demo and held-out results are the same as before the fixes.

## 4. Facts and figures re-checked

| Claim (where used) | Status | Source |
|---|---|---|
| Fault current at a transformer secondary = I_FL x 100 / %Z; infinite bus is the conservative worst case (code, README) | Confirmed | IAEI: https://iaeimagazine.org/2018/july-august-2018/short-circuit-calculations-using-transformer-and-source-impedance/ ; Kopperfield: https://www.kopperfield.com/fault-current-calculator/tool |
| NEC 110.9: interrupting rating at least the available current; SCCR at least the available fault current (README, pitch) | Confirmed | https://iaeimagazine.org/issue/january2020/fault-current-or-short-circuit-current-that-is-the-question/ |
| Impedance tolerance +/-7.5% (demo specs, default) | Confirmed by a manufacturer FAQ (the IEEE text itself is paywalled) | Schneider Electric: https://www.se.com/us/en/faqs/FA383793 |
| 10% tolerance convention for UL dry-type (default for dry units) | Confirmed | Kopperfield (above) |
| 95 kV BIL for 15 kV class, 30 kV BIL for 480 V class (demo datasheets) | Confirmed | Eaton pad-mounted guide: https://eaton.com/content/dam/eaton/products/design-guides---consultant-audience/canada/cag/eaton-pad-mounted-transformers-consulting-application-guide-tb01909001e-tab-17-ca08104001e-ca.pdf |
| 5.75% is a usual nominal impedance for this size (demo data) | Consistent | e.g. a university 15 kV pad-mount ordering spec lists "5.75% Impedance or manufacturer's standard": https://docs.gato.txst.edu/141375/26_12_19-15KV%20Pad-Mounted-Liquid-Filled-Med-Volt-Transformers.pdf |
| 15 kV switchgear 52-80 weeks in 2026 (README) | Confirmed. Note: lead times vary a lot by class; one Q3 2026 benchmark has 1,501-3,000 kVA MV transformers near 24 weeks, so the README quotes switchgear only | https://www.industrialsage.com/switchgear-lead-times-2026/ |
| $14.2M per month of delay for a 60 MW AI site (data, pitch) | Confirmed ($10.8M lease, $2.2M labour/overhead, $1.2M penalties) | https://kaizen.com/us/insights-us/america-data-center-missing-dates/ |
| One-year delay on 100 MW defers $1B+ for an AI model provider (pitch) | Confirmed | Accenture PDF in README sources |
| PwC: specs changed after long-lead orders; a portfolio layer across sites (README) | Confirmed (pages 2 and 10). PwC's own portfolio examples are demand response and hardware refresh, not equipment swaps; we cite it only for cross-site optimisation | PwC PDF in README sources |
| Kaya: "Switchgear in 15 to 20 weeks", "Most teams are quoted 52 to 80 weeks" (pitch) | Confirmed as Kaya's own marketing claim | https://usekaya.ai/products/atlas |
| Default LLM `claude-haiku-5-5`, listed from $0.10 / $0.50 per million input / output tokens | Confirmed | https://platform.claude.com/docs/en/models/overview |
| Claude API version 2026-10-21 is the latest and removes `temperature`; 2023-06-01 still listed | Confirmed; code updated | https://platform.claude.com/docs/en/api/versioning |
| MCP Python SDK 2.x renamed FastMCP to MCPServer; `pip install mcp` gives 2.x | Confirmed; server supports both | https://py.sdk.modelcontextprotocol.io/migration/ |
| MCP Inspector usage `npx @modelcontextprotocol/inspector <command> <args>` | Confirmed (needs a recent Node.js 22+) | https://modelcontextprotocol.io/docs/tools/inspector |

## 5. Hackathon page re-checked

Devpost (https://kaya-ai-grand-challenge.devpost.com/, copy fetched 8 Dec 2026):

* Deadline still shown as "by Sunday, December 6, 2026", with no extension notice on the page. The team was told
  the deadline is extended to end of day 8 December: keep that message (email / Discord screenshot) in case of a
  question.
* Judging criteria: Accuracy, Customer value, Trustworthiness ("Sources cited, sensible confidence scores, nothing made
  up"), Build quality. No weights on Devpost; the 40/30/20/10 split appears only in another team's README, so it is
  treated as unconfirmed.
* Submit: track, challenge and division; repo link with README; demo video up to 5 minutes; pitch deck of 8 to 10
  slides; names and affiliations of all members.
* Finale: 17 December 2026 in Mumbai for the top 10.

## 6. Not verified here, and how to check it on your machine

| Item | Why not here | How to check (2 minutes each) |
|---|---|---|
| Live Claude / OpenAI calls | no internet from the sandbox; tested against local mocks of both APIs | `ANTHROPIC_API_KEY=... python -m gearshift twin --candidate <messy datasheet.pdf> --spec <spec> --connected <switchgear sheet>`, then look at `run_stats` (`llm_calls`, tokens, `llm_errors`) and fill in the README cost/time rows |
| MCP SDK 1.x | only 2.3.0 installed | `pip install "mcp<2"` in a spare venv, then `python tests/mcp_smoke.py` |
| MCP Inspector, Claude Desktop | no browser session or internet | commands in the README |
| Python 3.10 | not installed | `python3.10 -m unittest discover -s tests` |
| Your real manufacturer PDFs | not available here | `python -m gearshift twin --candidate <pdf> --spec <spec> --html twin.html`, open the report and check each cited line against the PDF |

## 7. Files changed since the first zip

* Code: `gearshift/__main__.py`, `docs.py`, `extract.py`, `llm.py`, `report.py`, `screen.py`, `server.py`,
  `slip_radar.py`, `twin_check.py`
* Tests: `tests/test_gearshift.py` (variable rename only), new `tests/test_robustness.py`, new `tests/independent_check.py`,
  new `tests/fixtures/` (real-format excerpts, see section 8)
* Docs: `README.md`, `docs/DATA_FORMAT.md`, `docs/PITCH.md`, new `docs/VERIFICATION.md`, `.gitignore`
* Regenerated: `report.html`, `heldout.html`
* Added in the evidence pack: `.github/workflows/tests.yml`, `examples/`, `docs/SUBMISSION.md`; changed
  `gearshift/slip_radar.py` and `gearshift/screen.py` (fix 26)
* Unchanged: everything under `data/`, `requirements.txt`, `pyproject.toml`, `tests/mcp_smoke.py`

## 8. Addendum (8 Dec, about 16:30 IST): proposed dataset, Schneider RM6 catalog 2022

**What it is.** Schneider Electric's catalog for the RM6 gas-insulated ring main unit, a medium-voltage (up to 24 kV)
switchboard for secondary distribution, written to IEC standards. Page 28 is the "General characteristics" table:
rated voltage 12 / 17.5 / 24 kV, power-frequency and lightning-impulse withstand levels, internal arc 20 kA 1 s,
seismic class. Currents (200 / 400 / 630 A), short-time withstand (12.5 to 25 kA, 1 s or 3 s), dimensions and weights
are on later pages, mostly as option lists for the whole range.
Source: https://download.se.com/files?p_Doc_Ref=RM6_Cat_2022&p_File_Name=RM6+Catalog+2022.pdf&p_enDocType=Catalog

**Verdict: genuine, but not a fit for GearShift's checks.**

* Different equipment and position: an MV ring main unit sits upstream of the transformer; GearShift's system checks
  are for pad-mount transformers feeding 480 V switchgear (fault current set by the transformer).
* Different standard: IEC ratings (short-time withstand for 1 or 3 s) instead of the ANSI/UL/NEC ratings used on US
  data center jobs (SCCR / interrupting rating at 480 V, NEC 110.9 and 110.10).
* A catalog describes a product family, not one unit; most values are option lists. GearShift deliberately does not
  pick a value from such lists, so a catalog page returns NEEDS_HUMAN (tested with an RM6-style excerpt).
* It is a copyrighted catalog: link to it, do not commit the PDF to a public repo.

**Better public alternatives (checked and used as test fixtures):**

| Document | What it gives | Link |
|---|---|---|
| Oklahoma State University Engineering Guidelines, Appendix F (updated 11/1/2022) | 18 real Eaton pad-mount transformer outline-drawing data blocks: kVA, HV 12470D 95 kV BIL, LV 480Y/277 or 208Y/120 30 kV BIL, %IZ, weight; includes 2000 and 2500 kVA 480Y/277 units at 5.75% | https://fm.okstate.edu/energy-services/site-files/docs/engineeringguidelines/appendix-f.pdf |
| Texas State University Section 26 12 19 (15 kV pad-mounted transformers, rev. April 2019) | a real spec section: 12,470 Delta 95 kV BIL primary, 5.75% impedance or manufacturer's standard, 30 kV LV BIL, FR-3 fluid | https://docs.gato.txst.edu/141375/26_12_19-15KV%20Pad-Mounted-Liquid-Filled-Med-Volt-Transformers.pdf |
| Square D Power-Zone 4 low-voltage switchgear (Schneider, US) | ANSI/UL switchgear rating options: 1600-6000 A, short-circuit ratings 42 / 65 / 85 / 100 kA and up to 200 kA | https://www.productinfo.schneider-electric.com/6037ct9901powerzone4/6037ct9901-power-zone-4-catalog/6037CT9901%20Power-Zone%204%20Catalog/English/6037CT9901%20Power-Zone%204%20(bookmap)_0000769460.xml/$/TechnicalOverview-166FE10A |

End-to-end on the real formats: the Eaton 2500 kVA block against the Texas State section passes with a 65 kA
switchgear sheet (56.5 kA available) and fails with a 42 kA sheet; the summary notes that the spec leaves kVA and
secondary voltage to the project.

**Parser fixes made for these real formats**

| # | Problem | Fix | Test |
|---|---|---|---|
| 21 | Commas inside numbers ("12,470", "13,800 V") split the line and gave wrong voltages | Thousands separators are kept | `test_thousands_separators_in_voltages` |
| 22 | "12470D", "12,470 Delta 95KV BIL primary" not read (BIL on the same line blocked the whole segment) | Only values next to "BIL" are treated as insulation levels; "D" suffix read as delta | `test_university_spec_section`, `test_eaton_outline_drawing_block` |
| 23 | "%IZ" impedance and fluid named only as "FR3" were missed | Both recognised | `test_eaton_outline_drawing_block` |
| 24 | "5.75% Impedance or manufacturer's standard" would have been an exact, hard requirement | Read as 5.75% +/-7.5%, and a miss is a deviation for the engineer, not a failure | `test_university_spec_section` |
| 25 | Slash option lists ("12 / 17.5 / 24 kV", "400/630 A") could yield one of the options as the rating | Ignored as catalog values; dual kVA ratings still read | `test_iec_catalog_option_lists_are_not_guessed` |

Demo and held-out results are unchanged; the independent re-derivation still shows 0 disagreements.

## 9. Evidence pack (8 Dec, about 17:30 IST)

* `.github/workflows/tests.yml`: runs the tests, the independent re-derivation, the MCP smoke test and the demo on
  Python 3.11, 3.12 and 3.13 on every push. Uses `actions/checkout@v6` and `actions/setup-python@v6`, the Node 24
  versions: GitHub runners switched JavaScript actions to Node 24 by default on 16 June 2026 and removed Node 20 on
  23 September 2026 (https://github.blog/changelog/2026-09-24-node-20-is-no-longer-available-in-github-actions/).
  YAML validated here and every step run locally; the GitHub run itself can only be seen once the repo is pushed.
* Every command in `examples/README.md` was re-run, writing to a temporary folder, and compared with the saved
  files: all 11 outputs (6 JSON, 5 HTML) are identical apart from timings. Every claim in `docs/SUBMISSION.md` was
  checked against the saved results and the tests (for example TX-B3 removes 98 days at P50 and still covers the
  need date at P90).
* `examples/`: saved outputs and HTML reports from real runs, plus screenshots (see `examples/README.md`).
* `docs/SUBMISSION.md`: Devpost draft text and final checklist.
* Fix 26: `slip_radar` printed the machine's absolute data path in its JSON; it now shows a path relative to the
  working folder (documents are still read from the absolute path, so running from any folder works).
* Devpost rules re-checked: any AI model or framework is allowed if the models and cost per run are named; all work
  must be original and created during the hackathon; teams of 2 to 4 (no solo entries); a working repo and a demo
  video are required for eligibility. https://kaya-ai-grand-challenge.devpost.com/rules
* Devpost re-checked on 8 Dec (page copy from 06:59 UTC): the overview and rules pages still show Sunday
  6 December 2026 as the Round 1 close, with no time, no time zone and no extension notice. The overview shows a
  "Start late project" link with no details. The extension is known only from the organisers' message.
