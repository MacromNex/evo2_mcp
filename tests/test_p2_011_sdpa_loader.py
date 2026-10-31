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

