#!/usr/bin/env python3
"""Extract pooled DNA embeddings using the official Evo2 forward API."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

import numpy as np
import pandas as pd

from lib.config_utils import merge_script_config
from lib.evo2_loader import load_evo2_model, runtime_metadata
from lib.io_utils import load_sequences_from_file, safe_output_path
from lib.result_utils import emit_result, write_json_result


DEFAULT_CONFIG: Dict[str, Any] = {
    "model_name": "evo2_7b",
    "layer_name": "blocks.28.mlp.l3",
    "embedding_dim": 4096,
    "max_length": 2048,
    "max_sequences": 1000,
    "batch_size": 1,
    "use_final_token": True,
    "mock_mode": False,
}

CONFIG_ALIASES = {
    "model_name": ("model", "name"),
    "layer_name": ("embedding", "layer_name"),
    "max_length": ("embedding", "max_length"),
    "batch_size": ("processing", "batch_size"),
    "use_final_token": ("embedding", "use_final_token"),
    "max_sequences": ("processing", "max_sequences"),
}


def resolve_config(
    config: Optional[Dict[str, Any]],
    overrides: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    return merge_script_config(DEFAULT_CONFIG, config, overrides, CONFIG_ALIASES)


def _seed_for(value: str) -> int:
    return int.from_bytes(hashlib.sha256(value.encode()).digest()[:8], "big")


def load_sequences(file_path: Union[str, Path]) -> List[str]:
    return load_sequences_from_file(Path(file_path))


def save_embeddings_csv(
    embeddings: np.ndarray,
    sequences: List[str],
    file_path: Path,
    metadata: Optional[Dict[str, Any]] = None,
) -> None:
    target = safe_output_path(file_path)
    if embeddings.ndim != 2:
        raise ValueError(f"Embeddings must be 2-D, got shape {embeddings.shape}")
    data: Dict[str, Any] = {"sequence": sequences}
    for index in range(embeddings.shape[1]):
        data[f"embedding_{index}"] = embeddings[:, index]
    if metadata:
        for key, values in metadata.items():
            if len(values) == len(sequences):
                data[key] = values
    pd.DataFrame(data).to_csv(target, index=False)


def pool_token_embeddings(
    embeddings: np.ndarray,
    *,
    use_final_token: bool,
) -> np.ndarray:
    array = np.asarray(embeddings)
    if array.ndim == 2:
        array = array[np.newaxis, ...]
    if array.ndim != 3:
        raise ValueError(
            f"Expected token embeddings with 2 or 3 dimensions, got {array.shape}"
        )
    return array[:, -1, :] if use_final_token else array.mean(axis=1)


def mock_extract_embeddings(
    sequences: List[str],
    config: Dict[str, Any],
) -> np.ndarray:
    dimension = int(config["embedding_dim"])
    rows = []
    for sequence in sequences:
        rng = np.random.default_rng(_seed_for(sequence))
        embedding = rng.normal(0, 0.1, dimension)
        embedding[0] = (
            (sequence.count("G") + sequence.count("C")) / len(sequence)
            if sequence
            else 0.0
        )
        embedding[1] = min(len(sequence) / int(config["max_length"]), 1.0)
        rows.append(embedding)
    return np.asarray(rows)


def get_evo2_model(model_name: str):
    return load_evo2_model(model_name)


def real_extract_embeddings(
    sequences: List[str],
    config: Dict[str, Any],
) -> np.ndarray:
    import torch

    model = get_evo2_model(config["model_name"])
    model_device = next(
        (parameter.device for parameter in model.model.parameters()),
        None,
    )
    rows = []
    for sequence in sequences:
        input_ids = torch.tensor(
            model.tokenizer.tokenize(sequence),
            dtype=torch.int,
        ).unsqueeze(0)
        if model_device is not None:
            input_ids = input_ids.to(model_device)
        _, embedding_map = model(
            input_ids,
            return_embeddings=True,
            layer_names=[config["layer_name"]],
        )
        if config["layer_name"] not in embedding_map:
            raise RuntimeError(
                f"Layer {config['layer_name']} was not returned by Evo2"
            )
        token_embeddings = (
            embedding_map[config["layer_name"]].detach().float().cpu().numpy()
        )
        rows.append(
            pool_token_embeddings(
                token_embeddings,
                use_final_token=bool(config["use_final_token"]),
            )[0]
        )
    return np.asarray(rows)


def run_sequence_embeddings(
    sequences_file: Union[str, Path, List[str]],
    output_file: Optional[Union[str, Path]] = None,
    config: Optional[Dict[str, Any]] = None,
    **kwargs: Any,
) -> Dict[str, Any]:
    resolved = resolve_config(config, kwargs)
    max_sequences = int(resolved["max_sequences"])
    if max_sequences <= 0:
        raise ValueError("max_sequences must be greater than zero")
    sequences = (
        list(sequences_file)
        if isinstance(sequences_file, list)
        else load_sequences(Path(sequences_file))
    )
    if not sequences:
        raise ValueError("No sequences found")
    sequences = [
        sequence[: int(resolved["max_length"])]
        for sequence in sequences[:max_sequences]
    ]

    embeddings = (
        mock_extract_embeddings(sequences, resolved)
        if resolved["mock_mode"]
        else real_extract_embeddings(sequences, resolved)
    )
    output_path = None
    if output_file:
        output_path = safe_output_path(output_file)
        save_embeddings_csv(embeddings, sequences, output_path)

    result = {
        "embeddings": embeddings,
        "sequences": sequences,
        "output_file": str(output_path) if output_path else None,
        "metadata": {
            **runtime_metadata(),
            "execution_mode": "mock" if resolved["mock_mode"] else "real",
            "model_name": resolved["model_name"],
            "layer_name": resolved["layer_name"],
            "pooling": "final_token" if resolved["use_final_token"] else "mean",
            "embedding_shape": list(embeddings.shape),
            "num_sequences_processed": len(sequences),
            "max_sequences": max_sequences,
            "sequence_stats": [
                {
                    "length": len(sequence),
                    "gc_content": (
                        (sequence.count("G") + sequence.count("C")) / len(sequence)
                        if sequence
                        else 0.0
                    ),
                    "n_content": (
                        sequence.count("N") / len(sequence) if sequence else 0.0
                    ),
                }
                for sequence in sequences
            ],
        },
    }
    write_json_result(result)
    return result


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sequences", required=True)
    parser.add_argument("--model")
    parser.add_argument("--layer")
    parser.add_argument("--max-length", type=int)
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
        output_file = str(Path(output_dir) / "embeddings.csv")
    result = run_sequence_embeddings(
        args.sequences,
        output_file=output_file,
        config=raw_config,
        model_name=args.model,
        layer_name=args.layer,
        max_length=args.max_length,
        mock_mode=True if args.mock_mode else None,
        real_mode=True if args.real_mode else None,
    )
    emit_result(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
