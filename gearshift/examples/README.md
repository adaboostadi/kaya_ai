# Example outputs (evidence)

Saved outputs from real runs, so reviewers can see what each specialist returns without installing anything.
All were produced from this repo with `GEARSHIFT_NO_LLM=1` (deterministic mode, no API key).

| File | What it shows | Command that produced it |
|---|---|---|
| `slip_radar_demo.json` | Every unit in the demo portfolio: P50/P90 arrival from vendor history, float, risk, delay cost, donors | `python -m gearshift radar` |
| `screen_donors_demo.json`, `report_demo.html` | TX-A2 is 98 days late: TX-B3 proposed, TX-B1 blocked (66.8 kA into 65 kA gear), TX-C2 blocked (voltage), TX-A1 not worth it | `python -m gearshift screen --unit TX-A2 --html examples/report_demo.html` |
| `screen_donors_heldout.json`, `report_heldout.html` | Held-out portfolio (switchgear, different formats): SWGR-Z1 proposed, three blocked for different reasons, SWGR-Z3 on hold for missing data | `python -m gearshift screen --data data/portfolio_heldout --unit SWGR-X1 --as-of 2026-12-08 --html examples/report_heldout.html` |
| `twin_check_lookalike_TX-B1.json`, `twin_lookalike_TX-B1.html` | The look-alike transformer, with the fault-current math and every cited line | `python -m gearshift twin --candidate data/portfolio_demo/datasheets/TX-B1.txt --spec data/portfolio_demo/specs/SITE-A_26-12-19_transformers.txt --connected data/portfolio_demo/datasheets/SWGR-A2.txt --html examples/twin_lookalike_TX-B1.html` |
| `twin_check_real_docs_65kA.json`, `twin_real_docs_65kA.html` | Real public documents: an Eaton 2500 kVA outline-drawing data block against a real university spec section, with 65 kA switchgear: PASS | `python -m gearshift twin --candidate tests/fixtures/eaton_outline_2500kva.txt --spec tests/fixtures/txstate_26_12_19_excerpt.txt --connected tests/fixtures/lv_switchgear_65ka.txt --html examples/twin_real_docs_65kA.html` |
| `twin_check_real_docs_42kA.json`, `twin_real_docs_42kA.html` | Same unit with 42 kA switchgear: FAIL, 56.5 kA available | same command with `lv_switchgear_42ka.txt` |
| `test_run_log.txt` | Full output of the 39 tests, the independent re-derivation (152 values, 0 disagreements) and the MCP smoke test | `python -m unittest discover -s tests -v`, `python tests/independent_check.py`, `python tests/mcp_smoke.py` |
| `screenshots/` | The HTML reports above as images, for the deck and the Devpost gallery | headless Chrome |

The GitHub Actions workflow in `.github/workflows/tests.yml` re-runs the tests, the independent re-derivation, the
MCP smoke test and the demo on Python 3.11, 3.12 and 3.13 on every push.
