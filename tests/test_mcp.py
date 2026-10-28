"""Fast contract tests for the MCP server."""

from __future__ import annotations

import asyncio
import json
import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import server


class McpContractTests(unittest.TestCase):
    def test_all_tools_are_registered(self):
        tools = asyncio.run(server.mcp.list_tools())
        self.assertEqual(len(tools), 15)

    def test_mock_generation_is_json_native(self):
        result = server.generate_dna_sequences(
            ["ACGT"], tokens=5, mock_mode=True
        )
        json.dumps(result)
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["metadata"]["execution_mode"], "mock")

    def test_job_id_rejects_traversal(self):
        result = server.get_job_status("../../etc/passwd")
        self.assertEqual(result["status"], "error")
        self.assertIn("Invalid job id", result["error"])


if __name__ == "__main__":
    unittest.main()
