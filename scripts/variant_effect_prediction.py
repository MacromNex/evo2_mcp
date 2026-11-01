#!/usr/bin/env python3
"""Zero-shot variant effect prediction using 1-based genomic positions."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

import numpy as np
import pandas as pd

from lib.config_utils import merge_script_config
from lib.evo2_loader import load_evo2_model, runtime_metadata
from lib.io_utils import safe_output_path
from lib.result_utils import emit_result, write_json_result


DEFAULT_CONFIG: Dict[str, Any] = {
    "model_name": "evo2_7b",
    "window_size": 512,
    "batch_size": 1,
    "pathogenicity_threshold": -0.5,
    "benign_threshold": 0.5,
    "max_variants": 1000,
    "mock_mode": False,
}

CONFIG_ALIASES = {
    "model_name": ("model", "name"),
    "window_size": ("processing", "window_size"),
    "batch_size": ("processing", "batch_size"),
    "pathogenicity_threshold": ("scoring", "pathogenicity_threshold"),
    "benign_threshold": ("scoring", "benign_threshold"),
    "max_variants": ("processing", "max_variants"),
}


def resolve_config(
    config: Optional[Dict[str, Any]],
    overrides: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    return merge_script_config(DEFAULT_CONFIG, config, overrides, CONFIG_ALIASES)


def _seed_for(value: str) -> int:
    return int.from_bytes(hashlib.sha256(value.encode()).digest()[:8], "big")


def _normalize_column(name: object) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(name).strip().lower()).strip("_")


def _canonical_columns(columns: List[object]) -> Dict[str, object]:
    lookup = {_normalize_column(column): column for column in columns}
    position = next(
        (
            original
            for normalized, original in lookup.items()
            if normalized in {"position", "pos", "start"}
            or normalized.startswith("position_")
        ),
        None,
    )
    ref = next(
        (
            original
            for normalized, original in lookup.items()
            if normalized in {"ref", "reference", "ref_allele"}
        ),
        None,
    )
    alt = next(
        (
            original
            for normalized, original in lookup.items()
            if normalized in {"alt", "alternative", "alt_allele"}
        ),
        None,
    )
    return {"position": position, "ref": ref, "alt": alt}


def _read_variant_table(path: Path) -> pd.DataFrame:
    if path.suffix.lower() in {".xlsx", ".xls"}:
        raw = pd.read_excel(path, header=None)
        for index in range(min(10, len(raw))):
            columns = _canonical_columns(raw.iloc[index].tolist())
            if all(columns.values()):
                frame = raw.iloc[index + 1 :].copy()
                frame.columns = raw.iloc[index].tolist()
                return frame.reset_index(drop=True)
        raise ValueError("Variants file must contain position, ref, and alt columns")

    frame = pd.read_csv(path, sep=None, engine="python")
    if not all(_canonical_columns(list(frame.columns)).values()):
        raise ValueError("Variants file must contain position, ref, and alt columns")
    return frame


def load_variants_file(file_path: Union[str, Path]) -> pd.DataFrame:
    path = Path(file_path)
    if not path.is_file():
        raise FileNotFoundError(f"Variants file not found: {path}")
    try:
        frame = _read_variant_table(path)
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(f"Could not read variants file {path}: {exc}") from exc

    columns = _canonical_columns(list(frame.columns))
    if not all(columns.values()):
        raise ValueError("Variants file must contain position, ref, and alt columns")

    normalized = frame[
        [columns["position"], columns["ref"], columns["alt"]]
    ].copy()
    normalized.columns = ["position", "ref", "alt"]
    normalized = normalized.dropna(subset=["position", "ref", "alt"])
    if normalized.empty:
        raise ValueError("Variants file contains no complete variants")

    normalized["position"] = pd.to_numeric(normalized["position"], errors="raise")
    if (normalized["position"] % 1 != 0).any():
        raise ValueError("Variant positions must be positive integers")
    if (normalized["position"] < 1).any():
        raise ValueError("Variant positions must be 1-based positive integers")
    normalized["position"] = normalized["position"].astype(int)
    normalized["ref"] = normalized["ref"].astype(str).str.upper().str.strip()
    normalized["alt"] = normalized["alt"].astype(str).str.upper().str.strip()
    if not normalized["ref"].str.fullmatch(r"[ATCGN]+").all():
        raise ValueError("Only ATCGN reference alleles are supported")
    if not normalized["alt"].str.fullmatch(r"[ATCGN]+").all():
        raise ValueError("Only ATCGN alternate alleles are supported")
    if (normalized["ref"].str.len() != normalized["alt"].str.len()).any():
        raise ValueError("Indels are not supported; ref and alt must match length")
    return normalized.reset_index(drop=True)


def load_fasta_sequence(file_path: Union[str, Path]) -> str:
    path = Path(file_path)
    if not path.is_file():
        raise FileNotFoundError(f"Reference FASTA not found: {path}")
    sequence = "".join(
        line.strip().upper()
        for line in path.read_text().splitlines()
        if not line.startswith(">")
    )
    if not sequence:
        raise ValueError(f"No sequence found in reference FASTA: {path}")
    return sequence


def get_variant_field(row: pd.Series, possible_names: List[str]):
    for name in possible_names:
        if name in row.index and pd.notna(row[name]):
            return row[name]
    return None


def classify_pathogenicity(
    delta_score: float,
    pathogenic_threshold: float = -0.5,
    benign_threshold: float = 0.5,
) -> str:
    if pathogenic_threshold >= benign_threshold:
        raise ValueError("pathogenic_threshold must be less than benign_threshold")
    if delta_score < pathogenic_threshold:
        return "Pathogenic"
    if delta_score > benign_threshold:
        return "Benign"
    return "Uncertain"


def mock_score_variant(
    reference_seq: str,
    position: int,
    ref_allele: str,
    alt_allele: str,
    config: Dict[str, Any],
) -> float:
    rng = random.Random(_seed_for(f"{position}:{ref_allele}:{alt_allele}"))
    if ref_allele == alt_allele:
        base_score = rng.uniform(-0.1, 0.1)
    elif (ref_allele, alt_allele) in {
        ("A", "G"),
        ("G", "A"),
        ("C", "T"),
        ("T", "C"),
    }:
        base_score = rng.uniform(-1.5, 0.5)
    else:
        base_score = rng.uniform(-2.0, 0.2)
    if position % 3 == 0:
        base_score -= 0.3
    return base_score + rng.uniform(-0.2, 0.2)


def get_evo2_model(model_name: str):
    return load_evo2_model(model_name)


def real_score_variant(
    reference_seq: str,
    position: int,
    ref_allele: str,
    alt_allele: str,
    config: Dict[str, Any],
    model: Any = None,
) -> float:
    position_index = int(position) - 1
    if position_index < 0 or position_index + len(ref_allele) > len(reference_seq):
        raise ValueError(f"Variant position {position} is outside the reference")
    observed = reference_seq[position_index : position_index + len(ref_allele)]
    if observed != ref_allele:
        raise ValueError(
            f"reference allele mismatch at position {position}: "
            f"expected {observed}, received {ref_allele}"
        )

    window_size = int(config["window_size"])
    start = max(0, position_index - window_size // 2)
    end = min(len(reference_seq), start + window_size)
    ref_window = reference_seq[start:end]
    relative_start = position_index - start
    alt_window = (
        ref_window[:relative_start]
        + alt_allele
        + ref_window[relative_start + len(ref_allele) :]
    )
    if model is None:
        model = get_evo2_model(config["model_name"])
    scores = model.score_sequences(
        [ref_window, alt_window],
        batch_size=int(config["batch_size"]),
        prepend_bos=False,
        reduce_method="mean",
    )
    return float(scores[1] - scores[0])


def process_variants_batch(
    variants_df: pd.DataFrame,
    reference_seq: str,
    config: Dict[str, Any],
) -> pd.DataFrame:
    results = []
    model = None
    for index, row in variants_df.iterrows():
        position = int(row["position"])
        ref_allele = str(row["ref"])
        alt_allele = str(row["alt"])
        position_index = position - 1
        if position_index < 0 or position_index + len(ref_allele) > len(reference_seq):
            raise ValueError(f"Variant position {position} is outside the reference")
        observed = reference_seq[
            position_index : position_index + len(ref_allele)
        ]
        if observed != ref_allele:
            raise ValueError(
                f"reference allele mismatch at position {position}: "
                f"expected {observed}, received {ref_allele}"
            )
        if config["mock_mode"]:
            delta_score = mock_score_variant(
                reference_seq, position, ref_allele, alt_allele, config
            )
        else:
            if model is None:
                model = get_evo2_model(config["model_name"])
            delta_score = real_score_variant(
                reference_seq, position, ref_allele, alt_allele, config, model
            )
        results.append(
            {
                "position": position,
                "ref_allele": ref_allele,
                "alt_allele": alt_allele,
                "delta_likelihood": delta_score,
                "prediction": classify_pathogenicity(
                    delta_score,
                    float(config["pathogenicity_threshold"]),
                    float(config["benign_threshold"]),
                ),
                "confidence": abs(delta_score),
            }
        )
        if (index + 1) % 100 == 0:
            print(f"Processed {index + 1} variants...")
    return pd.DataFrame(results)


def run_variant_effect_prediction(
    variants_file: Union[str, Path],
    reference_file: Optional[Union[str, Path]] = None,
    output_file: Optional[Union[str, Path]] = None,
    config: Optional[Dict[str, Any]] = None,
    **kwargs: Any,
) -> Dict[str, Any]:
    resolved = resolve_config(config, kwargs)
    if not reference_file:
        raise ValueError("reference_file is required for variant effect prediction")
    max_variants = int(resolved["max_variants"])
    if max_variants <= 0:
        raise ValueError("max_variants must be greater than zero")

    variants = load_variants_file(variants_file).head(max_variants)
    reference_seq = load_fasta_sequence(reference_file)
    predictions = process_variants_batch(variants, reference_seq, resolved)

    output_path = None
    if output_file:
        output_path = safe_output_path(output_file)
        predictions.to_csv(output_path, index=False)

    summary = {
        "total_variants": len(predictions),
        "pathogenic": int((predictions["prediction"] == "Pathogenic").sum()),
        "benign": int((predictions["prediction"] == "Benign").sum()),
        "uncertain": int((predictions["prediction"] == "Uncertain").sum()),
    }
    if not predictions.empty:
        values = predictions["delta_likelihood"]
        summary.update(
            {
                "mean_delta_likelihood": float(values.mean()),
                "std_delta_likelihood": float(values.std(ddof=0)),
                "min_delta_likelihood": float(values.min()),
                "max_delta_likelihood": float(values.max()),
            }
        )
    result = {
        "predictions": predictions,
        "output_file": str(output_path) if output_path else None,
        "metadata": {
            **runtime_metadata(),
            "execution_mode": "mock" if resolved["mock_mode"] else "real",
            "model_name": resolved["model_name"],
            "num_variants_processed": len(predictions),
            "coordinate_system": "1-based",
            "variants_file": str(Path(variants_file).resolve()),
            "reference_file": str(Path(reference_file).resolve()),
            "summary_stats": summary,
        },
    }
    write_json_result(result)
    return result


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--variants", required=True)
    parser.add_argument("--reference", required=True)
    parser.add_argument("--model")
    parser.add_argument("--window-size", type=int)
    parser.add_argument("--threshold", type=float)
    parser.add_argument("--benign-threshold", type=float)
    parser.add_argument("--max-variants", type=int)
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
        output_file = str(Path(output_dir) / "variant_predictions.csv")
    result = run_variant_effect_prediction(
        args.variants,
        args.reference,
        output_file=output_file,
        config=raw_config,
        model_name=args.model,
        window_size=args.window_size,
        pathogenicity_threshold=args.threshold,
        benign_threshold=args.benign_threshold,
        max_variants=args.max_variants,
        mock_mode=True if args.mock_mode else None,
        real_mode=True if args.real_mode else None,
    )
    emit_result(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
