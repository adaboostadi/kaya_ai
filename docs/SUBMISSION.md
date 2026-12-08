# Devpost submission: draft text and final checklist

Replace everything in [square brackets]. Keep claims exactly as measured.

## Form fields

* **Project name:** GearShift
* **Tagline:** Finds long-lead power equipment you already own on another project, and checks it is safe to swap in,
  before a late transformer stalls a data center.
* **Track and challenge:** Track 03: Vertical Agents, [challenge name exactly as the form lists it]. Specialists: schedule and delivery risk
  (Slip Radar), spec and submittal compliance plus system fit (Twin Check), and a new one: donor screening across a
  portfolio (screen_donors).
* **Division:** [Students]
* **Team:** [Name 1, college], [Name 2, college]
* **Repo:** [https://github.com/USER/REPO]
* **Video (5 min max, YouTube unlisted):** [link]
* **Deck (8-10 slides, PDF):** [upload]
* **Built with:** python, mcp (Model Context Protocol), pypdf, github-actions, [claude-haiku-5-5 if you ran the LLM fallback]

## Project story

**Inspiration.** Transformers and switchgear for data centers now take most of a year or more to arrive. When one
unit slips, the site waits, at a cost benchmarked around $14.2M per month for a 60 MW AI site. The same owner often
has an identical-looking unit sitting at another site whose schedule slipped. Moving it is fast; moving the wrong
one is dangerous.

**What it does.** Three MCP specialists Amber can call. Slip Radar forecasts every long-lead unit across all projects
with P50/P90 ranges from each vendor's own delivery history and finds units with spare time. Twin Check decides
whether a unit can safely stand in for a slot: every spec requirement against the datasheet, plus system checks in
the receiving slot (available fault current against the switchgear's short-circuit rating, ampacity, voltage).
screen_donors chains the two for a late unit and ranks the options, including whether the donor's own site stays
covered. In the demo, a transformer that matches on kVA and both voltages is blocked because its 4.5% impedance would
put 66.8 kA into 65 kA switchgear; a different donor removes all 98 days of delay.

**How we built it.** Python, MCP Python SDK (stdio and streamable HTTP), pypdf. Ratings are read by deterministic
parsers; an optional LLM may only point to a line, and code verifies the quote and parses the value. All electrical
math is plain, re-derivable code and appears in every result. [We used Claude as a coding and research assistant.]

**Challenges.** Real documents: PDF tables that split labels from values, unit-less voltages ("12470D"), catalog
pages listing options instead of one unit, Excel CSV exports and P6 date formats. Each became a test.

**Accomplishments.** 39 automated tests; a separate script re-derives 152 reported numbers with 0 disagreements;
a held-out portfolio with a different equipment type and document formats; real public documents (Eaton transformer
outline data, a university Section 26 12 19 spec) read correctly; every finding cites document, page and line.

**What we learned.** In procurement, "equivalent" is a property of the slot, not the product: the same transformer
passes at one site and is unsafe at another.

**What's next (Round 2).** The Rebalancer: portfolio-wide optimisation with chains of swaps and site-by-site delay
cost, drafted PO changes and transfer notes behind approval gates, live re-planning as slips arrive, and more
equipment types (generators, UPS, ATS).

**Models, cost and response time (required by the rules).** Default mode uses no model: $0, a few milliseconds per
call (slip_radar ~1 ms, twin_check ~2 ms, screen_donors ~9 ms on our machine). Optional fallback: Claude Haiku 5.5
(`claude-haiku-5-5`), at most one call per document and only for fields the parsers could not find. Measured on a
real datasheet: [N input tokens, M output tokens, S seconds, about $X].

## Evidence to point reviewers to

* `README.md`: setup, quick start, results table, limits, sources
* `docs/VERIFICATION.md`: everything that was checked, how, and what was fixed
* `examples/`: saved JSON outputs, HTML reports and screenshots from real runs
* `.github/workflows/tests.yml`: tests re-run on every push (green tick in the Actions tab)
* `tests/fixtures/README.md`: provenance of the real-document excerpts
* `docs/DATA_FORMAT.md`: how to bring your own portfolio

Add the tests badge at the top of README.md (replace USER/REPO):

```
![tests](https://github.com/USER/REPO/actions/workflows/tests.yml/badge.svg)
```

## Final checklist (do it from a different laptop or a private browser window)

- [ ] Devpost project created early (well before the deadline) to confirm the form still accepts entries: the page
      still shows 6 December and a "Start late project" link. If it refuses, message the organisers at once.

- [ ] Repo is public; README placeholders filled; badge shows "passing"
- [ ] Fresh clone: `pip install -r requirements.txt`, `python -m unittest discover -s tests`, `python -m gearshift demo --html report.html` all work
- [ ] Video is 5 minutes or less, plays when logged out, and shows the agent solving the example start to finish
- [ ] Deck has 8-10 slides and opens as PDF
- [ ] Every team member has accepted the Devpost invite (2-4 members; solo entries are not accepted)
- [ ] Models used and cost per run are stated (README and the story above)
- [ ] The extension message from the organisers is saved, since Devpost still shows 6 December
