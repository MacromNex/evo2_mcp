#!/usr/bin/env python3
"""Run a real stdio MCP integration smoke test."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

from fastmcp import Client
from fastmcp.client.transports import StdioTransport


ROOT = Path(__file__).resolve().parents[1]
REFERENCE = ROOT / "examples" / "data" / "NC_001422_1.fna"


async def run() -> dict:
    transport = StdioTransport(
        command=sys.executable,
        args=[str(ROOT / "src" / "server.py")],
        cwd=str(ROOT),
    )
    async with Client(transport) as client:
        tools = await client.list_tools()
        if len(tools) != 15:
            raise RuntimeError(f"Expected 15 tools, found {len(tools)}")
        result = await client.call_tool(
            "score_sequences",
            {
                "sequences_file": str(REFERENCE),
                "max_sequences": 1,
                "mock_mode": True,
            },
        )
        payload = result.data
        if payload.get("status") != "success":
            raise RuntimeError(f"MCP call failed: {payload}")
        json.dumps(payload)
        return {"tools": len(tools), "status": payload["status"]}


def main() -> int:
    try:
        print(json.dumps(asyncio.run(run()), indent=2))
    except Exception as exc:
        print(f"Integration test failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
