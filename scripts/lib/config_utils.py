"""Configuration helpers shared by the command-line scripts."""

from __future__ import annotations

from copy import deepcopy
from typing import Any, Mapping


def _nested_value(config: Mapping[str, Any], path: tuple[str, ...]) -> Any:
    value: Any = config
    for key in path:
        if not isinstance(value, Mapping) or key not in value:
            return None
        value = value[key]
    return value


def _merge_value(current: Any, incoming: Any) -> Any:
    """Merge mappings recursively while keeping explicit scalar values."""

    if isinstance(current, Mapping) and isinstance(incoming, Mapping):
        merged = deepcopy(dict(current))
        for key, value in incoming.items():
            merged[key] = _merge_value(merged.get(key), value)
        return merged
    return deepcopy(incoming)


def merge_script_config(
    defaults: Mapping[str, Any],
    raw_config: Mapping[str, Any] | None,
    overrides: Mapping[str, Any] | None,
    aliases: Mapping[str, tuple[str, ...]],
) -> dict[str, Any]:
    """Merge defaults, a documented JSON config, and explicit CLI overrides.

    Only known keys are copied. Explicit values (including False and zero) take
    precedence over both nested JSON values and defaults.
    """

    result = deepcopy(dict(defaults))
    raw_config = raw_config or {}

    for key, path in aliases.items():
        value = _nested_value(raw_config, path)
        if value is not None:
            result[key] = _merge_value(result.get(key), value)

    for key in defaults:
        if key in raw_config and key != "mock_mode":
            result[key] = _merge_value(result.get(key), raw_config[key])

    raw_mock = raw_config.get("mock_mode")
    if isinstance(raw_mock, bool):
        result["mock_mode"] = raw_mock
    elif isinstance(raw_mock, Mapping) and "enabled" in raw_mock:
        result["mock_mode"] = bool(raw_mock["enabled"])

    real_mode = (overrides or {}).get("real_mode")
    if real_mode is True:
        result["mock_mode"] = False

    for key, value in (overrides or {}).items():
        if key != "real_mode" and value is not None and key in result:
            result[key] = _merge_value(result.get(key), value)

    return result
