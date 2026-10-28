"""MCP server for Evo2 DNA analysis.

All scientific work executes in short-lived child processes. This keeps MCP
stdio clean, avoids blocking the server, and gives real inference a single GPU
scheduler boundary.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, List, Optional

from loguru import logger

script_dir = Path(__file__).parent.resolve()
mcp_root = script_dir.parent
scripts_dir = mcp_root / "scripts"

from fastmcp import FastMCP
from jobs.manager import job_manager


mcp = FastMCP("evo2")


def _run_script(
    script_name: str,
    args: dict[str, Any],
    *,
    mock_mode: bool,
    timeout_seconds: int,
) -> dict[str, Any]:
    try:
        arguments = dict(args)
        if mock_mode:
            arguments["mock-mode"] = True
        result = job_manager.run_sync_script(
            str(scripts_dir / script_name),
            arguments,
            job_name=f"sync_{Path(script_name).stem}",
            real_mode=not mock_mode,
            output_root=os.environ.get(
                "EVO2_MCP_OUTPUT_ROOT", str(mcp_root / "output")
            ),
            timeout_seconds=timeout_seconds,
        )
    except Exception as exc:
        logger.exception(f"{script_name} failed")
        return {"status": "error", "error": str(exc)}
    if isinstance(result, dict) and result.get("status") == "success":
        return result
    return result


def _submit_script(
    script_name: str,
    args: dict[str, Any],
    *,
    job_name: Optional[str],
    mock_mode: bool,
    output_dir: Optional[str] = None,
) -> dict[str, Any]:
    try:
        arguments = dict(args)
        if mock_mode:
            arguments["mock-mode"] = True
        return job_manager.submit_job(
            str(scripts_dir / script_name),
            arguments,
            job_name=job_name,
            real_mode=not mock_mode,
            output_dir=output_dir,
        )
    except Exception as exc:
        logger.exception(f"Could not submit {script_name}")
        return {"status": "error", "error": str(exc)}


@mcp.tool()
def get_job_status(job_id: str) -> dict:
    """Get the status of a submitted job."""
    return job_manager.get_job_status(job_id)


@mcp.tool()
def get_job_result(job_id: str) -> dict:
    """Get the results of a completed job."""
    return job_manager.get_job_result(job_id)


@mcp.tool()
def get_job_log(job_id: str, tail: int = 50) -> dict:
    """Get log output from a running or completed job."""
    return job_manager.get_job_log(job_id, tail)


@mcp.tool()
def cancel_job(job_id: str) -> dict:
    """Cancel a running job."""
    return job_manager.cancel_job(job_id)


@mcp.tool()
def list_jobs(status: Optional[str] = None) -> dict:
    """List all submitted jobs, optionally filtered by status."""
    return job_manager.list_jobs(status)


@mcp.tool()
def generate_dna_sequences(
    prompts: List[str],
    tokens: int = 100,
    species: Optional[str] = None,
    output_file: Optional[str] = None,
    mock_mode: bool = False,
) -> dict:
    """Generate DNA sequences using the real Evo2 model by default."""
    return _run_script(
        "dna_generation.py",
        {
            "prompts": prompts,
            "tokens": tokens,
            "species": species,
            "output": output_file,
        },
        mock_mode=mock_mode,
        timeout_seconds=2700,
    )


@mcp.tool()
def predict_variant_effects(
    variants_file: str,
    reference_file: str,
    output_file: Optional[str] = None,
    max_variants: int = 100,
    mock_mode: bool = False,
) -> dict:
    """Predict variant effects using 1-based variant positions."""
    return _run_script(
        "variant_effect_prediction.py",
        {
            "variants": variants_file,
            "reference": reference_file,
            "output": output_file,
            "max-variants": max_variants,
        },
        mock_mode=mock_mode,
        timeout_seconds=2700,
    )


@mcp.tool()
def score_sequences(
    sequences_file: str,
    output_file: Optional[str] = None,
    normalize: bool = False,
    max_sequences: int = 50,
    mock_mode: bool = False,
) -> dict:
    """Score DNA sequences with the real Evo2 model by default."""
    return _run_script(
        "sequence_scoring.py",
        {
            "sequences": sequences_file,
            "output": output_file,
            "normalize": normalize,
            "max-sequences": max_sequences,
        },
        mock_mode=mock_mode,
        timeout_seconds=2700,
    )


@mcp.tool()
def submit_dna_generation(
    prompts: List[str],
    tokens: int = 1000,
    species: Optional[str] = None,
    output_dir: Optional[str] = None,
    job_name: Optional[str] = None,
    mock_mode: bool = False,
) -> dict:
    """Submit DNA generation for background processing."""
    return _submit_script(
        "dna_generation.py",
        {"prompts": prompts, "tokens": tokens, "species": species},
        job_name=job_name,
        mock_mode=mock_mode,
        output_dir=output_dir,
    )


@mcp.tool()
def submit_variant_effect_prediction(
    variants_file: str,
    reference_file: str,
    output_dir: Optional[str] = None,
    job_name: Optional[str] = None,
    mock_mode: bool = False,
) -> dict:
    """Submit variant effect prediction for background processing."""
    return _submit_script(
        "variant_effect_prediction.py",
        {"variants": variants_file, "reference": reference_file},
        job_name=job_name,
        mock_mode=mock_mode,
        output_dir=output_dir,
    )


@mcp.tool()
def submit_sequence_embeddings(
    sequences_file: str,
    layer: str = "blocks.28.mlp.l3",
    output_dir: Optional[str] = None,
    job_name: Optional[str] = None,
    mock_mode: bool = False,
) -> dict:
    """Submit sequence embedding extraction for background processing."""
    return _submit_script(
        "sequence_embeddings.py",
        {"sequences": sequences_file, "layer": layer},
        job_name=job_name,
        mock_mode=mock_mode,
        output_dir=output_dir,
    )


@mcp.tool()
def submit_sequence_scoring(
    sequences_file: str,
    normalize: bool = True,
    output_dir: Optional[str] = None,
    job_name: Optional[str] = None,
    mock_mode: bool = False,
) -> dict:
    """Submit sequence scoring for background processing."""
    return _submit_script(
        "sequence_scoring.py",
        {"sequences": sequences_file, "normalize": normalize},
        job_name=job_name,
        mock_mode=mock_mode,
        output_dir=output_dir,
    )


@mcp.tool()
def submit_phage_genome_design(
    reference_file: str,
    num_designs: int = 5,
    target_length: int = 5000,
    output_dir: Optional[str] = None,
    job_name: Optional[str] = None,
    mock_mode: bool = False,
) -> dict:
    """Submit bacteriophage genome design for background processing."""
    return _submit_script(
        "phage_genome_design.py",
        {
            "reference": reference_file,
            "num-designs": num_designs,
            "length": target_length,
        },
        job_name=job_name,
        mock_mode=mock_mode,
        output_dir=output_dir,
    )


@mcp.tool()
def submit_batch_dna_generation(
    prompt_files: List[str],
    tokens: int = 500,
    output_dir: Optional[str] = None,
    job_name: Optional[str] = None,
    mock_mode: bool = False,
) -> dict:
    """Submit batch DNA generation for one or more prompt files."""
    return _submit_script(
        "dna_generation.py",
        {
            "prompt-files": prompt_files,
            "tokens": tokens,
            "batch-mode": True,
        },
        job_name=job_name,
        mock_mode=mock_mode,
        output_dir=output_dir,
    )


@mcp.tool()
def submit_batch_sequence_analysis(
    sequence_files: List[str],
    analysis_type: str = "all",
    output_dir: Optional[str] = None,
    job_name: Optional[str] = None,
    mock_mode: bool = False,
) -> dict:
    """Submit scoring and/or embedding analysis for multiple sequence files."""
    return _submit_script(
        "batch_sequence_analysis.py",
        {
            "sequence-files": sequence_files,
            "analysis-type": analysis_type,
        },
        job_name=job_name,
        mock_mode=mock_mode,
        output_dir=output_dir,
    )


if __name__ == "__main__":
    mcp.run()
