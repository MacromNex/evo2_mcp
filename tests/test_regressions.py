"""Regression tests for the evo2 MCP audit findings.

These tests intentionally avoid loading a real Evo2 checkpoint. They exercise
the local contracts, failure semantics, and official-API adaptation with small
stub models where model execution is not the behavior under test.
"""

from __future__ import annotations

import json
import io
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
SRC = ROOT / "src"
for candidate in (SCRIPTS, SRC):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))


class ResultUtilsTests(unittest.TestCase):
    def test_result_writer_converts_numpy_and_dataframe_to_plain_json(self):
        import numpy as np
        import pandas as pd

        from lib.result_utils import write_json_result

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "result.json"
            write_json_result(
                {
                    "score": np.float64(1.25),
                    "rows": pd.DataFrame([{"position": 1, "score": np.int64(2)}]),
                },
                path,
            )
            payload = json.loads(path.read_text())
            self.assertEqual(payload["score"], 1.25)
            self.assertEqual(payload["rows"], [{"position": 1, "score": 2}])

    def test_job_mode_emits_compact_summary_only(self):
        from lib.result_utils import emit_result

        result = {
            "sequence": "A" * 100000,
            "output_file": "/data/out/large.csv",
            "metadata": {
                "execution_mode": "mock",
                "num_sequences_processed": 1,
                "embedding_shape": [1, 4096],
            },
        }
        buffer = io.StringIO()
        with mock.patch.dict(
            os.environ, {"EVO2_MCP_RESULT_PATH": "/tmp/result.json"}
        ):
            with redirect_stdout(buffer):
                emit_result(result)
        self.assertLess(len(buffer.getvalue()), 500)
        self.assertNotIn("A" * 1000, buffer.getvalue())


class OutputSecurityTests(unittest.TestCase):
    def test_output_path_rejects_escape_and_symlink(self):
        from lib.io_utils import safe_output_path

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "root"
            outside = Path(tmp) / "outside.txt"
            root.mkdir()
            outside.write_text("ORIGINAL")
            with mock.patch.dict(os.environ, {"EVO2_MCP_OUTPUT_ROOT": str(root)}):
                with self.assertRaises(ValueError):
                    safe_output_path(outside, allow_overwrite=True)

                link = root / "link.txt"
                link.symlink_to(outside)
                with self.assertRaises(ValueError):
                    safe_output_path(link, allow_overwrite=True)

    def test_existing_output_requires_explicit_overwrite(self):
        from lib.io_utils import safe_output_path

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "existing.txt"
            target.write_text("ORIGINAL")
            with mock.patch.dict(os.environ, {"EVO2_MCP_OUTPUT_ROOT": str(root)}):
                with self.assertRaises(FileExistsError):
                    safe_output_path(target)
                self.assertEqual(
                    safe_output_path(target, allow_overwrite=True), target.resolve()
                )

    def test_phage_design_fails_closed_when_no_design_passes(self):
        from phage_genome_design import run_phage_genome_design

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            reference = root / "reference.fasta"
            reference.write_text(">ref\nACGTACGTACGTACGTACGT\n")
            with mock.patch.dict(
                os.environ,
                {
                    "EVO2_MCP_OUTPUT_ROOT": str(root),
                    "EVO2_MCP_ALLOW_OVERWRITE": "1",
                },
            ):
                with self.assertRaisesRegex(ValueError, "No designs passed"):
                    run_phage_genome_design(
                        reference,
                        output_file=root / "designs.fasta",
                        mock_mode=True,
                        num_designs=1,
                        design_length=20,
                        filter_criteria={
                            "min_length": 100,
                            "max_length": 200,
                            "min_gc_content": 0,
                            "max_gc_content": 100,
                            "max_n_content": 100,
                        },
                    )
            self.assertFalse((root / "designs.fasta").exists())


class ConfigTests(unittest.TestCase):
    def test_nested_generation_config_is_applied(self):
        from dna_generation import resolve_config

        config = {
            "model": {"name": "evo2_7b"},
            "generation": {"n_tokens": 7, "temperature": 0.4, "top_k": 2},
            "mock_mode": {"enabled": True, "seed": 9},
        }
        resolved = resolve_config(config, {})
        self.assertEqual(resolved["n_tokens"], 7)
        self.assertEqual(resolved["temperature"], 0.4)
        self.assertEqual(resolved["top_k"], 2)
        self.assertTrue(resolved["mock_mode"])

    def test_explicit_override_wins_over_nested_config(self):
        from dna_generation import resolve_config

        config = {"generation": {"n_tokens": 7}}
        resolved = resolve_config(config, {"n_tokens": 3})
        self.assertEqual(resolved["n_tokens"], 3)

    def test_scoring_config_normalization_is_applied(self):
        from sequence_scoring import resolve_config

        resolved = resolve_config(
            {"scoring": {"normalize_scores": True, "window_size": 32}},
            {},
        )
        self.assertTrue(resolved["normalize_scores"])
        self.assertEqual(resolved["window_size"], 32)

    def test_committed_configs_do_not_enable_mock(self):
        import dna_generation
        import phage_genome_design
        import sequence_embeddings
        import sequence_scoring
        import variant_effect_prediction

        modules = [
            ("dna_generation_config.json", dna_generation),
            ("variant_effect_prediction_config.json", variant_effect_prediction),
            ("sequence_embeddings_config.json", sequence_embeddings),
            ("sequence_scoring_config.json", sequence_scoring),
            ("phage_genome_design_config.json", phage_genome_design),
        ]
        for filename, module in modules:
            with self.subTest(config=filename):
                config = json.loads((ROOT / "configs" / filename).read_text())
                self.assertFalse(module.resolve_config(config, {})["mock_mode"])


class InputAndLimitTests(unittest.TestCase):
    def test_missing_fasta_raises_instead_of_synthesizing_data(self):
        from sequence_scoring import load_sequences_from_fasta
        from sequence_embeddings import load_sequences_from_file

        missing = "/definitely/not/present.fna"
        with self.assertRaises(FileNotFoundError):
            load_sequences_from_fasta(missing)
        with self.assertRaises(FileNotFoundError):
            load_sequences_from_file(missing)

    def test_scoring_and_variant_limits_are_enforced(self):
        from sequence_scoring import run_sequence_scoring
        from variant_effect_prediction import run_variant_effect_prediction

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fasta = root / "tiny.fasta"
            fasta.write_text(">a\nACGT\n>b\nCCCC\n>c\nGGGG\n")
            variants = root / "tiny.csv"
            variants.write_text("position,ref,alt\n1,A,T\n2,C,G\n")
            reference = root / "reference.fna"
            reference.write_text(">ref\nACGTACGTACGT\n")

            with mock.patch.dict(
                os.environ, {"EVO2_MCP_OUTPUT_ROOT": str(root)}
            ):
                scoring = run_sequence_scoring(
                    fasta, mock_mode=True, max_sequences=1
                )
                vep = run_variant_effect_prediction(
                    variants,
                    reference,
                    mock_mode=True,
                    max_variants=1,
                )
            self.assertEqual(len(scoring["scores"]), 1)
            self.assertEqual(len(vep["predictions"]), 1)
            self.assertEqual(
                scoring["metadata"]["num_sequences_processed"], 1
            )
            self.assertEqual(vep["metadata"]["num_variants_processed"], 1)

    def test_sample_positions_without_alleles_fails_clearly(self):
        from variant_effect_prediction import load_variants_file

        path = ROOT / "examples" / "data" / "samplePositions.tsv"
        with self.assertRaisesRegex(ValueError, "position.*ref.*alt"):
            load_variants_file(path)

    def test_documented_brca1_sheet_is_parsed_with_its_real_header(self):
        from variant_effect_prediction import load_variants_file

        path = ROOT / "examples" / "data" / "41586_2018_461_MOESM3_ESM.xlsx"
        frame = load_variants_file(path)
        self.assertIn("position", frame.columns)
        self.assertIn("ref", frame.columns)
        self.assertIn("alt", frame.columns)
        self.assertGreater(len(frame), 0)


class VepSemanticsTests(unittest.TestCase):
    def test_one_based_position_and_reference_are_validated(self):
        import variant_effect_prediction as vep

        captured = []

        class Model:
            def score_sequences(self, seqs, **kwargs):
                captured.append(tuple(seqs))
                return [0.0] * len(seqs)

        reference = "ACGTACGT"
        with mock.patch.object(vep, "get_evo2_model", return_value=Model()):
            delta = vep.real_score_variant(
                reference,
                2,
                "C",
                "T",
                {"model_name": "stub", "window_size": 8, "batch_size": 1},
            )
        self.assertEqual(delta, 0.0)
        self.assertEqual(captured[0][0], reference)
        self.assertEqual(captured[0][1], "ATGTACGT")

    def test_reference_mismatch_is_rejected(self):
        import variant_effect_prediction as vep

        class Model:
            def score_sequences(self, seqs, **kwargs):
                return [0.0] * len(seqs)

        with mock.patch.object(vep, "get_evo2_model", return_value=Model()):
            with self.assertRaisesRegex(ValueError, "reference allele"):
                vep.real_score_variant(
                    "ACGT", 1, "T", "G", {"window_size": 4, "batch_size": 1}
                )


class OfficialApiTests(unittest.TestCase):
    def test_generation_uses_prompt_list_and_result_sequences(self):
        import dna_generation as dna

        class Generated:
            sequences = ["ACGTG"]

        class Model:
            def __init__(self):
                self.calls = []

            def generate(self, **kwargs):
                self.calls.append(kwargs)
                return Generated()

        model = Model()
        with mock.patch.object(dna, "get_evo2_model", return_value=model):
            result = dna.real_generate_dna_sequences(
                ["ACGT"], {"n_tokens": 1, "temperature": 1.0, "top_k": 4}
            )
        self.assertEqual(result, ["ACGTG"])
        self.assertEqual(model.calls[0]["prompt_seqs"], ["ACGT"])

    def test_embedding_pooling_uses_final_or_mean_axis(self):
        import numpy as np

        from sequence_embeddings import pool_token_embeddings

        token_embeddings = np.array(
            [[[1.0, 2.0], [3.0, 4.0], [9.0, 10.0]]]
        )
        final = pool_token_embeddings(token_embeddings, use_final_token=True)
        mean = pool_token_embeddings(token_embeddings, use_final_token=False)
        np.testing.assert_array_equal(final, np.array([[9.0, 10.0]]))
        np.testing.assert_allclose(mean, np.array([[4.333333, 5.333333]]))

    def test_scoring_uses_sliding_windows_and_official_score_api(self):
        import sequence_scoring as scoring

        calls = []

        class Model:
            def score_sequences(self, seqs, **kwargs):
                calls.append((list(seqs), kwargs))
                return [0.1] * len(seqs)

        with mock.patch.object(scoring, "get_evo2_model", return_value=Model()):
            values = scoring.real_score_sequences_batch(
                ["ACGTACGT"],
                {
                    "model_name": "stub",
                    "window_size": 4,
                    "stride": 2,
                    "batch_size": 2,
                },
            )
        self.assertEqual(len(values), 1)
        self.assertAlmostEqual(values[0], 0.1)
        self.assertEqual(calls[0][0], ["ACGT", "GTAC", "ACGT"])
        self.assertEqual(calls[0][1]["reduce_method"], "mean")


class JobManagerTests(unittest.TestCase):
    def test_command_uses_absolute_interpreter_and_flag_semantics(self):
        from jobs.manager import JobManager

        tmp = Path(tempfile.mkdtemp())
        scheduler = tmp / "with_gpu.py"
        scheduler.write_text("#!/usr/bin/env python3\n")
        manager = JobManager(jobs_dir=tmp / "jobs", gpu_scheduler=scheduler)
        command = manager._build_command(
            "/abs/script.py",
            {"normalize": True, "batch-mode": False, "prompts": ["A", "C"]},
            output_dir=Path("/abs/out"),
        )
        self.assertEqual(command[0], sys.executable)
        self.assertIn("--normalize", command)
        self.assertNotIn("True", command)
        self.assertNotIn("--batch-mode", command)
        self.assertEqual(command.count("A"), 1)
        self.assertEqual(command.count("C"), 1)
        real = manager._build_command(
            "/abs/script.py", {"prompts": ["A"]}, real_mode=True
        )
        self.assertIn("with_gpu.py", " ".join(real))
        self.assertIn("evo2_mcp", real)

    def test_real_mode_runs_directly_without_gpu_scheduler(self):
        from jobs.manager import JobManager

        tmp = Path(tempfile.mkdtemp())
        manager = JobManager(
            jobs_dir=tmp / "jobs", gpu_scheduler=tmp / "missing_with_gpu.py"
        )
        real = manager._build_command(
            "/abs/script.py", {"prompts": ["A"]}, real_mode=True
        )
        self.assertEqual(real, [sys.executable, "/abs/script.py", "--prompts", "A"])

    def test_job_id_traversal_is_rejected(self):
        from jobs.manager import InvalidJobId, JobManager

        manager = JobManager(jobs_dir=Path(tempfile.mkdtemp()))
        for job_id in ("../x", "../../etc/passwd", "abc/../../x"):
            with self.subTest(job_id=job_id):
                with self.assertRaises(InvalidJobId):
                    manager.get_job_log(job_id)

    def test_cancel_is_terminal_and_restart_reconciles_running_jobs(self):
        from jobs.manager import JobManager

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            script = root / "sleepy.py"
            script.write_text(
                "import time\n"
                "time.sleep(30)\n"
                "open(__import__('os').environ['EVO2_MCP_RESULT_PATH'], 'w')"
                ".write('{\"ok\": true}')\n"
            )
            jobs_dir = root / "jobs"
            manager = JobManager(jobs_dir=jobs_dir)
            submitted = manager.submit_job(str(script), {}, job_name="cancel")
            job_id = submitted["job_id"]
            deadline = time.time() + 5
            while time.time() < deadline:
                if manager.get_job_status(job_id)["status"] == "running":
                    break
                time.sleep(0.02)
            manager.cancel_job(job_id)
            time.sleep(0.3)
            self.assertEqual(manager.get_job_status(job_id)["status"], "cancelled")

            stale = jobs_dir / "deadbeef"
            stale.mkdir()
            (stale / "metadata.json").write_text(
                json.dumps(
                    {
                        "job_id": "deadbeef",
                        "job_name": "stale",
                        "script": "x",
                        "args": {},
                        "status": "running",
                        "submitted_at": "2026-01-01T00:00:00",
                        "started_at": "2026-01-01T00:00:01",
                        "completed_at": None,
                        "error": None,
                    }
                )
            )
            restarted = JobManager(jobs_dir=jobs_dir)
            status = restarted.get_job_status("deadbeef")
            self.assertEqual(status["status"], "failed")
            self.assertIn("interrupted", status["error"])


class ServerContractTests(unittest.TestCase):
    def test_server_tools_are_json_native_and_declare_real_default(self):
        import asyncio

        import server

        tools = asyncio.run(server.mcp.list_tools())
        self.assertEqual(len(tools), 15)
        by_name = {tool.name: tool for tool in tools}
        tool = by_name["generate_dna_sequences"]
        schema = getattr(tool, "parameters", None) or getattr(
            tool, "inputSchema", None
        )
        mock_property = schema["properties"]["mock_mode"]
        self.assertFalse(mock_property.get("default", True))

        result = server.score_sequences(
            "examples/data/NC_001422_1.fna",
            max_sequences=1,
            mock_mode=True,
        )
        json.dumps(result)
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["metadata"]["execution_mode"], "mock")
        self.assertNotIn("results_df", result)


class DocumentationTests(unittest.TestCase):
    def test_clean_setup_declares_pinned_real_runtime(self):
        setup = (ROOT / "quick_setup.sh").read_text()
        self.assertIn("evo2==", setup)
        self.assertIn("torch==", setup)
        self.assertIn("--mock-only", setup)

        readme = (ROOT / "README.md").read_text()
        self.assertIn("python -m unittest discover -s tests -v", readme)
        self.assertNotIn("mcp.list_tools().keys()", readme)


class CliFailureTests(unittest.TestCase):
    def _run(self, *args: str, env: dict[str, str]) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, *args],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )

    def test_missing_input_and_existing_output_exit_nonzero(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = os.environ.copy()
            env["EVO2_MCP_OUTPUT_ROOT"] = tmp
            env["EVO2_MCP_ALLOW_OVERWRITE"] = "0"
            missing = self._run(
                "scripts/sequence_scoring.py",
                "--mock-mode",
                "--sequences",
                "/definitely/missing.fna",
                env=env,
            )
            self.assertNotEqual(missing.returncode, 0)
            self.assertIn("FileNotFoundError", missing.stderr)

            existing = Path(tmp) / "existing.fasta"
            existing.write_text("ORIGINAL")
            overwrite = self._run(
                "scripts/dna_generation.py",
                "--mock-mode",
                "--prompts",
                "ACGT",
                "--output",
                str(existing),
                env=env,
            )
            self.assertNotEqual(overwrite.returncode, 0)
            self.assertEqual(existing.read_text(), "ORIGINAL")


if __name__ == "__main__":
    unittest.main()
from contextlib import redirect_stdout
