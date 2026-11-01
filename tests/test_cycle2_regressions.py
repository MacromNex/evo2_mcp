"""Regression tests for the cycle-2 re-audit findings."""

from __future__ import annotations

import asyncio
import json
import os
import signal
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


class EmbeddingDeviceTests(unittest.TestCase):
    def test_real_embeddings_move_tokens_to_model_device(self):
        try:
            import torch
        except ModuleNotFoundError:
            self.skipTest("torch is only installed in the real runtime environment")
        import sequence_embeddings as embeddings

        class Inner(torch.nn.Module):
            def __init__(self):
                super().__init__()
                self.anchor = torch.nn.Parameter(
                    torch.zeros(1, device="meta"), requires_grad=False
                )

        class Model:
            def __init__(self):
                self.model = Inner()
                self.tokenizer = mock.Mock()
                self.tokenizer.tokenize.return_value = [1, 2, 3, 4]
                self.input_devices = []

            def __call__(self, input_ids, **kwargs):
                self.input_devices.append(input_ids.device)
                return None, {"blocks.28.mlp.l3": torch.zeros(1, 4, 2)}

        model = Model()
        with mock.patch.object(embeddings, "get_evo2_model", return_value=model):
            result = embeddings.real_extract_embeddings(
                ["ACGT"],
                {
                    "model_name": "stub",
                    "layer_name": "blocks.28.mlp.l3",
                    "use_final_token": True,
                },
            )
        self.assertEqual(result.shape, (1, 2))
        self.assertEqual(model.input_devices[0].type, "meta")


class SyncOutputTests(unittest.TestCase):
    def test_sync_tools_write_to_configured_output_root(self):
        import server

        with tempfile.TemporaryDirectory(dir="/data1024/macromnex/tmp") as tmp:
            root = Path(tmp)
            with mock.patch.dict(os.environ, {"EVO2_MCP_OUTPUT_ROOT": str(root)}):
                dna = server.generate_dna_sequences(
                    ["ACGT"],
                    tokens=5,
                    output_file=str(root / "dna.fasta"),
                    mock_mode=True,
                )
                scores = server.score_sequences(
                    str(ROOT / "examples/data/NC_001422_1.fna"),
                    output_file=str(root / "scores.csv"),
                    max_sequences=1,
                    mock_mode=True,
                )
                vep = server.predict_variant_effects(
                    str(ROOT / "examples/data/example_variants.csv"),
                    str(ROOT / "examples/data/NC_001422_1.fna"),
                    output_file=str(root / "variants.csv"),
                    mock_mode=True,
                )
            for result, name in (
                (dna, "dna.fasta"),
                (scores, "scores.csv"),
                (vep, "variants.csv"),
            ):
                with self.subTest(name=name):
                    self.assertEqual(result["status"], "success", result)
                    self.assertTrue((root / name).is_file())
                    self.assertGreater((root / name).stat().st_size, 0)

    def test_sync_output_refuses_path_outside_configured_root(self):
        import server

        with tempfile.TemporaryDirectory(dir="/data1024/macromnex/tmp") as tmp:
            root = Path(tmp) / "allowed"
            root.mkdir()
            outside = Path(tmp) / "outside.fasta"
            with mock.patch.dict(os.environ, {"EVO2_MCP_OUTPUT_ROOT": str(root)}):
                result = server.generate_dna_sequences(
                    ["ACGT"],
                    tokens=5,
                    output_file=str(outside),
                    mock_mode=True,
                )
            self.assertEqual(result["status"], "error", result)
            self.assertFalse(outside.exists())


class JobLifecycleTests(unittest.TestCase):
    def test_cancel_immediately_after_submit_is_terminal(self):
        from jobs.manager import JobManager

        with tempfile.TemporaryDirectory(dir="/data1024/macromnex/tmp") as tmp:
            root = Path(tmp)
            script = root / "sleepy.py"
            script.write_text("import time\ntime.sleep(30)\n")
            manager = JobManager(root / "jobs")
            submitted = manager.submit_job(str(script), {})
            job_id = submitted["job_id"]
            cancelled = manager.cancel_job(job_id)
            self.assertEqual(cancelled["status"], "success", cancelled)
            status = manager.get_job_status(job_id)
            self.assertEqual(status["status"], "cancelled", status)

            metadata = manager._load_metadata(job_id)
            process = manager._running_jobs.get(job_id)
            child_pid = metadata.get("child_pid") if metadata else None
            if process is not None:
                process.wait(timeout=10)
                self.assertIsNotNone(process.poll())
            elif isinstance(child_pid, int):
                deadline = time.time() + 10
                alive = True
                while time.time() < deadline and alive:
                    try:
                        os.kill(child_pid, 0)
                    except ProcessLookupError:
                        alive = False
                    else:
                        time.sleep(0.05)
                self.assertFalse(alive, "cancelled child process is still alive")
            deadline = time.time() + 10
            while time.time() < deadline and job_id in manager._running_jobs:
                time.sleep(0.02)
            self.assertNotIn(job_id, manager._running_jobs)

    def test_restart_terminates_detached_child_before_marking_failed(self):
        from jobs.manager import JobManager

        with tempfile.TemporaryDirectory(dir="/data1024/macromnex/tmp") as tmp:
            root = Path(tmp)
            jobs_dir = root / "jobs"
            job_dir = jobs_dir / "deadbeef"
            job_dir.mkdir(parents=True)
            child = subprocess.Popen(
                [sys.executable, "-c", "import time; time.sleep(60)"],
                start_new_session=True,
            )
            try:
                (job_dir / "metadata.json").write_text(
                    json.dumps(
                        {
                            "job_id": "deadbeef",
                            "job_name": "detached",
                            "script": "x",
                            "args": {},
                            "owner_pid": 99999999,
                            "child_pid": child.pid,
                            "status": "running",
                            "submitted_at": "2026-01-01T00:00:00",
                            "started_at": "2026-01-01T00:00:01",
                            "completed_at": None,
                            "error": None,
                        }
                    )
                )
                manager = JobManager(jobs_dir)
                status = manager.get_job_status("deadbeef")
                self.assertEqual(status["status"], "failed", status)
                self.assertIn("interrupted", status["error"])
                deadline = time.time() + 10
                while time.time() < deadline and child.poll() is None:
                    time.sleep(0.05)
                self.assertIsNotNone(child.poll(), "detached child was not terminated")
            finally:
                if child.poll() is None:
                    os.killpg(child.pid, signal.SIGKILL)
                    child.wait(timeout=5)

    def test_cancel_persisted_child_when_process_handle_is_absent(self):
        from jobs.manager import JobManager

        with tempfile.TemporaryDirectory(dir="/data1024/macromnex/tmp") as tmp:
            root = Path(tmp)
            jobs_dir = root / "jobs"
            job_dir = jobs_dir / "cafebabe"
            job_dir.mkdir(parents=True)
            child = subprocess.Popen(
                [sys.executable, "-c", "import time; time.sleep(60)"],
                start_new_session=True,
            )
            try:
                (job_dir / "metadata.json").write_text(
                    json.dumps(
                        {
                            "job_id": "cafebabe",
                            "job_name": "persisted",
                            "script": "x",
                            "args": {},
                            "owner_pid": os.getpid(),
                            "child_pid": child.pid,
                            "status": "running",
                            "submitted_at": "2026-01-01T00:00:00",
                            "started_at": "2026-01-01T00:00:01",
                            "completed_at": None,
                            "error": None,
                        }
                    )
                )
                manager = JobManager(jobs_dir)
                result = manager.cancel_job("cafebabe")
                self.assertEqual(result["status"], "success", result)
                deadline = time.time() + 10
                while time.time() < deadline and child.poll() is None:
                    time.sleep(0.05)
                self.assertIsNotNone(child.poll(), "persisted child was not terminated")
                self.assertEqual(
                    manager.get_job_status("cafebabe")["status"], "cancelled"
                )
            finally:
                if child.poll() is None:
                    os.killpg(child.pid, signal.SIGKILL)
                    child.wait(timeout=5)


class VepContractTests(unittest.TestCase):
    def test_reference_file_is_required_in_mcp_schema(self):
        import server

        tools = asyncio.run(server.mcp.list_tools())
        by_name = {tool.name: tool for tool in tools}
        for name in (
            "predict_variant_effects",
            "submit_variant_effect_prediction",
        ):
            tool = by_name[name]
            schema = getattr(tool, "parameters", None) or getattr(
                tool, "inputSchema", None
            )
            with self.subTest(name=name):
                self.assertIn("reference_file", schema["required"])

    def test_non_integral_variant_position_is_rejected(self):
        from variant_effect_prediction import load_variants_file

        with tempfile.TemporaryDirectory(dir="/data1024/macromnex/tmp") as tmp:
            path = Path(tmp) / "variants.csv"
            path.write_text("position,ref,alt\n2.5,C,T\n")
            with self.assertRaisesRegex(ValueError, "integer"):
                load_variants_file(path)

    def test_classification_respects_both_thresholds(self):
        from variant_effect_prediction import classify_pathogenicity

        self.assertEqual(classify_pathogenicity(-1.0, -0.5, 0.5), "Pathogenic")
        self.assertEqual(classify_pathogenicity(1.0, -0.5, 0.5), "Benign")
        self.assertEqual(classify_pathogenicity(0.0, -0.5, 0.5), "Uncertain")

    def test_mock_vep_rejects_invalid_reference_allele(self):
        from variant_effect_prediction import run_variant_effect_prediction

        with tempfile.TemporaryDirectory(dir="/data1024/macromnex/tmp") as tmp:
            root = Path(tmp)
            variants = root / "variants.csv"
            variants.write_text("position,ref,alt\n1,T,G\n")
            reference = root / "reference.fasta"
            reference.write_text(">ref\nACGT\n")
            with self.assertRaisesRegex(ValueError, "reference allele"):
                run_variant_effect_prediction(
                    variants,
                    reference,
                    mock_mode=True,
                )

    def test_mock_vep_rejects_position_outside_reference(self):
        from variant_effect_prediction import run_variant_effect_prediction

        with tempfile.TemporaryDirectory(dir="/data1024/macromnex/tmp") as tmp:
            root = Path(tmp)
            variants = root / "variants.csv"
            variants.write_text("position,ref,alt\n99999,A,T\n")
            reference = root / "reference.fasta"
            reference.write_text(">ref\nACGT\n")
            with self.assertRaisesRegex(ValueError, "outside the reference"):
                run_variant_effect_prediction(
                    variants,
                    reference,
                    mock_mode=True,
                )


class SequenceInputTests(unittest.TestCase):
    def test_scoring_csv_and_tsv_use_sequence_column_without_header(self):
        from sequence_scoring import run_sequence_scoring

        with tempfile.TemporaryDirectory(dir="/data1024/macromnex/tmp") as tmp:
            root = Path(tmp)
            csv_path = root / "sequences.csv"
            csv_path.write_text("header,sequence\na,ACGT\nb,TGCA\n")
            tsv_path = root / "sequences.tsv"
            tsv_path.write_text("header\tsequence\na\tACGT\nb\tTGCA\n")
            for path in (csv_path, tsv_path):
                with self.subTest(path=path.name):
                    result = run_sequence_scoring(path, mock_mode=True)
                    self.assertEqual(result["sequences"], ["ACGT", "TGCA"])

    def test_embeddings_enforce_max_sequences(self):
        from sequence_embeddings import run_sequence_embeddings

        result = run_sequence_embeddings(
            ["ACGT", "TGCA", "GGGG"],
            mock_mode=True,
            max_sequences=2,
        )
        self.assertEqual(result["sequences"], ["ACGT", "TGCA"])
        self.assertEqual(result["metadata"]["embedding_shape"][0], 2)


class ConfigAndPhageTests(unittest.TestCase):
    def test_cli_mock_mode_flag_precedence_and_config_enable(self):
        import dna_generation
        import sequence_embeddings
        import sequence_scoring
        import variant_effect_prediction
        import phage_genome_design

        modules = [
            ("dna_generation.py", dna_generation),
            ("sequence_scoring.py", sequence_scoring),
            ("sequence_embeddings.py", sequence_embeddings),
            ("variant_effect_prediction.py", variant_effect_prediction),
            ("phage_genome_design.py", phage_genome_design),
        ]
        for script, module in modules:
            with self.subTest(script=script):
                parser = module._build_parser()
                self.assertIsNone(parser.parse_args(self._required_args(script)).mock_mode)
                self.assertTrue(
                    parser.parse_args(
                        [*self._required_args(script), "--mock-mode"]
                    ).mock_mode
                )
                self.assertIsNone(
                    parser.parse_args(
                        self._required_args(script)
                    ).real_mode
                )
                self.assertTrue(
                    parser.parse_args(
                        [*self._required_args(script), "--real-mode"]
                    ).real_mode
                )

        with tempfile.TemporaryDirectory(dir="/data1024/macromnex/tmp") as tmp:
            root = Path(tmp)
            config = root / "config.json"
            config.write_text(json.dumps({"mock_mode": {"enabled": True}}))
            overrides = {"mock_mode": None, "real_mode": False}
            self.assertTrue(
                dna_generation.resolve_config(
                    json.loads(config.read_text()), overrides
                )["mock_mode"]
            )
            self.assertFalse(
                dna_generation.resolve_config(
                    json.loads(config.read_text()),
                    {"mock_mode": None, "real_mode": True},
                )["mock_mode"]
            )

    @staticmethod
    def _required_args(script: str) -> list[str]:
        if script == "dna_generation.py":
            return ["--prompts", "ACGT"]
        if script == "sequence_scoring.py":
            return ["--sequences", "examples/data/NC_001422_1.fna"]
        if script == "sequence_embeddings.py":
            return ["--sequences", "examples/data/NC_001422_1.fna"]
        if script == "variant_effect_prediction.py":
            return [
                "--variants",
                "examples/data/example_variants.csv",
                "--reference",
                "examples/data/NC_001422_1.fna",
            ]
        return ["--reference", "examples/data/NC_001422_1.fna"]

    def test_generation_params_are_deep_merged(self):
        from phage_genome_design import resolve_config

        resolved = resolve_config(
            None, {"generation_params": {"temperature": 0.8}}
        )
        self.assertEqual(resolved["generation_params"]["temperature"], 0.8)
        self.assertEqual(resolved["generation_params"]["window_size"], 1024)
        self.assertEqual(resolved["generation_params"]["top_k"], 8)

    def test_phage_design_can_disable_filters(self):
        from phage_genome_design import run_phage_genome_design

        with tempfile.TemporaryDirectory(dir="/data1024/macromnex/tmp") as tmp:
            root = Path(tmp)
            reference = root / "reference.fasta"
            reference.write_text(">ref\nACGTACGTACGTACGTACGT\n")
            result = run_phage_genome_design(
                reference,
                mock_mode=True,
                num_designs=1,
                design_length=20,
                apply_filters=False,
                filter_criteria={
                    "min_length": 100,
                    "max_length": 101,
                    "min_gc_content": 0,
                    "max_gc_content": 1,
                    "max_n_content": 0,
                },
            )
        self.assertEqual(result["metadata"]["num_filtered"], 1)
        self.assertFalse(result["metadata"]["filters_applied"])

    def test_configs_use_supported_evo2_1b_name(self):
        for path in sorted((ROOT / "configs").glob("*.json")):
            payload = json.loads(path.read_text())
            alternatives = payload.get("model", {}).get("alternatives", [])
            embedding_dims = payload.get("embedding", {}).get("embedding_dims", {})
            with self.subTest(path=path.name):
                self.assertNotIn("evo2_1b", alternatives)
                self.assertNotIn("evo2_1b", embedding_dims)
                if "evo2_1b_base" in alternatives:
                    self.assertIn("evo2_1b_base", alternatives)


class SetupAndSchedulerTests(unittest.TestCase):
    def test_scheduler_path_and_profile_are_configurable(self):
        from jobs.manager import JobManager

        with tempfile.TemporaryDirectory(dir="/data1024/macromnex/tmp") as tmp:
            root = Path(tmp)
            scheduler = root / "scheduler.py"
            scheduler.write_text("#!/usr/bin/env python3\n")
            scheduler.chmod(0o755)
            env = {
                "EVO2_MCP_GPU_SCHEDULER": str(scheduler),
                "EVO2_MCP_GPU_PROFILE": "custom-profile",
            }
            with mock.patch.dict(os.environ, env):
                manager = JobManager(root / "jobs")
                command = manager._build_command(
                    str(ROOT / "scripts/dna_generation.py"),
                    {"prompts": ["A"]},
                    real_mode=True,
                )
            self.assertIn(str(scheduler), command)
            self.assertIn("custom-profile", command)

    def test_setup_has_no_host_specific_runtime_path(self):
        setup = (ROOT / "quick_setup.sh").read_text()
        self.assertNotIn("/data1024/", setup)


if __name__ == "__main__":
    unittest.main()
