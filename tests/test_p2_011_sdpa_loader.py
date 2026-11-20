"""Tests for the opt-in T4 SDPA loader."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))


class SdpaLoaderTests(unittest.TestCase):
    def test_flash_preflight_rejects_t4_with_actionable_error(self):
        from lib.evo2_loader import preflight_runtime
        import torch

        with mock.patch.dict(os.environ, {}, clear=False), mock.patch.object(
            torch.cuda, "is_available", return_value=True
        ), mock.patch.object(
            torch.cuda, "get_device_capability", return_value=(7, 5)
        ), mock.patch.object(
            torch.cuda, "get_device_name", return_value="Tesla T4"
        ):
            os.environ.pop("EVO2_MCP_ATTENTION_BACKEND", None)
            with self.assertRaisesRegex(
                RuntimeError, "compute capability 8.0\\+.*EVO2_MCP_ATTENTION_BACKEND=sdpa"
            ):
                preflight_runtime("evo2_7b")

    def test_flash_preflight_rejects_missing_extension_on_ampere(self):
        from lib.evo2_loader import preflight_runtime
        import torch

        with mock.patch.dict(os.environ, {}, clear=False), mock.patch.object(
            torch.cuda, "is_available", return_value=True
        ), mock.patch.object(
            torch.cuda, "get_device_capability", return_value=(8, 0)
        ), mock.patch.object(
            torch.cuda, "get_device_name", return_value="NVIDIA A100"
        ), mock.patch(
            "lib.evo2_loader._flash_attn_available", return_value=False
        ):
            os.environ.pop("EVO2_MCP_ATTENTION_BACKEND", None)
            with self.assertRaisesRegex(RuntimeError, "flash_attn_2_cuda"):
                preflight_runtime("evo2_7b")

    def test_sdpa_preflight_allows_t4_short_context(self):
        from lib.evo2_loader import preflight_runtime
        import torch

        with mock.patch.dict(
            os.environ,
            {
                "EVO2_MCP_ATTENTION_BACKEND": "sdpa",
                "EVO2_MCP_SDPA_MAX_SEQLEN": "64",
            },
            clear=False,
        ), mock.patch.object(
            torch.cuda, "is_available", return_value=True
        ), mock.patch.object(
            torch.cuda, "get_device_capability", return_value=(7, 5)
        ), mock.patch.object(
            torch.cuda, "get_device_name", return_value="Tesla T4"
        ):
            result = preflight_runtime("evo2_7b")
        self.assertEqual(result["attention_backend"], "sdpa")
        self.assertEqual(result["compute_capability"], [7, 5])
        self.assertEqual(result["max_seqlen"], 64)

    def test_default_backend_is_flash(self):
        from lib.evo2_loader import attention_backend

        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("EVO2_MCP_ATTENTION_BACKEND", None)
            self.assertEqual(attention_backend(), "flash_attention")

    def test_sdpa_config_disables_flash_and_caps_sequence(self):
        from lib.evo2_loader import build_sdpa_config

        config = build_sdpa_config(
            {
                "use_flash_attn": True,
                "use_fp8_input_projections": True,
                "max_seqlen": 1048576,
            },
            max_seqlen=64,
        )
        self.assertFalse(config["use_flash_attn"])
        self.assertFalse(config["use_fp8_input_projections"])
        self.assertEqual(config["max_seqlen"], 64)

    def test_sdpa_requires_an_existing_checkpoint(self):
        from lib.evo2_loader import load_sdpa_model

        with mock.patch.dict(
            os.environ,
            {
                "EVO2_MCP_ATTENTION_BACKEND": "sdpa",
                "EVO2_MCP_SDPA_CHECKPOINT": "/definitely/missing/evo2_7b.pt",
            },
            clear=False,
        ):
            with self.assertRaises(FileNotFoundError):
                load_sdpa_model("evo2_7b")

    def test_sdpa_rejects_non_7b_models(self):
        from lib.evo2_loader import load_sdpa_model

        with tempfile.NamedTemporaryFile(suffix=".pt") as checkpoint:
            with mock.patch.dict(
                os.environ,
                {
                    "EVO2_MCP_ATTENTION_BACKEND": "sdpa",
                    "EVO2_MCP_SDPA_CHECKPOINT": checkpoint.name,
                },
                clear=False,
            ):
                with self.assertRaisesRegex(ValueError, "evo2_7b"):
                    load_sdpa_model("evo2_40b")

    def test_wrapper_rejects_sequences_beyond_limit(self):
        from lib.evo2_loader import SDPAEvo2

        wrapper = SDPAEvo2(model=mock.Mock(), tokenizer=mock.Mock(), max_seqlen=8)
        with self.assertRaisesRegex(ValueError, "exceeds"):
            wrapper.score_sequences(["ACGTACGTACGT"])

