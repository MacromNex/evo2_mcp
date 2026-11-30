FROM condaforge/miniforge3:24.11.3-2

ENV DEBIAN_FRONTEND=noninteractive
WORKDIR /app

# Single env (/app/env): the MCP server and the job scripts both run with
# sys.executable, so the Evo2 model stack must live in the server env.
# PyTorch CUDA wheels bundle their own CUDA runtime; run with `--gpus all`.
RUN mamba create -y -p /app/env python=3.11 pip && mamba clean -afy
RUN /app/env/bin/pip install --no-cache-dir \
      torch==2.7.1 --index-url https://download.pytorch.org/whl/cu128
# FlashAttention-2 prebuilt wheel matching torch 2.7 / cu12 / cxx11abi / cp311
# (the default Evo2 backend requires flash_attn_2_cuda on Ampere+ GPUs).
RUN /app/env/bin/pip install --no-cache-dir \
      https://github.com/Dao-AILab/flash-attention/releases/download/v2.8.0.post2/flash_attn-2.8.0.post2+cu12torch2.7cxx11abiTRUE-cp311-cp311-linux_x86_64.whl
RUN /app/env/bin/pip install --no-cache-dir \
      evo2==0.6.0 vtx==1.1.0 huggingface_hub==2.5.0 \
      fastmcp==4.1.4 loguru==0.7.3 pandas==2.3.3 numpy==2.2.6 \
      tqdm==4.70.1 openpyxl==3.1.5 biopython==1.88 pyyaml \
    && /app/env/bin/python -c "import torch, flash_attn_2_cuda, fastmcp; print('imports ok (evo2/vortex need a GPU to import)', torch.__version__)"

# Bake the default Evo2 7B checkpoint (~13 GB) into the HF cache at the pinned
# revision. Evo2('evo2_7b') calls snapshot_download(), which resolves from the
# cache offline when HF_HUB_OFFLINE=1.
ENV HF_HOME=/opt/hf
ARG EVO2_7B_REVISION=bda0089f92582d5baabf0f22d9fc85f3588f6b58
RUN for i in 1 2 3; do \
      /app/env/bin/python -c "from huggingface_hub import snapshot_download; snapshot_download('arcinstitute/evo2_7b', revision='${EVO2_7B_REVISION}')" && break; \
      sleep 10; \
    done \
    && echo "c66645929dc1b9c631f5be656da8726f38946315dc9167000a615dd626fcecf4  /opt/hf/hub/models--arcinstitute--evo2_7b/snapshots/${EVO2_7B_REVISION}/evo2_7b.pt" | sha256sum -c - \
    && rm -rf /opt/hf/xet /opt/hf/hub/.locks
ENV HF_HUB_OFFLINE=1

COPY --chmod=a+rX src/ ./src/
COPY --chmod=a+rX scripts/ ./scripts/
COPY --chmod=a+rX configs/ ./configs/
COPY --chmod=a+rX examples/ ./examples/

# Writable runtime dirs for an arbitrary --user UID (jobs/, output/ are written by the job manager)
RUN mkdir -p /app/jobs /app/results /app/tmp /app/output \
    && chmod a+rwx /app/jobs /app/results /app/tmp /app/output

ENV HOME=/tmp \
    PYTHONUNBUFFERED=1 \
    MPLCONFIGDIR=/tmp/matplotlib \
    NUMBA_CACHE_DIR=/tmp/numba_cache \
    TORCHINDUCTOR_CACHE_DIR=/tmp/torch_cache \
    TRITON_CACHE_DIR=/tmp/triton_cache \
    PATH=/app/env/bin:$PATH
ENTRYPOINT []
CMD ["/app/env/bin/python", "src/server.py"]
