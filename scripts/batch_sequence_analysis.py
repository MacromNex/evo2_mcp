#!/usr/bin/env python3
"""Run scoring and/or embedding analysis for multiple sequence files."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from lib.result_utils import emit_result, write_json_result
from lib.io_utils import safe_output_directory
from lib.evo2_loader import runtime_metadata
from sequence_embeddings import run_sequence_embeddings
from sequence_scoring import run_sequence_scoring


def run_batch(
    sequence_files: list[str],
    *,
    analysis_type: str,
    output_dir: Path,
    mock_mode: bool,
) -> dict:
    if analysis_type not in {"scoring", "embeddings", "all"}:
        raise ValueError("analysis_type must be scoring, embeddings, or all")
    if not sequence_files:
        raise ValueError("At least one sequence file is required")

    result_path = os.environ.pop("EVO2_MCP_RESULT_PATH", None)
    files: dict[str, dict] = {}
    try:
        output_names: dict[str, int] = {}
        for raw_path in sequence_files:
            path = Path(raw_path)
            if not path.is_file():
                raise FileNotFoundError(f"Sequence file not found: {path}")
            output_name = path.stem
            occurrence = output_names.get(output_name, 0)
            output_names[output_name] = occurrence + 1
            if occurrence:
                output_name = f"{output_name}-{occurrence + 1}"
            entry: dict[str, object] = {"input_file": str(path), "analysis": {}}
            if analysis_type in {"scoring", "all"}:
                entry["analysis"]["scoring"] = run_sequence_scoring(
                    path,
                    output_file=output_dir / f"{output_name}.scores.csv",
                    mock_mode=mock_mode,
                    normalize_scores=False,
                )
            if analysis_type in {"embeddings", "all"}:
                entry["analysis"]["embeddings"] = run_sequence_embeddings(
                    path,
                    output_file=output_dir / f"{output_name}.embeddings.csv",
                    mock_mode=mock_mode,
                )
            files[str(path)] = entry
    finally:
        if result_path:
            os.environ["EVO2_MCP_RESULT_PATH"] = result_path

    result = {
        "files": files,
        "metadata": {
            **runtime_metadata(),
            "execution_mode": "mock" if mock_mode else "real",
            "analysis_type": analysis_type,
            "num_files": len(files),
        },
    }
    write_json_result(result)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sequence-files", nargs="+", required=True)
    parser.add_argument(
        "--analysis-type",
        choices=["scoring", "embeddings", "all"],
        default="all",
    )
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--mock-mode", action="store_true")
    parser.add_argument("--real-mode", action="store_true")
    args = parser.parse_args()
    output_dir = safe_output_directory(Path(args.output_dir))
    result = run_batch(
        args.sequence_files,
        analysis_type=args.analysis_type,
        output_dir=output_dir,
        mock_mode=bool(args.mock_mode),
    )
    emit_result(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
