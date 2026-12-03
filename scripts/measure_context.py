#!/usr/bin/env python
"""Measure what each profile costs an LLM client: start the server over stdio,
call ``tools/list`` and report tool count, schema bytes and estimated tokens.

    uv run python scripts/measure_context.py                 # all profiles
    uv run python scripts/measure_context.py compact extras  # a subset
    uv run python scripts/measure_context.py --json          # machine-readable

Tokens are estimated as bytes / 4 (a conservative rule of thumb for JSON).
``full`` is measured with GARMIN_EVERYTHING_WRITES=1 so write tools are counted.
No Garmin call is made: ``tools/list`` never touches the account.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

PROFILES = ("compact", "extras", "all", "full")


async def measure(profile: str) -> dict:
    env = dict(os.environ)
    env["GARMIN_EVERYTHING_PROFILE"] = profile
    if profile == "full":
        env["GARMIN_EVERYTHING_WRITES"] = "1"
    params = StdioServerParameters(command=sys.executable, args=["-m", "garmin_everything_mcp.server"], env=env)
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = []
            cursor = None
            while True:
                page = await session.list_tools(cursor=cursor)
                tools.extend(page.tools)
                cursor = page.nextCursor
                if not cursor:
                    break
    payload = [t.model_dump(mode="json", exclude_none=True) for t in tools]
    text = json.dumps(payload, separators=(",", ":"), ensure_ascii=False)
    nbytes = len(text.encode("utf-8"))
    desc_bytes = sum(len((t.get("description") or "").encode("utf-8")) for t in payload)
    return {"profile": profile, "tools": len(tools), "schema_bytes": nbytes, "schema_kb": round(nbytes / 1024, 1),
            "description_bytes": desc_bytes, "est_tokens": nbytes // 4}


def render(rows: list[dict]) -> str:
    out = ["| profile | tools | schema KB | est. tokens |", "|---|---:|---:|---:|"]
    for r in rows:
        out.append(f"| `{r['profile']}` | {r['tools']} | {r['schema_kb']} | ~{r['est_tokens'] / 1000:.1f}k |")
    return "\n".join(out)


async def main(argv: list[str]) -> None:
    as_json = "--json" in argv
    wanted = [a for a in argv if not a.startswith("--")] or list(PROFILES)
    rows = [await measure(p) for p in wanted]
    if as_json:
        print(json.dumps(rows, indent=2))
    else:
        print(render(rows))


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1:]))
