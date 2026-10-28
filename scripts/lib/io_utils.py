"""
I/O utility functions for MCP scripts.

These are extracted and simplified from repo code to minimize dependencies.
"""

import os
import re
from pathlib import Path
from typing import Union, List, Tuple, Optional
import pandas as pd


DNA_SEQUENCE_RE = re.compile(r"^[ATCGN]+$")
SEQUENCE_COLUMNS = ("sequence", "seq", "dna", "Sequence", "DNA")


def normalize_dna_sequence(sequence: object, *, source: str = "input") -> str:
    """Normalize a DNA string and reject values outside the supported alphabet."""

    value = str(sequence).strip().upper()
    if not value:
        raise ValueError(f"Empty DNA sequence in {source}")
    if not DNA_SEQUENCE_RE.fullmatch(value):
        raise ValueError(
            f"Invalid DNA sequence in {source}: only A, T, C, G, and N are allowed"
        )
    return value


def load_sequences_with_headers(
    file_path: Union[str, Path],
) -> List[Tuple[str, str]]:
    """Load sequences with source headers for FASTA, CSV, TSV, or plain text."""

    path = Path(file_path)
    if not path.is_file():
        raise FileNotFoundError(f"File not found: {path}")

    if path.suffix.lower() in {".fasta", ".fa", ".fna"}:
        return [
            (header, normalize_dna_sequence(sequence, source=str(path)))
            for header, sequence in load_sequences_from_fasta(path)
        ]

    if path.suffix.lower() in {".csv", ".tsv"}:
        separator = "\t" if path.suffix.lower() == ".tsv" else ","
        frame = pd.read_csv(path, sep=separator)
        sequence_column = next(
            (column for column in SEQUENCE_COLUMNS if column in frame.columns),
            None,
        )
        if sequence_column is None:
            raise ValueError(
                f"{path} must contain one of these sequence columns: "
                f"{', '.join(SEQUENCE_COLUMNS)}"
            )
        rows = frame[sequence_column].dropna()
        if rows.empty:
            raise ValueError(f"No sequences found in {path}")
        header_column = next(
            (
                column
                for column in ("header", "name", "id")
                if column in frame.columns
            ),
            None,
        )
        sequences = []
        for index, value in rows.items():
            header = (
                str(frame.loc[index, header_column])
                if header_column is not None
                else f"seq_{index}"
            )
            sequences.append(
                (header, normalize_dna_sequence(value, source=str(path)))
            )
        return sequences

    sequences = []
    for index, line in enumerate(path.read_text().splitlines()):
        if line.strip():
            sequences.append(
                (
                    f"seq_{index}",
                    normalize_dna_sequence(line, source=str(path)),
                )
            )
    if not sequences:
        raise ValueError(f"No sequences found in {path}")
    return sequences


def safe_output_path(
    file_path: Union[str, Path],
    *,
    allow_overwrite: bool | None = None,
) -> Path:
    """Validate an output file without following symlinks.

    ``EVO2_MCP_OUTPUT_ROOT`` scopes outputs for MCP and job execution. Direct
    CLI use defaults to the current working directory. Existing files are
    rejected unless overwrite was explicitly enabled by the executor.
    """

    if allow_overwrite is None:
        allow_overwrite = os.environ.get("EVO2_MCP_ALLOW_OVERWRITE") == "1"

    root = Path(os.environ.get("EVO2_MCP_OUTPUT_ROOT", Path.cwd())).expanduser()
    root = root.resolve()
    target = Path(file_path).expanduser()
    if not target.is_absolute():
        target = root / target
    target = target.parent.resolve() / target.name

    if target != root and root not in target.parents:
        raise ValueError(f"Output path escapes allowed root {root}: {target}")
    if target.is_symlink():
        raise ValueError(f"Refusing to write through symlink: {target}")
    if target.exists() and not allow_overwrite:
        raise FileExistsError(f"Output file already exists: {target}")
    return target


def safe_output_directory(directory: Union[str, Path]) -> Path:
    """Validate and create an output directory under the configured root."""

    root = Path(os.environ.get("EVO2_MCP_OUTPUT_ROOT", Path.cwd())).expanduser()
    root = root.resolve()
    target = Path(directory).expanduser()
    if not target.is_absolute():
        target = root / target
    target = target.resolve()
    if target != root and root not in target.parents:
        raise ValueError(f"Output directory escapes allowed root {root}: {target}")
    target.mkdir(parents=True, exist_ok=True)
    return target

def load_fasta_sequence(file_path: Union[str, Path]) -> str:
    """Load single DNA sequence from FASTA file (concatenates all sequences)."""
    file_path = Path(file_path)
    if not file_path.exists():
        raise FileNotFoundError(f"FASTA file not found: {file_path}")

    sequence = ""
    with open(file_path) as f:
        for line in f:
            if not line.startswith('>'):
                sequence += line.strip().upper()

    if not sequence:
        raise ValueError("No sequence found in FASTA file")

    return sequence

def load_sequences_from_fasta(file_path: Union[str, Path]) -> List[Tuple[str, str]]:
    """Load sequences with headers from FASTA file."""
    file_path = Path(file_path)
    if not file_path.exists():
        raise FileNotFoundError(f"FASTA file not found: {file_path}")

    sequences = []
    current_header = ""
    current_seq = ""

    with open(file_path) as f:
        for line in f:
            if line.startswith('>'):
                if current_seq:
                    sequences.append(
                        (
                            current_header,
                            normalize_dna_sequence(
                                current_seq, source=str(file_path)
                            ),
                        )
                    )
                current_header = line[1:].strip()
                current_seq = ""
            else:
                current_seq += line.strip().upper()

        if current_seq:
            sequences.append(
                (
                    current_header,
                    normalize_dna_sequence(current_seq, source=str(file_path)),
                )
            )

    if not sequences:
        raise ValueError("No sequences found in FASTA file")

    return sequences

def save_fasta(
    sequences: List[str],
    file_path: Union[str, Path],
    headers: Optional[List[str]] = None
) -> None:
    """Save sequences to FASTA file."""
    file_path = safe_output_path(file_path)
    file_path.parent.mkdir(parents=True, exist_ok=True)

    with open(file_path, 'w') as f:
        for i, seq in enumerate(sequences):
            if headers and i < len(headers):
                header = headers[i]
            else:
                header = f"sequence_{i+1}"
            f.write(f">{header}\n{seq}\n")

def save_csv(
    data: dict,
    file_path: Union[str, Path],
    index: bool = False
) -> None:
    """Save data to CSV file."""
    file_path = safe_output_path(file_path)
    file_path.parent.mkdir(parents=True, exist_ok=True)

    df = pd.DataFrame(data)
    df.to_csv(file_path, index=index)

def load_sequences_from_file(file_path: Union[str, Path]) -> List[str]:
    """Load DNA sequences from various file formats."""
    return [sequence for _, sequence in load_sequences_with_headers(file_path)]

def get_file_format(file_path: Union[str, Path]) -> str:
    """Detect file format based on extension."""
    file_path = Path(file_path)
    suffix = file_path.suffix.lower()

    format_map = {
        '.fasta': 'fasta',
        '.fa': 'fasta',
        '.fna': 'fasta',
        '.csv': 'csv',
        '.tsv': 'tsv',
        '.txt': 'text',
        '.xlsx': 'excel'
    }

    return format_map.get(suffix, 'unknown')
