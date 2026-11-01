#!/usr/bin/env python3
"""Generate DNA sequences with Evo2 or an explicitly requested mock."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

from lib.config_utils import merge_script_config
from lib.evo2_loader import load_evo2_model, runtime_metadata
from lib.io_utils import save_fasta, safe_output_path
from lib.result_utils import emit_result, write_json_result


DEFAULT_CONFIG: Dict[str, Any] = {
    "model_name": "evo2_7b",
    "n_tokens": 100,
    "temperature": 1.0,
    "top_k": 4,
    "mock_mode": False,
}

CONFIG_ALIASES = {
    "model_name": ("model", "name"),
    "n_tokens": ("generation", "n_tokens"),
    "temperature": ("generation", "temperature"),
    "top_k": ("generation", "top_k"),
}


def resolve_config(
    config: Optional[Dict[str, Any]],
    overrides: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    return merge_script_config(DEFAULT_CONFIG, config, overrides, CONFIG_ALIASES)


def _seed_for(value: str) -> int:
    return int.from_bytes(hashlib.sha256(value.encode()).digest()[:8], "big")


def calculate_gc_content(sequence: str) -> float:
    if not sequence:
        return 0.0
    return (sequence.count("G") + sequence.count("C")) / len(sequence) * 100


def format_sequence_display(sequence: str, max_display: int = 50) -> str:
    if len(sequence) <= max_display:
        return sequence
    half = max_display // 2
    return f"{sequence[:half]}...{sequence[-half:]}"


def create_phylogenetic_tag(species: str) -> str:
    return f"<{species.replace(' ', '_').lower()}>"


def mock_generate_dna_sequences(
    prompts: List[str],
    config: Dict[str, Any],
) -> List[str]:
    nucleotides = ["A", "T", "C", "G"]
    sequences = []
    for prompt in prompts:
        rng = random.Random(_seed_for(f"{prompt}:{config['n_tokens']}"))
        sequence = prompt.upper()
        remaining = max(0, int(config["n_tokens"]) - len(prompt))
        sequence += "".join(
            rng.choices(nucleotides, weights=[0.3, 0.3, 0.2, 0.2])[0]
            for _ in range(remaining)
        )
        sequences.append(sequence)
    return sequences


def mock_generate_species_specific(
    species: str,
    config: Dict[str, Any],
) -> str:
    rng = random.Random(_seed_for(f"{species}:{config['n_tokens']}"))
    return "".join(
        rng.choices(["A", "T", "C", "G"], weights=[0.25, 0.25, 0.25, 0.25])[0]
        for _ in range(int(config["n_tokens"]))
    )


def get_evo2_model(model_name: str):
    model = load_evo2_model(model_name)
    from evo2.utils import make_phylotag_from_gbif

    return model, make_phylotag_from_gbif


def real_generate_dna_sequences(
    prompts: List[str],
    config: Dict[str, Any],
) -> List[str]:
    loaded = get_evo2_model(config.get("model_name", DEFAULT_CONFIG["model_name"]))
    model = loaded[0] if isinstance(loaded, tuple) else loaded
    output = model.generate(
        prompt_seqs=prompts,
        n_tokens=int(config["n_tokens"]),
        temperature=float(config["temperature"]),
        top_k=int(config["top_k"]),
    )
    sequences = getattr(output, "sequences", None)
    if sequences is None:
        raise RuntimeError("Evo2 generation returned no sequences")
    return list(sequences)


def real_generate_species_specific(
    species: str,
    config: Dict[str, Any],
) -> str:
    loaded = get_evo2_model(
        config.get("model_name", DEFAULT_CONFIG["model_name"])
    )
    if not isinstance(loaded, tuple):
        raise RuntimeError("Species generation requires Evo2 phylotag support")
    model, make_phylotag = loaded
    prompt = make_phylotag(species)
    output = model.generate(
        prompt_seqs=[prompt],
        n_tokens=int(config["n_tokens"]),
        temperature=float(config["temperature"]),
        top_k=int(config["top_k"]),
    )
    sequences = getattr(output, "sequences", None)
    if not sequences:
        raise RuntimeError("Evo2 generation returned no sequences")
    return sequences[0]


def _read_prompt_files(paths: List[str]) -> List[str]:
    prompts: List[str] = []
    for raw_path in paths:
        path = Path(raw_path)
        if not path.is_file():
            raise FileNotFoundError(f"Prompt file not found: {path}")
        prompts.extend(
            line.strip() for line in path.read_text().splitlines() if line.strip()
        )
    return prompts


def run_dna_generation(
    prompts: Optional[List[str]] = None,
    species: Optional[str] = None,
    output_file: Optional[Union[str, Path]] = None,
    config: Optional[Dict[str, Any]] = None,
    **kwargs: Any,
) -> Dict[str, Any]:
    resolved = resolve_config(config, kwargs)
    if not prompts and not species:
        raise ValueError("At least one prompt or a species is required")
    if species and prompts:
        raise ValueError("Use either prompts or species, not both")
    if int(resolved["n_tokens"]) <= 0:
        raise ValueError("tokens must be greater than zero")
    if any(not prompt.strip() for prompt in prompts or []):
        raise ValueError("prompts must not contain empty values")

    mock_mode = bool(resolved["mock_mode"])
    if species:
        sequence = (
            mock_generate_species_specific(species, resolved)
            if mock_mode
            else real_generate_species_specific(species, resolved)
        )
        sequences = [sequence]
        headers = [f"{species}_generated"]
    else:
        prompts = list(prompts or [])
        sequences = (
            mock_generate_dna_sequences(prompts, resolved)
            if mock_mode
            else real_generate_dna_sequences(prompts, resolved)
        )
        headers = [f"prompt_{i + 1}_{prompt[:10]}" for i, prompt in enumerate(prompts)]

    output_path = None
    if output_file:
        output_path = safe_output_path(output_file)
        save_fasta(sequences, output_path, headers)

    statistics = [
        {"length": len(sequence), "gc_content": calculate_gc_content(sequence)}
        for sequence in sequences
    ]
    result = {
        "sequences": sequences,
        "output_file": str(output_path) if output_path else None,
        "metadata": {
            **runtime_metadata(),
            "execution_mode": "mock" if mock_mode else "real",
            "model_name": resolved["model_name"],
            "species": species,
            "prompts": prompts,
            "statistics": statistics,
        },
    }
    write_json_result(result)
    return result


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prompts", nargs="+")
    parser.add_argument("--prompt-files", nargs="+")
    parser.add_argument("--batch-mode", action="store_true")
    parser.add_argument("--species")
    parser.add_argument("--model")
    parser.add_argument("--tokens", type=int)
    parser.add_argument("--temperature", type=float)
    parser.add_argument("--top-k", type=int)
    parser.add_argument("--output", "-o")
    parser.add_argument("--output-dir")
    parser.add_argument("--config", "-c")
    parser.add_argument("--mock-mode", action="store_true", default=None)
    parser.add_argument("--real-mode", action="store_true", default=None)
    return parser


def main() -> int:
    args = _build_parser().parse_args()
    raw_config = json.loads(Path(args.config).read_text()) if args.config else None
    prompts = list(args.prompts or [])
    if args.prompt_files:
        prompts.extend(_read_prompt_files(args.prompt_files))

    output_file = args.output
    output_dir_value = args.output_dir or os.environ.get("EVO2_MCP_OUTPUT_DIR")
    if output_dir_value and output_file is None:
        output_file = Path(output_dir_value) / "dna_sequences.fasta"

    overrides = {
        "model_name": args.model,
        "n_tokens": args.tokens,
        "temperature": args.temperature,
        "top_k": args.top_k,
        "mock_mode": True if args.mock_mode else None,
        "real_mode": True if args.real_mode else None,
    }
    result = run_dna_generation(
        prompts=prompts or None,
        species=args.species,
        output_file=output_file,
        config=raw_config,
        **overrides,
    )
    emit_result(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
