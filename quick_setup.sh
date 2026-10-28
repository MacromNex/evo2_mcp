#!/bin/bash
# Reproducible setup for evo2_mcp.
# The mock-only mode installs the MCP/data stack. The default mode also
# installs the pinned PyTorch and Evo2 runtime.

set -euo pipefail
cd "$(dirname "$0")"

ENV_DIR="./env"
MOCK_ONLY=0
WITH_FLASH_ATTN=0
UV_BIN="$(command -v uv || true)"
INDEX_URL="${PIP_INDEX_URL:-https://pypi.tuna.tsinghua.edu.cn/simple}"
if [ -n "$UV_BIN" ]; then
  export UV_PYTHON_INSTALL_DIR="${UV_PYTHON_INSTALL_DIR:-/data1024/macromnex/runtime/evo2_mcp/uv-python}"
fi
for argument in "$@"; do
  case "$argument" in
    --mock-only) MOCK_ONLY=1 ;;
    --with-flash-attn) WITH_FLASH_ATTN=1 ;;
    *) echo "Unknown argument: $argument" >&2; exit 2 ;;
  esac
done

if [ ! -x "$ENV_DIR/bin/python" ]; then
  if [ -n "$UV_BIN" ]; then
    "$UV_BIN" venv --python 3.11 "$ENV_DIR"
  elif command -v mamba >/dev/null 2>&1; then
    mamba create -p "$ENV_DIR" python=3.11 -y
  elif command -v conda >/dev/null 2>&1; then
    conda create -p "$ENV_DIR" python=3.11 -y
  elif command -v python3.11 >/dev/null 2>&1; then
    python3.11 -m venv "$ENV_DIR"
  else
    echo "Python 3.11, uv, mamba, or conda is required." >&2
    exit 2
  fi
fi

PYTHON="$ENV_DIR/bin/python"
"$PYTHON" - <<'PY'
import sys
if sys.version_info < (3, 11):
    raise SystemExit("evo2_mcp requires Python 3.11 or newer")
PY

if "$PYTHON" -m pip --version >/dev/null 2>&1; then
  pip_install() { "$PYTHON" -m pip install --index-url "$INDEX_URL" "$@"; }
elif [ -n "$UV_BIN" ]; then
  pip_install() { "$UV_BIN" pip install --python "$PYTHON" --index-url "$INDEX_URL" "$@"; }
else
  "$PYTHON" -m ensurepip --upgrade
  pip_install() { "$PYTHON" -m pip install --index-url "$INDEX_URL" "$@"; }
fi

pip_install --upgrade pip
pip_install \
  'fastmcp==4.1.4' 'loguru==0.7.3' 'pandas==2.3.3' 'numpy==2.2.6' \
  'tqdm==4.70.1' 'openpyxl==3.1.5' 'biopython==1.88'

if [ "$MOCK_ONLY" -eq 0 ]; then
  if [ -n "$UV_BIN" ]; then
    "$UV_BIN" pip install --python "$PYTHON" \
      --index-url https://download.pytorch.org/whl/cu128 \
      'torch==2.7.1'
  else
    "$PYTHON" -m pip install \
      --index-url https://download.pytorch.org/whl/cu128 \
      'torch==2.7.1'
  fi
  pip_install 'evo2==0.6.0'
fi

if [ "$WITH_FLASH_ATTN" -eq 1 ]; then
  echo "Installing FlashAttention; this requires a compatible NVIDIA GPU and CUDA toolkit."
  pip_install --no-build-isolation 'flash-attn==2.8.0.post2'
fi

echo "Setup complete for Evo2 MCP."
echo "Activate with: source $ENV_DIR/bin/activate"
if [ "$MOCK_ONLY" -eq 0 ]; then
  echo "Real Evo2 requires a compatible FlashAttention build before importing evo2."
fi
