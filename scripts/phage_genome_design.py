#!/usr/bin/env python3
"""Design and filter bacteriophage genomes with Evo2."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

from lib.config_utils import merge_script_config
from lib.evo2_loader import load_evo2_model, runtime_metadata
from lib.io_utils import safe_output_path
from lib.result_utils import emit_result, write_json_result


DEFAULT_CONFIG: Dict[str, Any] = {
    "model_name": "evo2_7b",
    "num_designs": 5,
    "design_length": 5000,
    "mutation_rate": 0.1,
    "apply_filters": True,
    "filter_criteria": {
        "min_length": 1000,
        "max_length": 10000,
        "min_gc_content": 20,
        "max_gc_content": 80,
        "max_n_content": 5,
    },
    "generation_params": {
        "temperature": 1.2,
        "top_k": 8,
        "window_size": 1024,
    },
    "mock_mode": False,
}

CONFIG_ALIASES = {
    "model_name": ("model", "name"),
    "num_designs": ("design", "num_designs"),
    "design_length": ("design", "target_length"),
    "mutation_rate": ("design", "mutation_rate"),
    "apply_filters": ("filter_criteria", "apply_filters"),
}


def resolve_config(
    config: Optional[Dict[str, Any]],
    overrides: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    return merge_script_config(DEFAULT_CONFIG, config, overrides, CONFIG_ALIASES)


def _seed_for(value: str) -> int:
    return int.from_bytes(hashlib.sha256(value.encode()).digest()[:8], "big")


def load_reference_genome(file_path: Union[str, Path]) -> Tuple[str, str]:
    path = Path(file_path)
    if not path.is_file():
        raise FileNotFoundError(f"Reference file not found: {path}")
    header = ""
    sequence = ""
    for line in path.read_text().splitlines():
        if line.startswith(">"):
            header = line[1:].strip()
        elif line.strip():
            sequence += line.strip().upper()
    if not sequence:
        raise ValueError(f"No sequence found in reference FASTA: {path}")
    return header, sequence


def calculate_sequence_metrics(sequence: str) -> Dict[str, Any]:
    length = len(sequence)
    if not length:
        return {
            "length": 0,
            "gc_content": 0.0,
            "n_content": 0.0,
            "nucleotide_frequencies": {base: 0.0 for base in "ATCG"},
        }
    return {
        "length": length,
        "gc_content": (sequence.count("G") + sequence.count("C")) / length * 100,
        "n_content": sequence.count("N") / length * 100,
        "nucleotide_frequencies": {
            base: sequence.count(base) / length * 100 for base in "ATCG"
        },
    }


def apply_design_filters(
    sequences: List[str],
    criteria: Dict[str, float],
) -> List[Tuple[int, str]]:
    filtered = []
    for index, sequence in enumerate(sequences):
        metrics = calculate_sequence_metrics(sequence)
        if (
            criteria["min_length"] <= metrics["length"] <= criteria["max_length"]
            and criteria["min_gc_content"]
            <= metrics["gc_content"]
            <= criteria["max_gc_content"]
            and metrics["n_content"] <= criteria["max_n_content"]
        ):
            filtered.append((index, sequence))
    return filtered


def save_designed_genomes(
    sequences: List[str],
    file_path: Path,
    headers: Optional[List[str]] = None,
) -> None:
    target = safe_output_path(file_path)
    with target.open("w") as handle:
        for index, sequence in enumerate(sequences):
            header = (
                headers[index]
                if headers and index < len(headers)
                else f"designed_phage_genome_{index + 1}"
            )
            handle.write(f">{header}\n{sequence}\n")


def mock_design_genome_variant(
    reference_seq: str,
    config: Dict[str, Any],
    variant_id: int,
) -> str:
    rng = random.Random(
        _seed_for(f"{variant_id}:{reference_seq[:64]}:{config['mutation_rate']}")
    )
    sequence = list(reference_seq.upper())
    mutation_count = int(len(sequence) * float(config["mutation_rate"]))
    for position in rng.sample(
        range(len(sequence)), min(mutation_count, len(sequence))
    ):
        sequence[position] = rng.choice(
            [base for base in "ATCG" if base != sequence[position]]
        )
    target_length = int(config["design_length"])
    if len(sequence) < target_length:
        sequence.extend(
            rng.choice("ATCG") for _ in range(target_length - len(sequence))
        )
    return "".join(sequence[:target_length])


def mock_design_genomes_batch(
    reference_seq: str,
    config: Dict[str, Any],
) -> List[str]:
    return [
        mock_design_genome_variant(reference_seq, config, index)
        for index in range(int(config["num_designs"]))
    ]


def get_evo2_model(model_name: str):
    return load_evo2_model(model_name)


def real_design_genomes_batch(
    reference_seq: str,
    config: Dict[str, Any],
) -> List[str]:
    model = get_evo2_model(config["model_name"])
    design_length = int(config["design_length"])
    half_window = max(1, int(config["generation_params"]["window_size"]) // 2)
    prompt_length = min(
        max(1, design_length // 2),
        half_window,
        len(reference_seq),
    )
    prompt = reference_seq[:prompt_length]
    n_tokens = max(0, design_length - len(prompt))
    designs = []
    for _ in range(int(config["num_designs"])):
        output = model.generate(
            prompt_seqs=[prompt],
            n_tokens=n_tokens,
            temperature=float(config["generation_params"]["temperature"]),
            top_k=int(config["generation_params"]["top_k"]),
        )
        sequences = getattr(output, "sequences", None)
        if not sequences:
            raise RuntimeError("Evo2 design generation returned no sequences")
        design = prompt + sequences[0]
        if len(design) < design_length:
            raise RuntimeError(
                f"Evo2 design generated {len(design)} bases, "
                f"expected {design_length}"
            )
        designs.append(design[:design_length])
    return designs


def run_phage_genome_design(
    reference_file: Union[str, Path],
    output_file: Optional[Union[str, Path]] = None,
    config: Optional[Dict[str, Any]] = None,
    **kwargs: Any,
) -> Dict[str, Any]:
    resolved = resolve_config(config, kwargs)
    num_designs = int(resolved["num_designs"])
    design_length = int(resolved["design_length"])
    if not 1 <= num_designs <= 100:
        raise ValueError("num_designs must be between 1 and 100")
    if not 1 <= design_length <= 1_000_000:
        raise ValueError("design_length must be between 1 and 1,000,000")

    header, reference = load_reference_genome(reference_file)
    designs = (
        mock_design_genomes_batch(reference, resolved)
        if resolved["mock_mode"]
        else real_design_genomes_batch(reference, resolved)
    )
    filters_applied = bool(resolved["apply_filters"])
    filtered = (
        apply_design_filters(designs, resolved["filter_criteria"])
        if filters_applied
        else list(enumerate(designs))
    )
    filtered_indices = [index for index, _ in filtered]
    filtered_designs = [sequence for _, sequence in filtered]
    if not filtered_designs:
        raise ValueError("No designs passed the configured filters")

    output_path = None
    if output_file:
        output_path = safe_output_path(output_file)
        headers = [
            f"designed_phage_{index + 1}_from_{header}"
            for index in filtered_indices
        ]
        save_designed_genomes(filtered_designs, output_path, headers)

    result = {
        "designs": designs,
        "filtered_designs": filtered_designs,
        "reference_info": {
            "header": header,
            "metrics": calculate_sequence_metrics(reference),
        },
        "output_file": str(output_path) if output_path else None,
        "metadata": {
            **runtime_metadata(),
            "execution_mode": "mock" if resolved["mock_mode"] else "real",
            "model_name": resolved["model_name"],
            "num_designs": len(designs),
            "num_filtered": len(filtered_designs),
            "filters_applied": filters_applied,
            "filtered_indices": filtered_indices,
            "design_metrics": [
                calculate_sequence_metrics(sequence) for sequence in designs
            ],
        },
    }
    write_json_result(result)
    return result


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference", required=True)
    parser.add_argument("--model")
    parser.add_argument("--num-designs", type=int)
    parser.add_argument("--length", type=int)
    parser.add_argument("--mutation-rate", type=float)
    parser.add_argument("--temperature", type=float)
    parser.add_argument("--output", "-o")
    parser.add_argument("--output-dir")
    parser.add_argument("--config", "-c")
    parser.add_argument("--mock-mode", action="store_true", default=None)
    parser.add_argument("--real-mode", action="store_true", default=None)
    return parser


def main() -> int:
    args = _build_parser().parse_args()
    raw_config = json.loads(Path(args.config).read_text()) if args.config else None
    output_file = args.output
    output_dir = args.output_dir or os.environ.get("EVO2_MCP_OUTPUT_DIR")
    if output_dir and not output_file:
        output_file = str(Path(output_dir) / "designed_genomes.fasta")

    generation_params = None
    if args.temperature is not None:
        generation_params = {"temperature": args.temperature}
    result = run_phage_genome_design(
        args.reference,
        output_file=output_file,
        config=raw_config,
        model_name=args.model,
        num_designs=args.num_designs,
        design_length=args.length,
        mutation_rate=args.mutation_rate,
        generation_params=generation_params,
        mock_mode=True if args.mock_mode else None,
        real_mode=True if args.real_mode else None,
    )
    emit_result(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
