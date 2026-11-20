"""Opt-in Evo2 loading paths.

The default path remains the official Evo2/Vortex loader. The SDPA path is
intentionally explicit because it is only validated for short contexts on a
16 GB Tesla T4 and does not claim FlashAttention parity.
"""

from __future__ import annotations

import importlib.resources
import os
import sys
import types
from copy import deepcopy
from pathlib import Path
from typing import Any, Iterable

import yaml


DEFAULT_SDPA_MAX_SEQLEN = 64
SDPA_BACKEND = "sdpa"
FLASH_BACKEND = "flash_attention"


def attention_backend() -> str:
    value = os.environ.get("EVO2_MCP_ATTENTION_BACKEND", "").strip().lower()
    if value in {"sdpa", "torch_sdpa"}:
        return SDPA_BACKEND
    return FLASH_BACKEND


def sdpa_max_seqlen() -> int:
    raw = os.environ.get("EVO2_MCP_SDPA_MAX_SEQLEN", str(DEFAULT_SDPA_MAX_SEQLEN))
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError(f"Invalid EVO2_MCP_SDPA_MAX_SEQLEN: {raw!r}") from exc
    if value <= 0:
        raise ValueError("EVO2_MCP_SDPA_MAX_SEQLEN must be greater than zero")
    return value


def runtime_metadata() -> dict[str, Any]:
    metadata: dict[str, Any] = {"attention_backend": attention_backend()}
    if attention_backend() == SDPA_BACKEND:
        metadata["max_seqlen"] = sdpa_max_seqlen()
    return metadata


def _flash_attn_available() -> bool:
    try:
        import flash_attn_2_cuda  # noqa: F401
    except ImportError:
        return False
    return True


def preflight_runtime(model_name: str) -> dict[str, Any]:
    """Fail early with an actionable message when the selected backend is unusable."""
    import torch

    backend = attention_backend()
    if not torch.cuda.is_available():
        raise RuntimeError(
            "Evo2 requires CUDA; no CUDA device is available. "
            "The MCP server will not substitute mock mode for real inference."
        )
    index = torch.cuda.current_device()
    capability = tuple(torch.cuda.get_device_capability(index))
    device_name = torch.cuda.get_device_name(index)
    details: dict[str, Any] = {
        "attention_backend": backend,
        "device_name": device_name,
        "compute_capability": list(capability),
    }
    if backend == SDPA_BACKEND:
        if model_name != "evo2_7b":
            raise ValueError("SDPA mode currently supports only evo2_7b")
        details["max_seqlen"] = sdpa_max_seqlen()
        return details
    if capability < (8, 0):
        raise RuntimeError(
            "Evo2 FlashAttention requires compute capability 8.0+ "
            f"(Ampere or newer); detected {device_name} with capability "
            f"{capability[0]}.{capability[1]}. Set "
            "EVO2_MCP_ATTENTION_BACKEND=sdpa and configure the validated "
            "short-context SDPA checkpoint, or use a supported GPU. "
            "Mock mode is not a substitute for real inference."
        )
    if not _flash_attn_available():
        raise RuntimeError(
            "Evo2 FlashAttention backend requires an importable "
            "flash_attn_2_cuda extension; install a compatible FlashAttention-2 "
            "build for this GPU/PyTorch version, or explicitly select the "
            "short-context SDPA backend."
        )
    return details


def build_sdpa_config(config: dict[str, Any], max_seqlen: int) -> dict[str, Any]:
    if max_seqlen <= 0:
        raise ValueError("max_seqlen must be greater than zero")
    resolved = deepcopy(config)
    resolved.update(
        {
            "use_flash_attn": False,
            "use_fp8_input_projections": False,
            "use_flash_rmsnorm": False,
            "use_flash_depthwise": False,
            "use_flashfft": False,
            "use_hcs_kernel": False,
            "use_hcm_kernel": False,
            "use_hcl_kernel": False,
            "max_seqlen": int(max_seqlen),
        }
    )
    return resolved


def _sdpa_checkpoint() -> Path:
    raw = os.environ.get("EVO2_MCP_SDPA_CHECKPOINT")
    if not raw:
        raise ValueError(
            "EVO2_MCP_SDPA_CHECKPOINT is required when "
            "EVO2_MCP_ATTENTION_BACKEND=sdpa"
        )
    path = Path(raw).expanduser().resolve()
    if not path.is_file():
        raise FileNotFoundError(f"Evo2 SDPA checkpoint not found: {path}")
    return path


def _install_flash_attn_shim() -> None:
    try:
        import flash_attn_2_cuda  # noqa: F401
    except ImportError:
        shim = types.ModuleType("flash_attn_2_cuda")
        shim.__doc__ = (
            "Runtime shim for Vortex imports; SDPA mode never invokes FlashAttention."
        )
        sys.modules["flash_attn_2_cuda"] = shim


def _load_packaged_config() -> dict[str, Any]:
    config_path = importlib.resources.files("evo2").joinpath(
        "configs/evo2-7b-1m.yml"
    )
    return yaml.safe_load(config_path.read_text(encoding="utf-8"))


class SDPAEvo2:
    """Official Evo2 operations backed by the SDPA attention path."""

    attention_backend = SDPA_BACKEND

    def __init__(self, *, model: Any, tokenizer: Any, max_seqlen: int) -> None:
        self.model = model
        self.tokenizer = tokenizer
        self.max_seqlen = int(max_seqlen)

    def _check_lengths(self, lengths: Iterable[int]) -> None:
        values = [int(value) for value in lengths]
        if any(value > self.max_seqlen for value in values):
            raise ValueError(
                f"Input length exceeds EVO2_MCP_SDPA_MAX_SEQLEN={self.max_seqlen}"
            )

    def score_sequences(self, sequences: list[str], **kwargs: Any) -> list[float]:
        self._check_lengths(len(sequence) for sequence in sequences)
        from evo2.scoring import score_sequences

        return score_sequences(sequences, self.model, self.tokenizer, **kwargs)

    def generate(
        self,
        *,
        prompt_seqs: list[str],
        n_tokens: int = 500,
        **kwargs: Any,
    ) -> Any:
        self._check_lengths(len(prompt) + int(n_tokens) for prompt in prompt_seqs)
        from vortex.model.generation import generate

        return generate(
            prompt_seqs=prompt_seqs,
            model=self.model,
            tokenizer=self.tokenizer,
            n_tokens=n_tokens,
            **kwargs,
        )

    def forward(
        self,
        input_ids: Any,
        return_embeddings: bool = False,
        layer_names: list[str] | None = None,
    ) -> tuple[Any, dict[str, Any] | None]:
        import torch

        embeddings: dict[str, Any] = {}
        handles = []
        if return_embeddings:
            if layer_names is None:
                raise ValueError(
                    "layer_names must be specified when return_embeddings=True"
                )

            def hook_fn(layer_name: str):
                def hook(_, __, output: Any) -> None:
                    if isinstance(output, tuple):
                        output = output[0]
                    embeddings[layer_name] = output.detach()

                return hook

            for name in layer_names:
                layer = self.model.get_submodule(name)
                handles.append(layer.register_forward_hook(hook_fn(name)))

        try:
            with torch.no_grad():
                logits = self.model(input_ids)
            if return_embeddings:
                return logits, embeddings
            return logits, None
        finally:
            for handle in handles:
                handle.remove()

    def __call__(self, input_ids: Any, *args: Any, **kwargs: Any) -> Any:
        shape = getattr(input_ids, "shape", None)
        if shape is not None and len(shape) >= 1:
            self._check_lengths([int(shape[-1])])
        return self.forward(input_ids, *args, **kwargs)


def load_sdpa_model(model_name: str) -> SDPAEvo2:
    if model_name != "evo2_7b":
        raise ValueError("SDPA mode currently supports only evo2_7b")

    checkpoint = _sdpa_checkpoint()
    max_seqlen = sdpa_max_seqlen()
    _install_flash_attn_shim()

    from vortex.model.model import StripedHyena
    from vortex.model.tokenizer import CharLevelTokenizer
    from vortex.model.utils import dotdict, load_checkpoint

    config = build_sdpa_config(_load_packaged_config(), max_seqlen)
    model = StripedHyena(dotdict(config))
    load_checkpoint(model, str(checkpoint))
    model.eval()
    return SDPAEvo2(
        model=model,
        tokenizer=CharLevelTokenizer(512),
        max_seqlen=max_seqlen,
    )


def load_evo2_model(model_name: str) -> Any:
    """Load the selected backend without an implicit fallback."""

    preflight_runtime(model_name)
    if attention_backend() == SDPA_BACKEND:
        return load_sdpa_model(model_name)
    from evo2 import Evo2

    return Evo2(model_name)
