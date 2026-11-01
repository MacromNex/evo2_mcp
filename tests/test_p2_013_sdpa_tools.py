"""Regression coverage for the real SDPA tool paths."""

from __future__ import annotations

import sys
import types
import unittest
from pathlib import Path
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))


class SdpaToolPathTests(unittest.TestCase):
    def test_vortex_activation_log_is_ignored(self):
        ignored = (ROOT / ".gitignore").read_text().splitlines()
        self.assertIn("activations_debug.log", ignored)

    def test_archived_embedding_example_uses_supported_model_name(self):
        example = (
            ROOT / "examples" / "use_case_3_sequence_embeddings.py"
        ).read_text()
        self.assertNotIn("default='evo2_7b_base'", example)
        self.assertIn("default='evo2_7b'", example)

    def test_dna_generation_loads_model_before_importing_phylotag(self):
        import dna_generation as dna

        events = []
        model = object()

        def fake_make_phylotag(species):
            return f"<{species}>"

        class Evo2UtilsModule(types.ModuleType):
            def __getattr__(self, name):
                if name == "make_phylotag_from_gbif":
                    if events != ["load_model"]:
                        raise AssertionError(
                            "evo2.utils imported before the SDPA loader shim"
                        )
                    return fake_make_phylotag
                raise AttributeError(name)

        fake_evo2 = types.ModuleType("evo2")
        fake_evo2.__path__ = []
        fake_utils = Evo2UtilsModule("evo2.utils")

        def load_model(model_name):
            events.append("load_model")
            return model

        with mock.patch.dict(
            sys.modules,
            {"evo2": fake_evo2, "evo2.utils": fake_utils},
            clear=False,
        ):
            with mock.patch.object(dna, "load_evo2_model", side_effect=load_model):
                loaded, phylotag = dna.get_evo2_model("evo2_7b")

        self.assertIs(loaded, model)
        self.assertEqual(phylotag("Homo sapiens"), "<Homo sapiens>")

    def test_real_vep_reuses_loaded_model_for_all_variants(self):
        import pandas as pd

        import variant_effect_prediction as vep

        class Model:
            def score_sequences(self, sequences, **kwargs):
                return [0.1] * len(sequences)

        variants = pd.DataFrame(
            [
                {"position": 1, "ref": "A", "alt": "C"},
                {"position": 2, "ref": "C", "alt": "G"},
            ]
        )
        config = {
            "model_name": "stub",
            "window_size": 8,
            "batch_size": 1,
            "pathogenicity_threshold": -0.5,
            "benign_threshold": 0.5,
            "mock_mode": False,
        }

        with mock.patch.object(
            vep, "get_evo2_model", return_value=Model()
        ) as load_model:
            predictions = vep.process_variants_batch(
                variants, "ACGTACGT", config
            )

        self.assertEqual(len(predictions), 2)
        self.assertEqual(load_model.call_count, 1)

    def test_real_vep_validates_reference_before_loading_model(self):
        import pandas as pd

        import variant_effect_prediction as vep

        variants = pd.DataFrame(
            [{"position": 1, "ref": "T", "alt": "G"}]
        )
        config = {
            "model_name": "stub",
            "window_size": 8,
            "batch_size": 1,
            "pathogenicity_threshold": -0.5,
            "benign_threshold": 0.5,
            "mock_mode": False,
        }

        with mock.patch.object(vep, "get_evo2_model") as load_model:
            with self.assertRaisesRegex(ValueError, "reference allele"):
                vep.process_variants_batch(variants, "ACGTACGT", config)

        load_model.assert_not_called()

    def test_phage_real_design_never_requests_negative_tokens(self):
        import phage_genome_design as phage

        class Generated:
            def __init__(self, sequences):
                self.sequences = sequences

        class Model:
            def __init__(self):
                self.calls = []

            def generate(self, **kwargs):
                self.calls.append(kwargs)
                return Generated(["C" * kwargs["n_tokens"]])

        model = Model()
        config = phage.resolve_config(
            None,
            {
                "model_name": "stub",
                "num_designs": 1,
                "design_length": 64,
                "generation_params": {"window_size": 1024},
            },
        )
        with mock.patch.object(phage, "get_evo2_model", return_value=model):
            designs = phage.real_design_genomes_batch("A" * 1000, config)

        prompt = model.calls[0]["prompt_seqs"][0]
        self.assertGreater(model.calls[0]["n_tokens"], 0)
        self.assertEqual(len(prompt) + model.calls[0]["n_tokens"], 64)
        self.assertEqual(designs, [prompt + "C" * model.calls[0]["n_tokens"]])
        self.assertEqual(len(designs[0]), 64)

    def test_sdpa_wrapper_supports_official_embedding_hooks(self):
        try:
            import torch
        except ModuleNotFoundError:
            self.skipTest("torch is only installed in the real runtime environment")

        from lib.evo2_loader import SDPAEvo2

        class Value:
            def detach(self):
                return self

        class Handle:
            def __init__(self):
                self.removed = False

            def remove(self):
                self.removed = True

        class Layer:
            def __init__(self):
                self.hook = None
                self.handle = Handle()

            def register_forward_hook(self, hook):
                self.hook = hook
                return self.handle

        class Inner:
            def __init__(self):
                self.layer = Layer()

            def __call__(self, input_ids, *args, **kwargs):
                self.layer.hook(None, None, Value())
                return ("logits", None)

            def get_submodule(self, name):
                self.asserted_name = name
                return self.layer

        inner = Inner()
        wrapper = SDPAEvo2(
            model=inner,
            tokenizer=mock.Mock(),
            max_seqlen=8,
        )
        logits, embeddings = wrapper(
            torch.tensor([[1, 2, 3, 4]]),
            return_embeddings=True,
            layer_names=["blocks.0"],
        )

        self.assertEqual(logits, ("logits", None))
        self.assertEqual(list(embeddings), ["blocks.0"])
        self.assertEqual(inner.asserted_name, "blocks.0")
        self.assertTrue(inner.layer.handle.removed)


if __name__ == "__main__":
    unittest.main()
