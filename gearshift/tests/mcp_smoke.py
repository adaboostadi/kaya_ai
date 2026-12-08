"""Start the MCP server over stdio, list its tools and call each one. Run: python tests/mcp_smoke.py"""
import asyncio
import json
import os
import sys
import time

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _payload(res):
    sc = getattr(res, "structured_content", None) or getattr(res, "structuredContent", None)
    if sc:
        return sc.get("result", sc) if isinstance(sc, dict) else sc
    for c in res.content:
        if getattr(c, "text", None):
            return json.loads(c.text)
    return None


async def main():
    params = StdioServerParameters(command=sys.executable, args=["-m", "gearshift.server"], cwd=ROOT,
                                   env={**os.environ, "GEARSHIFT_NO_LLM": "1"})
    async with stdio_client(params) as (r, w):
        async with ClientSession(r, w) as s:
            await s.initialize()
            tools = await s.list_tools()
            print("tools:", [t.name for t in tools.tools])
            t0 = time.time()
            out = _payload(await s.call_tool("slip_radar", {}))
            print("slip_radar:", out["late_units"], out["donor_candidates"], f"{time.time() - t0:.2f}s")
            t0 = time.time()
            out = _payload(await s.call_tool("screen_donors", {"late_unit_id": "TX-A2"}))
            print("screen_donors:", out["recommended"], [(o["donor"], o["recommendation"]) for o in out["options"]],
                  f"{time.time() - t0:.2f}s")
            demo = os.path.join(ROOT, "data", "portfolio_demo")
            out = _payload(await s.call_tool("twin_check", {
                "candidate_datasheet": "datasheets/TX-B1.txt", "slot_spec": "specs/SITE-A_26-12-19_transformers.txt",
                "connected_datasheets": ["datasheets/SWGR-A2.txt"], "base_dir": demo}))
            print("twin_check:", out["verdict"], out["confidence"], out["summary"][:120])
            out = _payload(await s.call_tool("twin_check", {"candidate_datasheet": "missing.txt", "slot_spec": "x.txt"}))
            print("bad input:", out.get("error"))


if __name__ == "__main__":
    asyncio.run(main())
