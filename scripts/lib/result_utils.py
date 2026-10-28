"""JSON result helpers for MCP job and synchronous execution."""

from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, is_dataclass
from datetime import date, datetime
from enum import Enum
from pathlib import Path
from typing import Any


def make_jsonable(value: Any) -> Any:
    """Convert common scientific Python values into JSON-native values."""

    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if is_dataclass(value):
        return make_jsonable(asdict(value))
    if isinstance(value, dict):
        return {str(key): make_jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [make_jsonable(item) for item in value]

    module = type(value).__module__
    name = type(value).__name__
    if module.startswith("numpy"):
        if hasattr(value, "tolist"):
            return make_jsonable(value.tolist())
        if hasattr(value, "item"):
            return make_jsonable(value.item())
    if module.startswith("pandas"):
        if name == "DataFrame":
            return make_jsonable(value.to_dict(orient="records"))
        if name == "Series":
            return make_jsonable(value.tolist())
    if hasattr(value, "model_dump"):
        return make_jsonable(value.model_dump())
    raise TypeError(f"Object of type {module}.{name} is not JSON serializable")


def write_json_result(
    result: Any,
    path: str | Path | None = None,
    *,
    allow_overwrite: bool = True,
) -> Path | None:
    """Atomically write a script result when a result path is requested."""

    target = path or os.environ.get("EVO2_MCP_RESULT_PATH")
    if not target:
        return None

    target_path = Path(target)
    target_path.parent.mkdir(parents=True, exist_ok=True)
    if target_path.exists() and not allow_overwrite:
        raise FileExistsError(f"Result file already exists: {target_path}")

    temporary = target_path.with_name(f".{target_path.name}.tmp")
    temporary.write_text(
        json.dumps(make_jsonable(result), indent=2, ensure_ascii=False) + "\n"
    )
    temporary.replace(target_path)
    return target_path


def emit_result(result: Any) -> None:
    """Print a result for CLI use, but only a compact summary in job mode."""

    if os.environ.get("EVO2_MCP_RESULT_PATH"):
        metadata = result.get("metadata", {}) if isinstance(result, dict) else {}
        summary = {
            "status": "success",
            "output_file": result.get("output_file")
            if isinstance(result, dict)
            else None,
            "execution_mode": metadata.get("execution_mode"),
            "num_designs": metadata.get("num_designs"),
            "num_filtered": metadata.get("num_filtered"),
            "num_sequences_processed": metadata.get("num_sequences_processed"),
            "num_variants_processed": metadata.get("num_variants_processed"),
        }
        print(json.dumps({k: v for k, v in summary.items() if v is not None}))
        return
    print(json.dumps(make_jsonable(result), indent=2))
