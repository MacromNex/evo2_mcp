# Manual Test Scenarios for evo2 MCP Integration

> Archived manual scenarios. The automated matrix is
> `python -m unittest discover -s tests -v` / `python tests/run_integration_tests.py`.
> Output paths are illustrative and must stay under `EVO2_MCP_OUTPUT_ROOT`.

## Prerequisites

1. Ensure the MCP server is registered and connected:
   ```bash
   claude mcp list
   ```
   Should show: `evo2: ... - ✓ Connected`

2. Start Claude Code and verify MCP servers are loaded

## Test Scenario 1: Tool Discovery
**Test**: Can Claude discover and list all available tools?

**Expected Result**: Should list 15 tools with descriptions.

---

## Test Scenario 2: Basic DNA Generation (Sync Tool)
**Test**: Generate a small DNA sequence synchronously.

**Prompt**:
```
Use the generate_dna_sequences tool to generate DNA sequences with these parameters:
- prompts: ["ATCGATCG"]
- tokens: 50
- output_file: "output/test_dna.fasta"

Show me the generated sequences.
```

**Expected Result**:
- Tool executes within 60 seconds
- Returns generated DNA sequences
- Creates output file at specified path
- Sequences are valid DNA (only ATCG characters)

---

## Test Scenario 3: Variant Effect Prediction (Sync Tool)
**Test**: Predict effects for a small set of variants.

**Prompt**:
```
Use the predict_variant_effects tool with these parameters:
- variants_file: "examples/data/example_variants.csv"
- reference_file: "examples/data/NC_001422_1.fna"
- max_variants: 5
- output_file: "output/test_variants.csv"

Show me the predicted effects for the first 5 variants.
```

**Expected Result**:
- Tool executes within 60 seconds
- Returns pathogenicity scores
- Creates CSV output file
- Shows clear variant effect predictions

---

## Test Scenario 4: Sequence Scoring (Sync Tool)
**Test**: Score DNA sequences for quality.

**Prompt**:
```
Use the score_sequences tool with these parameters:
- sequences_file: "examples/data/NC_001422_1.fna"
- output_file: "output/test_scores.csv"
- normalize: true
- max_sequences: 3

Show me the sequence quality scores.
```

**Expected Result**:
- Tool executes within 60 seconds
- Returns likelihood scores
- Creates CSV output file with scores
- Shows scoring statistics

---

## Test Scenario 5: Submit API Workflow
**Test**: Complete async job workflow (submit → status → result).

**Prompt 5a - Submit Job**:
```
Submit a DNA generation job using submit_dna_generation with these parameters:
- prompts: ["ATCGATCGATCGATCG"]
- tokens: 200
- output_dir: "output/async_test"
- job_name: "test_long_dna_generation"

What job ID was returned?
```

**Expected Result**: Returns job_id immediately (e.g., "abc12345")

**Prompt 5b - Check Status**:
```
Check the status of job [JOB_ID] using get_job_status.
```

**Expected Result**: Shows status (pending/running/completed) with timestamps

**Prompt 5c - Get Results** (when completed):
```
Get the results of completed job [JOB_ID] using get_job_result.
```

**Expected Result**: Returns generated DNA sequences and metadata

**Prompt 5d - View Logs**:
```
Show the last 20 lines of logs for job [JOB_ID] using get_job_log.
```

**Expected Result**: Shows execution logs from the job

---

## Test Scenario 6: Job Management
**Test**: List and manage multiple jobs.

**Prompt 6a - List Jobs**:
```
List all submitted jobs using list_jobs. Show their current status.
```

**Expected Result**: Shows all jobs with status, timestamps, names

**Prompt 6b - Submit Another Job**:
```
Submit a sequence embeddings job using submit_sequence_embeddings:
- sequences_file: "examples/data/NC_001422_1.fna"
- layer: "blocks.28.mlp.l3"
- job_name: "test_embeddings"
```

**Prompt 6c - List Jobs Again**:
```
List all jobs again to see both jobs.
```

**Expected Result**: Shows both jobs in the list

---

## Test Scenario 7: Batch Processing
**Test**: Submit and monitor batch jobs.

**Prompt**:
```
Submit a batch sequence analysis job using submit_batch_sequence_analysis:
- sequence_files: ["examples/data/NC_001422_1.fna"]
- analysis_type: "all"
- output_dir: "output/batch_test"
- job_name: "test_batch_analysis"

Monitor its progress and show results when complete.
```

**Expected Result**:
- Returns batch job_id
- Job processes multiple analysis types
- Results include both scoring and embeddings

---

## Test Scenario 8: Error Handling
**Test**: How tools handle invalid inputs.

**Prompt 8a - Invalid File**:
```
Try to use generate_dna_sequences with a non-existent file:
- prompts: ["ATCG"]
- output_file: "/invalid/path/test.fasta"

What error message is returned?
```

**Expected Result**: Clear error message about invalid path

**Prompt 8b - Invalid Parameters**:
```
Try predict_variant_effects with max_variants=0. What happens?
```

**Expected Result**: Parameter validation error

---

## Test Scenario 9: Large File Handling
**Test**: How tools handle larger datasets.

**Prompt**:
```
Submit variant effect prediction for the full variant file:
- Use submit_variant_effect_prediction
- variants_file: "examples/data/example_variants.csv"
- reference_file: "examples/data/NC_001422_1.fna"
- job_name: "large_variant_test"

This file has many variants - it should be handled as an async job.
```

**Expected Result**:
- Job submitted successfully
- Handles large file without memory issues
- Processes in background

---

## Test Scenario 10: Phage Genome Design
**Test**: Advanced phage genome design capability.

**Prompt**:
```
Submit a phage genome design job using submit_phage_genome_design:
- reference_file: "examples/data/NC_001422_1.fna"
- num_designs: 2
- target_length: 5000
- job_name: "test_phage_design"

Monitor progress and show results when complete.
```

**Expected Result**:
- Generates novel phage genome designs
- Results include designed sequences and metadata

---

## Test Scenario 11: File Path Resolution
**Test**: Relative vs absolute paths.

**Prompt**:
```
Test file path handling by running the same tool with:
1. Relative path: "examples/data/NC_001422_1.fna"
2. Absolute path: "<REPO>/examples/data/NC_001422_1.fna"

Use score_sequences for both and verify both work.
```

**Expected Result**: Both relative and absolute paths work correctly

---

## Test Scenario 12: Job Cancellation
**Test**: Cancel running jobs.

**Prompt 12a - Submit Long Job**:
```
Submit a long-running phage design job:
- Use submit_phage_genome_design with num_designs=5
```

**Prompt 12b - Cancel Job**:
```
Cancel the job [JOB_ID] using cancel_job while it's running.
```

**Expected Result**: Job is cancelled gracefully, status shows "cancelled"

---

## Success Criteria Checklist

### ✅ Tool Discovery
- [ ] All 15 tools are discoverable
- [ ] Tool descriptions are clear and helpful
- [ ] Parameters are documented

### ✅ Sync Tools (< 60 seconds)
- [ ] `generate_dna_sequences` works with small inputs
- [ ] `predict_variant_effects` works with limited variants
- [ ] `score_sequences` works with few sequences
- [ ] All sync tools return results quickly
- [ ] Output files are created correctly

### ✅ Submit API Workflow
- [ ] Jobs submit immediately with job_id
- [ ] `get_job_status` shows progression: pending → running → completed
- [ ] `get_job_result` returns results for completed jobs
- [ ] `get_job_log` shows execution logs
- [ ] Job metadata is preserved correctly

### ✅ Job Management
- [ ] `list_jobs` shows all jobs with filtering
- [ ] Multiple concurrent jobs can be tracked
- [ ] `cancel_job` works for running jobs
- [ ] Job names and timestamps are preserved

### ✅ Batch Processing
- [ ] Batch jobs handle multiple inputs
- [ ] Batch results are aggregated correctly
- [ ] Batch jobs show in job list appropriately

### ✅ Error Handling
- [ ] Invalid file paths return clear errors
- [ ] Parameter validation works correctly
- [ ] Large files are handled gracefully
- [ ] Resource limits are enforced

### ✅ File Handling
- [ ] Both relative and absolute paths work
- [ ] Output files are created in correct locations
- [ ] File formats are valid (FASTA, CSV)
- [ ] Path resolution is consistent

### ✅ Advanced Features
- [ ] Phage genome design works correctly
- [ ] Species-specific generation works
- [ ] Layer selection for embeddings works
- [ ] Complex parameter combinations work

---

## Troubleshooting Guide

### Issue: "Tool not found"
- Check: `claude mcp list` shows evo2 connected
- Solution: Restart Claude Code or re-register MCP server

### Issue: "ModuleNotFoundError"
- Check: Python path and environment activation
- Solution: Verify correct Python interpreter in MCP config

### Issue: "Job stuck in pending"
- Check: Job manager is running, jobs directory exists
- Solution: Check job logs for errors

### Issue: "File not found"
- Check: File paths are correct, files exist
- Solution: Use absolute paths or verify working directory

### Issue: "Permission denied"
- Check: Write permissions for output directories
- Solution: Create output directories or change permissions

---

## Performance Benchmarks

### Expected Performance
- **Sync tools**: Complete within 10-60 seconds
- **Job submission**: Return job_id within 1-2 seconds
- **Status checks**: Return status within 1 second
- **Small jobs**: Complete within 1-5 minutes
- **Large jobs**: May take 10+ minutes but show progress

### Resource Usage
- **Memory**: Tools should handle files up to 100MB
- **Disk**: Output files created in specified locations
- **CPU**: Background jobs don't block other operations
