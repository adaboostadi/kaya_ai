# GearShift: find the switchgear you already own

**Kaya AI Grand Challenge, Edition 2 · Track 03: Vertical Agents · [Students / Professionals] division**
**Team [name]:** [Name 1] ([college/company]), [Name 2] ([college/company])

Long-lead power equipment now takes most of a year or more to arrive: 2026 procurement data puts 15 kV
medium-voltage switchgear at 52 to 80 weeks ([source](https://www.industrialsage.com/switchgear-lead-times-2026/)).
When one unit slips, a project waits, and waiting costs millions per month. Meanwhile the same owner often has a
unit that *looks* identical sitting in a yard for another site whose schedule has slipped.

Moving that unit is fast. Moving the **wrong** one is dangerous: a transformer that matches on kVA and voltage can
still push more fault current into the receiving switchgear than it is rated for. Every part passes its own
review; the system fails.

GearShift is a suite of MCP specialists Amber can call to answer one question safely:
**"Which unit we already own can cover this late one, and is it really safe in that slot?"**

## The specialists

| Tool | Question it answers | Output |
|---|---|---|
| `slip_radar` | Across every project, which units will arrive late, and which have spare time? | P50/P90 arrival from each vendor's own slip history, float vs need date, risk, delay cost, donor candidates. Cites CSV rows. |
| `twin_check` | Can unit X safely stand in for slot Y? | Verdict `PASS / CONDITIONAL / FAIL / NEEDS_HUMAN`, confidence, every spec requirement vs the datasheet, plus **system checks** in the receiving slot: available fault current vs short-circuit rating, ampacity, voltage. Shows the math. Cites document, page and line. |
| `screen_donors` | For this late unit, which donors work, and what happens to their own site? | Ranked options `PROPOSE / PROPOSE_WITH_CONDITIONS / HOLD / NOT_WORTH_IT / BLOCKED`, days and dollars saved, whether the donor's site stays covered. Always needs human approval. |

Each specialist works on its own and they share one JSON shape: `slip_radar` output feeds `screen_donors`, which calls `twin_check` for every donor.

## The demo in one picture

Site A's transformer **TX-A2** is forecast **98 days late** at P50 (vendor's own history: 12 past orders).
`screen_donors` checks four units with spare time:

| Donor | Looks like a twin? | Result | Why |
|---|---|---|---|
| **TX-B3** (Site B, in fabrication) | yes | **PROPOSE** | Arrives 31 days before need, removes all 98 days; Site B stays covered by taking TX-A2 instead (40 days to spare at P90). |
| TX-B1 (Site B, in storage) | **yes: same 2,500 kVA, 13.8 kV to 480Y/277 V** | **BLOCKED** | Tested impedance 4.5% puts **66.8 kA** into Site A's 65 kA switchgear. Fine at Site B (85 kA gear), unsafe at Site A. |
| TX-C2 (Site C, in storage) | no | BLOCKED | 12.47 kV primary; Site A needs 13.8 kV. |
| TX-A1 (Site A, in storage) | yes | NOT WORTH IT | Just moves the delay: its own slot would then be 139 days late. |

Fault-current math (shown in every result, and the standard infinite-bus formula
[I_SC = I_FL x 100 / %Z](https://iaeimagazine.org/2018/july-august-2018/short-circuit-calculations-using-transformer-and-source-impedance/)):
`I_FL = 2,500 kVA x 1000 / (1.732 x 480 V) = 3,007 A; I_SC = 3,007 A / 0.045 = 66.8 kA > 65 kA`.

## Quick start (5 minutes)

```bash
python -m venv .venv && source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt                          # mcp + pypdf; core logic is pure Python
python -m unittest discover -s tests -v                  # 39 tests, no API key or network needed
python tests/independent_check.py                        # re-derives 152 reported numbers a second way
python -m gearshift demo --html report.html              # screens the demo portfolio, open report.html
```

Tested on Python 3.11, 3.12 and 3.13 (3.10+ expected to work).

Other commands:

```bash
python -m gearshift radar                                       # every unit: P50/P90, float, risk, donors
python -m gearshift screen --data data/portfolio_heldout --unit SWGR-X1 --as-of 2026-12-08 --html heldout.html
python -m gearshift twin --candidate path/to/datasheet.pdf --spec path/to/spec_section.pdf \
                         --connected path/to/downstream_switchgear.pdf --html twin.html
```

### Run as an MCP server (how Amber connects)

```bash
python -m gearshift.server                         # stdio transport (local clients, Claude Desktop)
python -m gearshift.server --http --port 8000      # streamable HTTP at http://127.0.0.1:8000/mcp (remote agents)
python tests/mcp_smoke.py                          # starts the server, lists and calls every tool
npx @modelcontextprotocol/inspector python -m gearshift.server   # try the tools in a browser (needs a recent Node.js 22+)
```

Claude Desktop / any MCP client config:

```json
{
  "mcpServers": {
    "gearshift": {
      "command": "/ABSOLUTE/PATH/TO/.venv/bin/python",
      "args": ["-m", "gearshift.server"],
      "env": { "PYTHONPATH": "/ABSOLUTE/PATH/TO/gearshift", "ANTHROPIC_API_KEY": "optional" }
    }
  }
}
```

All three tools carry MCP read-only annotations (`read_only_hint: true`, `destructive_hint: false`): they read
documents and return JSON, and never order, ship or email anything. Tested with the MCP Python SDK 2.x
(`MCPServer`) over stdio and streamable HTTP. The SDK 1.x import path (`FastMCP`) is kept for older installs.

## Bring your own inputs

* `twin_check` takes any datasheet and spec section as `.pdf`, `.txt`, `.md` or raw text. Pass the datasheet of the
  equipment wired to the slot (`connected_datasheets`) to turn on the system checks.
* Datasheet formats handled: table PDFs (label and value on one line or on two lines), unit-less voltages
  (`13800 Delta`, `12470D`, `12,470Y/7,200`, `480Y/277`), `%IZ` impedance, dual cooling ratings (`2500/2800 kVA` uses
  the base rating), kg and mm converted. Catalog lines that list options (`75, 150 ... 2500 kVA`, `12 / 17.5 / 24 kV`,
  `400/630 A`) are ignored rather than guessed from, so a catalog gives `NEEDS_HUMAN` instead of a made-up rating.
* Tested on real public US documents: Eaton pad-mount transformer outline data (Oklahoma State University
  engineering guidelines) and a university Section 26 12 19 transformer spec (Texas State). See
  [tests/fixtures](tests/fixtures/README.md).
* `slip_radar` / `screen_donors` take a folder of four CSVs, including Excel exports (BOM, `Project ID` style
  headers, `$375,000` costs, `01-Mar-27` dates). Column definitions: [docs/DATA_FORMAT.md](docs/DATA_FORMAT.md).
  Copy `data/portfolio_demo` and edit it.

## How it stays trustworthy

* **Every value cites its source:** document, page, line and the exact quote, or CSV file and row.
* **The AI never decides and never does math.** Ratings are read by deterministic parsers first. If a field is
  missing, an optional LLM pass may *point to* the line; code then checks the quote really exists in the document and
  parses the value itself. Invented quotes are rejected and listed in `rejected_llm_values` (tested).
* **Physics is plain code** in `gearshift/electrical.py`, re-derivable by hand, and shown in each result.
* **Conservative by design:** infinite-bus worst case; impedance at the low end of its tolerance unless a tested value
  is on file (the spec's tolerance, else a default of 7.5% for liquid-filled and 10% for dry-type units, flagged).
* **Confidence on every answer**, lowered for heuristics, split table rows, small samples, assumed tolerances and
  values within 3% of a limit.
* **Hands off when unsure:** missing critical data gives `NEEDS_HUMAN` with exactly what to ask the vendor for;
  a candidate that does not match the slot's equipment type is sent back to a person; minor deviations give
  `CONDITIONAL` and name the engineer of record as decision owner.
* **No hidden answers:** nothing about the sample data is hard-coded. The held-out portfolio (`data/portfolio_heldout`,
  different sites, vendors, equipment type and document formats) runs through the same code.
* **Safe to expose:** the tools only open document files (`.pdf/.txt/.md`, up to 25 MB) and make no network calls
  unless you turn on the optional LLM.

## Models, cost and speed

| Mode | Models | Cost per run | Response time |
|---|---|---|---|
| Default (sample data, typical datasheets) | none: deterministic parsers + math | $0 | measured on a laptop-class machine: `slip_radar` ~1 ms, `twin_check` ~2 ms, `screen_donors` on the demo portfolio ~9 ms |
| LLM fallback for messy documents | Claude Haiku 5.5 (`claude-haiku-5-5`) by default via `ANTHROPIC_API_KEY`, or any OpenAI-compatible model via `OPENAI_API_KEY` / `LLM_BASE_URL` + `LLM_MODEL` | At most 1 call per document, only for missing fields. Tokens are reported in `run_stats`. At Anthropic's listed starting price for Haiku 5.5 ($0.10 / $0.50 per million input / output tokens), a 4,000-token datasheet with 2,000 output tokens is about $0.0014. [Confirm with a real run.] | [measure with a real key] |
| Fully offline / private | any local open-weight model behind an OpenAI-compatible server (e.g. Ollama: `LLM_BASE_URL=http://localhost:11434/v1`) | $0 | [measure] |

Set `GEARSHIFT_NO_LLM=1` to force deterministic mode. Requests follow the current Claude API (version `2026-10-21`,
no `temperature`); the request and response handling is tested against a local mock of both APIs.

## Data

All projects, vendors, units, specs and datasheets are **fictional** and written by the team to mirror real
submittal formats (CSI-style spec sections, manufacturer data sheets; ratings follow standard practice, e.g. 95 kV
BIL for 15 kV class and 30 kV for 480 V class). Delivery histories are synthetic promised-vs-actual ship dates.
Delay cost per day is scaled from a public benchmark of about $14.2M per month for a 60 MW AI data center
(sources below). No client data is used.

| Dataset | What it tests |
|---|---|
| `data/portfolio_demo` | Transformer late at Site A; look-alike donor with low impedance; voltage mismatch; donor that only moves the delay |
| `data/portfolio_heldout` | Switchgear late at Site X; different document formats (kg, "480VAC", "190in W x 70in D"); short-circuit, ampacity and seismic failures; a datasheet missing its short-circuit rating |

## Results

`python -m unittest discover -s tests -v` checks every case below (and the real-document cases in
`tests/fixtures`); `python tests/independent_check.py` re-derives
all dates, forecasts, fault currents and swap values with separate code (152 values, 0 disagreements).

| Case | Expected | GearShift |
|---|---|---|
| TX-B1 into Site A slot | FAIL: 66.8 kA > 65 kA | FAIL, conf 0.95 |
| TX-B1 into its own Site B slot | PASS (85 kA gear) | PASS, conf 0.95 |
| TX-B3 into Site A slot | PASS: 56.5 kA at minimum impedance | PASS, conf 0.95 |
| TX-C2 into Site A slot | FAIL: primary voltage | FAIL, conf 0.95 |
| SWGR-Y2 into Site X slot | FAIL: 65 kA < 67.8 kA available | FAIL, conf 0.95 |
| SWGR-Y3 into Site X slot | FAIL: 3,200 A bus < 3,608 A | FAIL, conf 0.95 |
| SWGR-Z1 into Site X slot | PASS | PASS, conf 0.8 (TX-X1's voltages are read from one combined line) |
| SWGR-Z2 into Site X slot | FAIL: no seismic certification | FAIL, conf 0.95 |
| SWGR-Z3 into Site X slot | NEEDS_HUMAN: no short-circuit rating | NEEDS_HUMAN, conf 0.4 |
| Invented LLM quote | rejected | rejected |

Full verification record: [docs/VERIFICATION.md](docs/VERIFICATION.md).

## Limits (honest)

* Screening, not an engineering study: infinite-bus fault current only (no utility, motor or cable contribution),
  no protection coordination or arc-flash study. The engineer of record signs off.
* Transformers and switchgear only. Generators, UPS and ATS withstand ratings are next.
* Forecasts are as good as the delivery history; sample size and fallback are shown on every unit.
* Delay cost assumes the late unit is on the critical path.
* One-for-one swaps only in Round 1.
* The LLM fallback was tested against local mocks of the Anthropic and OpenAI APIs, not the live services.
* Scanned PDFs without a text layer return `NEEDS_HUMAN` (no OCR yet).

## Round 2: the Rebalancer

Optimise across the whole portfolio instead of one late unit: chains of swaps, cost of delay per site, freight and
re-testing costs; draft the PO changes and transfer notes for approval; re-plan automatically as new slips arrive.

## Sources

* Delay cost benchmark ($14.2M per month, 60 MW): https://kaizen.com/us/insights-us/america-data-center-missing-dates/
* One-year delay on a 100 MW AI data center defers $1B+ revenue: https://www.accenture.com/content/dam/accenture/final/accenture-com/document-fy26/q4/Accenture-Data-Centre-PoV-2026-v5.pdf
* Lead times (15 kV switchgear 52-80 weeks, 2026): https://www.industrialsage.com/switchgear-lead-times-2026/
* Delivery breaks at the seams (specs changed after long-lead orders; portfolio layer across sites): https://www.pwc.com/us/en/industries/energy-utilities-resources/library/full-stack-data-center-orchestrator.pdf
* NEC 110.9 / SCCR must meet available fault current: https://iaeimagazine.org/issue/january2020/fault-current-or-short-circuit-current-that-is-the-question/
* Infinite-bus formula and why it is conservative: https://iaeimagazine.org/2018/july-august-2018/short-circuit-calculations-using-transformer-and-source-impedance/
* AIC (NEC 110.9) vs SCCR (NEC 110.10), FLA and AFC formulas, 10% dry-type tolerance: https://www.kopperfield.com/fault-current-calculator/tool
* Impedance margin of error +/-7.5%: https://www.se.com/us/en/faqs/FA383793
* Standard BIL by voltage class (15 kV: 95 kV, 1.2 kV: 30 kV): https://eaton.com/content/dam/eaton/products/design-guides---consultant-audience/canada/cag/eaton-pad-mounted-transformers-consulting-application-guide-tb01909001e-tab-17-ca08104001e-ca.pdf
* Claude model IDs and API versions: https://platform.claude.com/docs/en/models/overview and https://platform.claude.com/docs/en/api/versioning
* MCP Python SDK v2 (FastMCP renamed MCPServer): https://py.sdk.modelcontextprotocol.io/migration/
