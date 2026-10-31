# Evo2 MCP Scripts

All scripts default to real Evo2 inference. Pass `--mock-mode` only for
interface and data-flow tests.

## Common behavior

- Python 3.11+ and the packages installed by `quick_setup.sh`
- JSON config files are validated and mapped explicitly
- Missing inputs fail with a non-zero exit code
- Existing output files and symlinks are rejected unless
  `EVO2_MCP_ALLOW_OVERWRITE=1` is set by an executor
- `EVO2_MCP_RESULT_PATH` enables an atomic JSON result for MCP job execution
- `EVO2_MCP_OUTPUT_ROOT` confines user-requested output paths
- `EVO2_MCP_GPU_SCHEDULER` and `EVO2_MCP_GPU_PROFILE` select the real-mode
  GPU scheduler and profile
- `EVO2_MCP_ATTENTION_BACKEND=sdpa` enables the opt-in short-context T4 path;
  it additionally requires `EVO2_MCP_SDPA_CHECKPOINT` and respects
  `EVO2_MCP_SDPA_MAX_SEQLEN` (default 64).
- Real inference requires a compatible Evo2/FlashAttention environment

## Commands

```bash
# DNA generation
python scripts/dna_generation.py --mock-mode \
  --prompts ACGT ATCG --tokens 50 --output results/sequences.fasta

# Variant effects (1-based positions, reference validation)
python scripts/variant_effect_prediction.py --mock-mode \
  --variants examples/data/example_variants.csv \
  --reference examples/data/NC_001422_1.fna \
  --output results/variants.csv

# Sequence scoring with sliding windows
python scripts/sequence_scoring.py --mock-mode \
  --sequences examples/data/NC_001422_1.fna \
  --output results/scores.csv

# Embeddings via official forward hooks
python scripts/sequence_embeddings.py --mock-mode \
  --sequences examples/data/NC_001422_1.fna \
  --layer blocks.28.mlp.l3 \
  --output results/embeddings.csv

# Phage designs (fails if no design passes filters)
python scripts/phage_genome_design.py --mock-mode \
  --reference examples/data/NC_001422_1.fna \
  --num-designs 2 --length 1000 \
  --output results/designs.fasta
```

## Configuration

Each JSON file under `configs/` documents nested runtime settings. Examples:

```bash
python scripts/dna_generation.py --mock-mode \
  --config configs/dna_generation_config.json --prompts ACGT
python scripts/sequence_scoring.py --mock-mode \
  --config configs/sequence_scoring_config.json \
  --sequences examples/data/NC_001422_1.fna
```

Explicit command-line options override config files.

## Limits

- `max_variants` defaults to 1000
- `max_sequences` defaults to 1000
- `num_designs` is limited to 100
- `design_length` is limited to 1,000,000 bases

## Shared modules

- `lib/config_utils.py`: nested config mapping and precedence
- `lib/io_utils.py`: FASTA/CSV loading and confined output paths
- `lib/result_utils.py`: JSON-native result serialization
