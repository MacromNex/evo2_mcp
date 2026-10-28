#!/usr/bin/env python3
"""Score DNA sequences with the official Evo2 likelihood API."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

import numpy as np
import pandas as pd

from lib.config_utils import merge_script_config
from lib.io_utils import safe_output_path
from lib.result_utils import emit_result, write_json_result


DEFAULT_CONFIG: Dict[str, Any] = {
    "model_name": "evo2_7b",
    "window_size": 1024,
    "stride": 512,
    "batch_size": 4,
    "normalize_scores": False,
    "max_sequences": 1000,
    "mock_mode": False,
}

CONFIG_ALIASES = {
    "model_name": ("model", "name"),
    "window_size": ("scoring", "window_size"),
    "stride": ("scoring", "stride"),
    "batch_size": ("scoring", "batch_size"),
    "normalize_scores": ("scoring", "normalize_scores"),
    "max_sequences": ("processing", "max_sequences"),
}


def resolve_config(
    config: Optional[Dict[str, Any]],
    overrides: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    return merge_script_config(DEFAULT_CONFIG, config, overrides, CONFIG_ALIASES)


def _seed_for(value: str) -> int:
    return int.from_bytes(hashlib.sha256(value.encode()).digest()[:8], "big")


def load_sequences_from_fasta(
    file_path: Union[str, Path],
) -> List[Tuple[str, str]]:
    path = Path(file_path)
    if not path.is_file():
        raise FileNotFoundError(f"FASTA file not found: {path}")

    sequences: List[Tuple[str, str]] = []
    header = ""
    sequence = ""
    for line in path.read_text().splitlines():
        if line.startswith(">"):
            if sequence:
                sequences.append((header, sequence))
            header = line[1:].strip()
            sequence = ""
        elif line.strip():
            sequence += line.strip().upper()
    if sequence:
        sequences.append((header, sequence))
    if not sequences:
        raise ValueError(f"No sequences found in FASTA file: {path}")
    return sequences


def sliding_window_sequences(
    sequence: str,
    window_size: int,
    stride: int,
) -> List[str]:
    if window_size <= 0 or stride <= 0:
        raise ValueError("window_size and stride must be positive")
    if len(sequence) <= window_size:
        return [sequence]
    starts = list(range(0, len(sequence) - window_size + 1, stride))
    if not starts or starts[-1] + window_size < len(sequence):
        starts.append(max(0, len(sequence) - window_size))
    return [sequence[start : start + window_size] for start in starts]


def calculate_gc_content(sequence: str) -> float:
    return 0.0 if not sequence else (
        sequence.count("G") + sequence.count("C")
    ) / len(sequence) * 100


def calculate_n_content(sequence: str) -> float:
    return 0.0 if not sequence else sequence.count("N") / len(sequence) * 100


def mock_score_sequence(sequence: str, config: Dict[str, Any]) -> float:
    rng = random.Random(_seed_for(sequence))
    gc_content = calculate_gc_content(sequence)
    n_content = calculate_n_content(sequence)
    length_factor = min(len(sequence) / max(int(config["window_size"]), 1), 1.0)
    gc_balance = 1 - abs(gc_content - 50) / 50
    counts = [sequence.count(base) for base in "ATCG"]
    total = sum(counts)
    entropy = 0.0
    if total:
        probabilities = [count / total for count in counts if count]
        entropy = -sum(p * np.log2(p) for p in probabilities)
    return (
        gc_balance * 0.5
        - n_content * 2.0
        + entropy / 2.0 * 0.3
        + length_factor * 0.2
        + rng.uniform(-0.1, 0.1)
    )


def mock_score_sequences_batch(
    sequences: List[str],
    config: Dict[str, Any],
) -> List[float]:
    return [mock_score_sequence(sequence, config) for sequence in sequences]


def get_evo2_model(model_name: str):
    from evo2 import Evo2

    return Evo2(model_name)


def real_score_sequences_batch(
    sequences: List[str],
    config: Dict[str, Any],
) -> List[float]:
    model = get_evo2_model(config["model_name"])
    scores: List[float] = []
    for sequence in sequences:
        windows = sliding_window_sequences(
            sequence,
            int(config["window_size"]),
            int(config["stride"]),
        )
        window_scores = model.score_sequences(
            windows,
            batch_size=int(config["batch_size"]),
            prepend_bos=False,
            reduce_method="mean",
        )
        weights = [len(window) for window in windows]
        scores.append(
            float(np.average(np.asarray(window_scores, dtype=float), weights=weights))
        )
    return scores


def run_sequence_scoring(
    sequences_file: Union[str, Path, List[str]],
    output_file: Optional[Union[str, Path]] = None,
    config: Optional[Dict[str, Any]] = None,
    **kwargs: Any,
) -> Dict[str, Any]:
    resolved = resolve_config(config, kwargs)
    max_sequences = int(resolved["max_sequences"])
    if max_sequences <= 0:
        raise ValueError("max_sequences must be greater than zero")

    if isinstance(sequences_file, list):
        sequences = [(f"seq_{index}", sequence) for index, sequence in enumerate(sequences_file)]
    else:
        path = Path(sequences_file)
        if not path.is_file():
            raise FileNotFoundError(f"Sequence file not found: {path}")
        if path.suffix.lower() in {".fasta", ".fa", ".fna"}:
            sequences = load_sequences_from_fasta(path)
        else:
            sequences = [
                (f"seq_{index}", line.strip().upper())
                for index, line in enumerate(path.read_text().splitlines())
                if line.strip()
            ]
        if not sequences:
            raise ValueError(f"No sequences found in file: {path}")

    sequences = sequences[:max_sequences]
    headers = [header for header, _ in sequences]
    sequence_values = [sequence for _, sequence in sequences]

    scores = (
        mock_score_sequences_batch(sequence_values, resolved)
        if resolved["mock_mode"]
        else real_score_sequences_batch(sequence_values, resolved)
    )
    if resolved["normalize_scores"] and scores:
        std_score = float(np.std(scores))
        if std_score > 0:
            mean_score = float(np.mean(scores))
            scores = [(score - mean_score) / std_score for score in scores]

    sequence_stats = [
        {
            "length": len(sequence),
            "gc_content": calculate_gc_content(sequence),
            "n_content": calculate_n_content(sequence),
        }
        for sequence in sequence_values
    ]
    results_df = pd.DataFrame(
        {
            "header": headers,
            "sequence": sequence_values,
            "likelihood_score": scores,
            "length": [item["length"] for item in sequence_stats],
            "gc_content": [item["gc_content"] for item in sequence_stats],
            "n_content": [item["n_content"] for item in sequence_stats],
        }
    )

    output_path = None
    if output_file:
        output_path = safe_output_path(output_file)
        results_df.to_csv(output_path, index=False)

    result = {
        "scores": scores,
        "sequences": sequence_values,
        "headers": headers,
        "output_file": str(output_path) if output_path else None,
        "metadata": {
            "execution_mode": "mock" if resolved["mock_mode"] else "real",
            "model_name": resolved["model_name"],
            "num_sequences": len(sequence_values),
            "num_sequences_processed": len(sequence_values),
            "scoring_mode": "sliding_window_mean",
            "window_size": int(resolved["window_size"]),
            "stride": int(resolved["stride"]),
            "normalized_across_batch": bool(resolved["normalize_scores"]),
            "score_stats": {
                "mean": float(np.mean(scores)) if scores else None,
                "std": float(np.std(scores)) if scores else None,
                "min": float(np.min(scores)) if scores else None,
                "max": float(np.max(scores)) if scores else None,
            },
            "sequence_stats": sequence_stats,
        },
    }
    write_json_result(result)
    return result


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sequences", required=True)
    parser.add_argument("--model")
    parser.add_argument("--window-size", type=int)
    parser.add_argument("--stride", type=int)
    parser.add_argument("--max-sequences", type=int)
    normalize = parser.add_mutually_exclusive_group()
    normalize.add_argument("--normalize", action="store_true", default=None)
    normalize.add_argument("--no-normalize", action="store_true", default=None)
    parser.add_argument("--output", "-o")
    parser.add_argument("--output-dir")
    parser.add_argument("--config", "-c")
    parser.add_argument("--mock-mode", action="store_true")
    parser.add_argument("--real-mode", action="store_true")
    return parser


def main() -> int:
    args = _build_parser().parse_args()
    raw_config = json.loads(Path(args.config).read_text()) if args.config else None
    output_file = args.output
    output_dir = args.output_dir or os.environ.get("EVO2_MCP_OUTPUT_DIR")
    if output_dir and not output_file:
        output_file = str(Path(output_dir) / "sequence_scores.csv")
    result = run_sequence_scoring(
        args.sequences,
        output_file=output_file,
        config=raw_config,
        model_name=args.model,
        window_size=args.window_size,
        stride=args.stride,
        max_sequences=args.max_sequences,
        normalize_scores=(
            True
            if args.normalize
            else False if args.no_normalize else None
        ),
        mock_mode=True if args.mock_mode else False,
    )
    emit_result(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
