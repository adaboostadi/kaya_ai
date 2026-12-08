"""MCP server: GearShift's specialists as tools that Amber (or any MCP client) can call.

Run:  python -m gearshift.server          (stdio transport)
All tools are read-only: they read documents and return JSON. Nothing is ordered, moved or sent.
Works with the MCP Python SDK 1.x (FastMCP) and 2.x (MCPServer).
"""
from __future__ import annotations

try:  # mcp >= 2.0
    from mcp.server.mcpserver import MCPServer as _Server
except ImportError:  # mcp 1.x
    from mcp.server.fastmcp import FastMCP as _Server

import argparse

from . import __version__
from . import screen as _screen
from . import slip_radar as _radar
from . import twin_check as _twin

INSTRUCTIONS = (
    "GearShift finds long-lead equipment the owner already has on another project and checks whether it can "
    "safely stand in for a late unit. Typical flow: call slip_radar to find late units and donors with spare "
    "time; call screen_donors for one late unit; call twin_check directly to compare any datasheet with any "
    "spec section. Every answer cites document lines or CSV rows, carries a confidence score, and sets "
    "needs_human when a person must decide. The tools never order, ship or email anything."
)

server = _Server(name="gearshift", instructions=INSTRUCTIONS)


def _read_only():
    try:
        from mcp.types import ToolAnnotations
    except ImportError:
        return None
    fields = getattr(ToolAnnotations, "model_fields", {})
    if "read_only_hint" in fields:
        return ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)
    return ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)


_RO = _read_only()


def _tool(name: str, description: str):
    """Register a read-only tool; older SDK versions without tool annotations still work."""
    try:
        return server.tool(name=name, description=description, annotations=_RO)
    except TypeError:
        return server.tool(name=name, description=description)


def _safe(tool: str, fn, **kw) -> dict:
    try:
        return fn(**kw)
    except (FileNotFoundError, ValueError, KeyError) as e:
        return {"tool": tool, "version": __version__, "error": f"{type(e).__name__}: {e}", "needs_human": True,
                "summary": "Could not run: check the paths and inputs."}


@_tool("slip_radar", (
    "Forecast arrival of every long-lead unit across a portfolio of projects and find units with spare time. "
    "Input: data_dir, a folder with projects.csv, equipment_register.csv, delivery_history.csv and optional "
    "lanes.csv (default: bundled demo data); as_of date (YYYY-MM-DD); donor_min_spare_days. Output: per unit "
    "P50/P90 arrival from the vendor's own slip history, float vs need-on-site date, risk "
    "(LATE / AT_RISK / ON_TRACK / IN_HAND), delay cost, and donor candidates, each citing CSV rows."))
def slip_radar(data_dir: str | None = None, as_of: str | None = None, donor_min_spare_days: int = 60) -> dict:
    return _safe("slip_radar", _radar.run, data_dir=data_dir, as_of=as_of, donor_min_spare_days=donor_min_spare_days)


@_tool("twin_check", (
    "Check whether one unit can safely stand in for another slot. Inputs: candidate_datasheet and slot_spec "
    "(file paths, .txt/.md/.pdf, or raw text); connected_datasheets: datasheets of equipment wired to the slot "
    "(for a transformer slot: the downstream switchgear; for a switchgear slot: the upstream transformer); "
    "optional equipment_type (transformer | switchgear) and base_dir for relative paths. Output: verdict "
    "PASS / CONDITIONAL / FAIL / NEEDS_HUMAN, confidence, every spec requirement vs the datasheet, and system "
    "checks (available fault current vs short-circuit rating, ampacity, voltage) with the math and citations."))
def twin_check(candidate_datasheet: str, slot_spec: str, connected_datasheets: list[str] | None = None,
               equipment_type: str | None = None, base_dir: str | None = None) -> dict:
    return _safe("twin_check", _twin.run, candidate_datasheet=candidate_datasheet, slot_spec=slot_spec,
                 connected_datasheets=connected_datasheets, equipment_type=equipment_type, base_dir=base_dir)


@_tool("screen_donors", (
    "For one late unit, run slip_radar, then twin_check every donor with spare time, then work out how many "
    "days each donor removes and whether the donor's own site stays covered if it receives the late unit "
    "instead. Inputs: data_dir (default demo data), late_unit_id (default: the costliest late unit), as_of, "
    "donor_min_spare_days. Output: ranked options PROPOSE / PROPOSE_WITH_CONDITIONS / HOLD / NOT_WORTH_IT / "
    "BLOCKED with reasons, value in USD, confidence. Approval is always required; no action is taken."))
def screen_donors(data_dir: str | None = None, late_unit_id: str | None = None, as_of: str | None = None,
                  donor_min_spare_days: int = 60) -> dict:
    return _safe("screen_donors", _screen.run, data_dir=data_dir, late_unit_id=late_unit_id, as_of=as_of,
                 donor_min_spare_days=donor_min_spare_days)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="gearshift-mcp", description="GearShift MCP server")
    ap.add_argument("--http", action="store_true", help="serve over streamable HTTP instead of stdio")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8000)
    a = ap.parse_args(argv)
    if not a.http:
        server.run()
        return
    try:  # mcp 2.x takes host/port as run() options
        server.run("streamable-http", host=a.host, port=a.port)
    except TypeError:  # mcp 1.x reads them from settings
        server.settings.host, server.settings.port = a.host, a.port
        server.run("streamable-http")


if __name__ == "__main__":
    main()
