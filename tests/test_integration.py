"""Discoverable FastMCP integration tests covering the full mock matrix."""

from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

from fastmcp import Client
from fastmcp.client.transports import StdioTransport


ROOT = Path(__file__).resolve().parents[1]
REFERENCE = ROOT / "examples" / "data" / "NC_001422_1.fna"
VARIANTS = ROOT / "examples" / "data" / "example_variants.csv"


class McpIntegrationTests(unittest.TestCase):
    def test_full_stdio_sync_async_job_matrix(self):
        with tempfile.TemporaryDirectory(
            prefix="evo2-mcp-integration-", dir="/data1024/macromnex/tmp"
        ) as tmp:
            root = Path(tmp)
            output_root = root / "output"
            output_root.mkdir()
            prompt_file = root / "prompts.txt"
            prompt_file.write_text("ACGT\nTGCA\n")
            transport = StdioTransport(
                command=sys.executable,
                args=[str(ROOT / "src" / "server.py")],
                cwd=str(ROOT),
                env={
                    "EVO2_MCP_OUTPUT_ROOT": str(output_root),
                    "PYTHONDONTWRITEBYTECODE": "1",
                },
            )
            asyncio.run(self._exercise(transport, output_root, prompt_file))

    async def _exercise(self, transport, output_root: Path, prompt_file: Path):
        async with Client(transport) as client:
            tools = await client.list_tools()
            self.assertEqual(len(tools), 15)
            by_name = {tool.name: tool for tool in tools}
            tool = by_name["predict_variant_effects"]
            veP_schema = (
                getattr(tool, "input_schema", None)
                or getattr(tool, "parameters", None)
                or getattr(tool, "inputSchema", None)
            )
            self.assertIn("reference_file", veP_schema["required"])

            sync_calls = [
                (
                    "generate_dna_sequences",
                    {
                        "prompts": ["ACGT"],
                        "tokens": 5,
                        "output_file": str(output_root / "dna.fasta"),
                        "mock_mode": True,
                    },
                ),
                (
                    "score_sequences",
                    {
                        "sequences_file": str(REFERENCE),
                        "output_file": str(output_root / "scores.csv"),
                        "max_sequences": 1,
                        "mock_mode": True,
                    },
                ),
                (
                    "predict_variant_effects",
                    {
                        "variants_file": str(VARIANTS),
                        "reference_file": str(REFERENCE),
                        "output_file": str(output_root / "variants.csv"),
                        "mock_mode": True,
                    },
                ),
            ]
            for name, arguments in sync_calls:
                payload = (await client.call_tool(name, arguments)).data
                self.assertEqual(payload["status"], "success", payload)
                self.assertTrue(Path(payload["output_file"]).is_file())
                self.assertGreater(Path(payload["output_file"]).stat().st_size, 0)
                json.dumps(payload)

            submissions = [
                (
                    "submit_dna_generation",
                    {"prompts": ["ACGT"], "tokens": 5, "mock_mode": True},
                ),
                (
                    "submit_variant_effect_prediction",
                    {
                        "variants_file": str(VARIANTS),
                        "reference_file": str(REFERENCE),
                        "mock_mode": True,
                    },
                ),
                (
                    "submit_sequence_embeddings",
                    {"sequences_file": str(REFERENCE), "mock_mode": True},
                ),
                (
                    "submit_sequence_scoring",
                    {"sequences_file": str(REFERENCE), "mock_mode": True},
                ),
                (
                    "submit_phage_genome_design",
                    {
                        "reference_file": str(REFERENCE),
                        "num_designs": 1,
                        "target_length": 1000,
                        "mock_mode": True,
                    },
                ),
                (
                    "submit_batch_dna_generation",
                    {
                        "prompt_files": [str(prompt_file)],
                        "tokens": 5,
                        "mock_mode": True,
                    },
                ),
                (
                    "submit_batch_sequence_analysis",
                    {
                        "sequence_files": [str(REFERENCE)],
                        "analysis_type": "all",
                        "output_dir": "batch",
                        "mock_mode": True,
                    },
                ),
            ]

            jobs = []
            for name, arguments in submissions:
                payload = (await client.call_tool(name, arguments)).data
                self.assertEqual(payload["status"], "submitted", payload)
                self.assertRegex(payload["job_id"], r"^[0-9a-f]{8}$")
                jobs.append((name, payload["job_id"]))

            for name, job_id in jobs:
                status = await self._wait_for_job(client, job_id)
                self.assertEqual(status["status"], "completed", (name, status))
                result = (
                    await client.call_tool("get_job_result", {"job_id": job_id})
                ).data
                self.assertEqual(result["status"], "success", (name, result))
                json.dumps(result)
                log = (
                    await client.call_tool(
                        "get_job_log", {"job_id": job_id, "tail": 20}
                    )
                ).data
                self.assertEqual(log["status"], "success", (name, log))
                self.assertIsInstance(log["log_lines"], list)

            listed = (await client.call_tool("list_jobs", {"status": "completed"})).data
            self.assertEqual(listed["status"], "success")
            self.assertGreaterEqual(listed["total"], len(jobs))

    async def _wait_for_job(self, client, job_id: str):
        deadline = time.monotonic() + 120
        last = None
        while time.monotonic() < deadline:
            last = (
                await client.call_tool("get_job_status", {"job_id": job_id})
            ).data
            if last.get("status") in {"completed", "failed", "cancelled"}:
                return last
            await asyncio.sleep(0.1)
        self.fail(f"Job {job_id} did not finish: {last}")
