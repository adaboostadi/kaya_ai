# Pitch deck outline (9-10 slides) and 5-minute video script

Numbers below come from the demo data (fictional) unless a source is named. Cite the sources in the deck footer;
every external number here was re-checked on 8 Dec 2026 (see docs/VERIFICATION.md).

## Deck

1. **Title.** GearShift: find the switchgear you already own. Team, college, Track 03, division.
   One line: "MCP specialists Amber calls when long-lead power gear slips."
2. **The problem.** Transformers and switchgear take the better part of a year or more. One benchmark puts
   delay at about $14.2M per month for a 60 MW AI site (Kaizen); a one-year delay on 100 MW defers $1B+ (Accenture).
   Visual: Site A, transformer TX-A2, forecast 98 days late, $36.75M at stake.
3. **The opportunity nobody tracks.** The same owner has units sitting at sites whose schedules slipped
   (Site B: utility energization moved 6 months). Today these swaps are found by phone and spreadsheet, if at all.
4. **The trap.** TX-B1 matches TX-A2 on kVA and both voltages. Its tested impedance is 4.5% instead of 5.75%.
   Into Site A's 65 kA switchgear it would deliver 66.8 kA. Show the one-line math. "Every part passes its own
   review; the system fails." (NEC 110.9: interrupting rating must meet available fault current.)
5. **GearShift: three specialists, one JSON shape.** Diagram: Slip Radar (who is late, who has spare time) ->
   screen_donors -> Twin Check (spec layer + system layer). MCP, read-only, callable one by one.
6. **Demo result.** Screenshot of report.html: TX-B3 proposed (removes 98 days, Site B still covered),
   TX-B1 blocked (66.8 kA > 65 kA), TX-C2 blocked (12.47 kV), TX-A1 not worth it (moves the delay).
7. **Why Amber can trust it.** Line-and-page citations; the LLM only points to lines and code verifies the quote;
   physics in plain code with the math shown; confidence on every answer; NEEDS_HUMAN with what to ask for;
   never orders or ships.
8. **Accuracy on data it never saw.** Held-out portfolio: different sites, vendors, equipment type and document
   formats. Table: 9 of 9 expected verdicts plus the invented-quote test; 152 reported numbers re-derived by
   separate code with 0 disagreements; real Eaton transformer data and a real university spec read correctly. A few milliseconds per call,
   $0 without an LLM; optional LLM fallback; can run fully offline.
9. **Customer value and fit with Kaya.** Users: owner's OFCI / supply-chain lead, GC procurement manager.
   Plugs into what Kaya already tracks (OFCI equipment, schedules, submittals). One swap in the demo is worth
   $36.75M of avoided delay. Kaya's site promises "Switchgear in 15 to 20 weeks"; GearShift adds
   "switchgear you already own."
10. **Round 2: the Rebalancer.** Portfolio-wide optimisation with swap chains and site-by-site cost of delay,
    drafted PO changes and transfer notes behind approval gates, live re-planning as slips arrive, more equipment
    types (generators, UPS, ATS), utility fault data.

## Video script (aim for about 4 minutes; limit is 5)

| Time | Screen | Say |
|---|---|---|
| 0:00-0:25 | Slide 2 | "Site A's transformer is 98 days late. At this site's cost of delay that is about $37M. Meanwhile, the same owner has transformers sitting in yards at sites that slipped." |
| 0:25-0:50 | Slide 4 | "Moving one is fast. Moving the wrong one is dangerous. This unit matches on kVA and voltage, but its lower impedance would push 66.8 kA into switchgear rated 65." |
| 0:50-1:10 | Slide 5 | "GearShift is three MCP specialists Amber can call: Slip Radar, Twin Check and screen_donors." |
| 1:10-1:40 | MCP Inspector or Claude Desktop: call `slip_radar` | Point at TX-A2: P50/P90 from the vendor's own 12 past orders, 98 days late, and the donors with spare time. |
| 1:40-2:30 | Call `screen_donors`, then open report.html | Walk the four donors. Open TX-B1's evidence: the fault-current math and the exact lines it came from. Show TX-A1 rejected because it only moves the delay. |
| 2:30-3:00 | Terminal: `twin` on a PDF datasheet | "Any datasheet and spec, including PDFs. Every value cites page and line." |
| 3:00-3:30 | Held-out run | Switchgear case: three blocked for different reasons, one on hold because the datasheet has no short-circuit rating, so it asks a person. |
| 3:30-3:50 | Slide 7 | "The AI never decides and never does math. Invented quotes are rejected. Nothing is ever ordered or shipped." |
| 3:50-4:15 | Slides 9-10 | Value, fit with Kaya's OFCI tracking, and the Rebalancer for Round 2. Close: "Find the switchgear you already own, safely." |

Recording tips: 1080p, enlarge the terminal font, close notifications, record each part separately and join them.

## Questions judges may ask

* **Isn't infinite bus too conservative?** On purpose: it is a screening worst case and the demo spec states it as the
  design basis. Real utility data and a full study are Round 2 and the engineer of record's job.
* **Where does the delivery history come from?** The owner's PO log or OFCI tracker, which Kaya already holds.
  Ours is synthetic; the sample size is shown on every forecast.
* **Scanned PDF?** No text layer means the tool says so and returns NEEDS_HUMAN. OCR is a next step.
* **Why not just expedite with the vendor?** A 50-week unit cannot be built in 3 weeks. The fastest unit is the
  one you already own.
* **Warranty, title, different legal entities per site?** Flagged in the next step for a person; drafting that
  paperwork is part of the Round 2 Rebalancer.
* **Other equipment?** Field catalog plus system rules per type. Generators, UPS and ATS withstand ratings are next.

## Judging criteria (weights as reported in another team's README; not confirmed on Devpost)

| Criterion | Where we show it |
|---|---|
| Accuracy | Deterministic parsing and math, held-out portfolio, real public datasheet and spec formats, 39 automated tests, independent re-derivation of 152 numbers, MCP smoke test |
| Customer value | Days and dollars of delay removed; donor site coverage checked |
| Trustworthiness | Citations, verified quotes, confidence, NEEDS_HUMAN, read-only tools |
| Build quality | One-command tests and demo, README, MCP server over stdio and HTTP, tested on Python 3.11-3.13 |
