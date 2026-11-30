# evo2 MCP

An MCP server and CLI for DNA generation, variant effect prediction,
embeddings, sequence scoring, and phage genome design with Evo2.

## Quick Start with Docker

### Approach 1: Pull Pre-built Image from GitHub
```bash
docker pull ghcr.io/macromnex/evo2_mcp:latest
claude mcp add evo2 -- docker run -i --rm --user `id -u`:`id -g` --gpus all --ipc=host -v `pwd`:`pwd` ghcr.io/macromnex/evo2_mcp:latest
```

### Approach 2: Build Docker Image Locally
```bash
git clone https://github.com/MacromNex/evo2_mcp.git
cd evo2_mcp
docker build -t evo2_mcp:latest .
claude mcp add evo2 -- docker run -i --rm --user `id -u`:`id -g` --gpus all --ipc=host -v `pwd`:`pwd` evo2_mcp:latest
```

**Note:** Run from your project directory; `` `pwd` `` is mounted so the server can read your inputs and write outputs.
Use absolute paths under that directory for input and output files.
The image bakes the default `evo2_7b` checkpoint (~13 GB) and FlashAttention-2, so it needs an Ampere-or-newer
GPU with at least ~20 GB of free memory. Other model variants (`evo2_1b_base`, `evo2_40b`) are not baked in.

## Requirements

- Python 3.11 or 3.12
- Linux
- Real inference: a CUDA GPU supported by the installed Evo2 and
  FlashAttention versions
- CPU-only development: `--mock-mode` is available, but it is never a
  substitute for scientific validation

Evo2 0.6.0 imports `flash_attn_2_cuda` unconditionally. FlashAttention-2
supports Ampere, Ada, and Hopper GPUs; NVIDIA T4/Turing requires a separate
compatibility build. The server does not silently fall back to mock mode when
a real model cannot load.

Before importing the real model, the default backend checks CUDA compute
capability and `flash_attn_2_cuda`. On T4/sm75 it fails with an actionable
Ampere-or-newer message and points to the explicit short-context SDPA mode;
it never converts that hardware failure into a mock success.

## Installation

### CPU / contract development

```bash
cd evo2_mcp
bash quick_setup.sh --mock-only
source env/bin/activate
```

### Real Evo2 runtime

```bash
cd evo2_mcp
bash quick_setup.sh
source env/bin/activate
```

This installs the pinned `torch==2.7.1` CUDA wheel and `evo2==0.6.0`. Install a
FlashAttention build compatible with the host GPU before importing Evo2. For a
supported Ampere/Ada/Hopper system:

```bash
pip install --no-build-isolation flash-attn==2.8.0.post2
```

The repository does not ship an `env/`, `repo/`, model checkpoint, or dataset.
Those are external runtimes and artifacts.

### T4 short-context SDPA (experimental)

The default real path still requires the official Evo2/FlashAttention runtime.
On a 16 GB Tesla T4, an explicitly enabled SDPA path can run official 7B weights
for short contexts only:

```bash
export EVO2_MCP_ATTENTION_BACKEND=sdpa
export EVO2_MCP_SDPA_CHECKPOINT=/absolute/path/to/evo2_7b.pt
export EVO2_MCP_SDPA_MAX_SEQLEN=64
export EVO2_MCP_GPU_PROFILE=evo2_mcp_sdpa
python src/server.py
```

This is not the official Evo2 deployment mode and is not valid for 6–7 kb /
500-token oracles. It never falls back implicitly: missing checkpoint, non-7B
model, or a sequence over `EVO2_MCP_SDPA_MAX_SEQLEN` fails explicitly.

## MCP server

Start over stdio:

```bash
python src/server.py
```

Register with an MCP client using the absolute paths to the server interpreter
and `src/server.py`. Example client configuration:

```json
{
  "mcpServers": {
    "evo2": {
      "command": "/abs/path/evo2_mcp/env/bin/python",
      "args": ["/abs/path/evo2_mcp/src/server.py"]
    }
  }
}
```

All model-facing tools default to `mock_mode=false`. Set `mock_mode=true` only
for interface development. Results include `metadata.execution_mode`,
`metadata.model_name`, and job provenance.

`reference_file` is required for variant effect prediction. Scores below the
pathogenic threshold are labelled pathogenic, scores above the benign
threshold are labelled benign, and values between them are uncertain.

### Tools

Synchronous:

- `generate_dna_sequences(prompts, tokens, species, output_file, mock_mode)`
- `predict_variant_effects(variants_file, reference_file, output_file, max_variants, mock_mode)`
- `score_sequences(sequences_file, output_file, normalize, max_sequences, mock_mode)`

Asynchronous:

- `submit_dna_generation`
- `submit_variant_effect_prediction`
- `submit_sequence_embeddings`
- `submit_sequence_scoring`
- `submit_phage_genome_design`
- `submit_batch_dna_generation`
- `submit_batch_sequence_analysis`

Job management:

- `get_job_status`
- `get_job_result`
- `get_job_log`
- `cancel_job`
- `list_jobs`

Asynchronous outputs are stored under `jobs/<job_id>/native`. Results are
returned as JSON through `get_job_result`; large native CSV/FASTA outputs are
referenced by path.

## CLI

Every script supports `--mock-mode` and `--real-mode`. Real mode is the
default; `--real-mode` is accepted for compatibility.

### DNA generation

```bash
python scripts/dna_generation.py \
  --prompts ACGT ATCG \
  --tokens 100 \
  --output results/sequences.fasta
```

### Variant effect prediction

Variant files must contain `position`, `ref`, and `alt`. Positions are 1-based.
The reference allele is checked against the supplied FASTA before scoring.

```bash
python scripts/variant_effect_prediction.py \
  --variants examples/data/example_variants.csv \
  --reference examples/data/NC_001422_1.fna \
  --output results/variant_predictions.csv
```

The BRCA1 workbook in `examples/data/` is a source dataset with headers
`position (hg19)`, `reference`, and `alt`. It requires a matching GRCh37 chr17
reference, which is not bundled. The PhiX174 fixture is not a valid BRCA1
reference.

### Sequence scoring

```bash
python scripts/sequence_scoring.py \
  --sequences examples/data/NC_001422_1.fna \
  --output results/sequence_scores.csv
```

Long sequences are scored with sliding windows. The window size and stride are
included in result metadata.

### Embeddings

```bash
python scripts/sequence_embeddings.py \
  --sequences examples/data/NC_001422_1.fna \
  --layer blocks.28.mlp.l3 \
  --output results/embeddings.csv
```

The default layer is `blocks.28.mlp.l3`; the output dimension is discovered
from the returned tensor. Final-token or mean pooling is recorded in metadata.

### Phage genome design

```bash
python scripts/phage_genome_design.py \
  --reference examples/data/NC_001422_1.fna \
  --num-designs 2 \
  --length 1000 \
  --output results/designed_genomes.fasta
```

If no design passes the configured filters, the command fails instead of
writing rejected designs as successful output.

## Configuration

Each script accepts `--config configs/<name>.json`. Nested documented keys are
mapped to runtime options; explicit command-line values take precedence.

Mock examples for CPU development:

```bash
python scripts/dna_generation.py --mock-mode --prompts ACGT --tokens 10
python scripts/sequence_scoring.py --mock-mode \
  --sequences examples/data/NC_001422_1.fna
```

## Testing

```bash
python -m unittest discover -s tests -v
```

The test suite covers MCP result serialization, official Evo2 API adaptation,
job lifecycle, path confinement, limits, config mapping, and error contracts.

## Safety and output rules

- Outputs are restricted to `EVO2_MCP_OUTPUT_ROOT` when set. Synchronous MCP
  calls use this root for user-requested `output_file` paths; asynchronous
  calls without an explicit filename write under `jobs/<job_id>/native`.
- Existing files and symlinks are rejected unless the executor explicitly
  allows overwrite.
- Job IDs are validated before any filesystem lookup.
- GPU work is submitted through `EVO2_MCP_GPU_SCHEDULER` (default
  `/data1024/macromnex/runtime/gpu/with_gpu.py`) using
  `EVO2_MCP_GPU_PROFILE` (default `evo2_mcp`).

## License

The Evo2 model and upstream code are distributed under their respective
licenses. Refer to the official ArcInstitute Evo2 repository.
