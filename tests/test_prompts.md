# Test Prompts for evo2 MCP Server Integration

> Manual/archival prompts, not the automated acceptance suite. Use
> `python -m unittest discover -s tests -v` for the current test matrix.
> Paths below are placeholders under `EVO2_MCP_OUTPUT_ROOT`.

## Tool Discovery Tests

### Prompt 1: List All Tools
"What MCP tools are available from evo2? Give me a brief description of each."

### Prompt 2: Tool Details
"Explain how to use the generate_dna_sequences tool, including all parameters."

## Sync Tool Tests

### Prompt 3: Basic DNA Generation
"Use generate_dna_sequences with prompts=['ATCG'], tokens=50, and save output to output/dna_test.fasta"

### Prompt 4: Variant Effect Prediction
"Run predict_variant_effects on examples/data/example_variants.csv with reference_file examples/data/NC_001422_1.fna and max_variants=10"

### Prompt 5: Sequence Scoring
"Use score_sequences on examples/data/NC_001422_1.fna with max_sequences=5"

### Prompt 6: Error Handling - Invalid File
"Try running generate_dna_sequences with input_file='/fake/path.fasta'"

### Prompt 7: Error Handling - Too Many Variants
"Try predict_variant_effects with examples/data/example_variants.csv and reference_file examples/data/NC_001422_1.fna, but set max_variants=5"

## Submit API Tests

### Prompt 8: Submit DNA Generation Job
"Submit a DNA generation job for prompts=['ATCGATCGATCG'] with 500 tokens using submit_dna_generation"

### Prompt 9: Check Job Status
"What's the status of job [JOB_ID]? Use get_job_status"

### Prompt 10: Get Job Results
"Show me the results of completed job [JOB_ID] using get_job_result"

### Prompt 11: View Job Logs
"Show the last 20 lines of logs for job [JOB_ID] using get_job_log"

### Prompt 12: List All Jobs
"List all jobs with their current status using list_jobs"

### Prompt 13: Submit Variant Effect Job
"Submit a variant effect prediction job for examples/data/example_variants.csv with reference_file examples/data/NC_001422_1.fna using submit_variant_effect_prediction"

### Prompt 14: Submit Sequence Embeddings
"Submit sequence embeddings extraction for examples/data/NC_001422_1.fna using submit_sequence_embeddings"

### Prompt 15: Cancel Running Job
"Cancel the running job [JOB_ID] using cancel_job"

## Batch Processing Tests

### Prompt 16: Batch DNA Generation
"Submit batch DNA generation with multiple prompt files using submit_batch_dna_generation"

### Prompt 17: Batch Sequence Analysis
"Process multiple files in batch: examples/data/NC_001422_1.fna using submit_batch_sequence_analysis"

### Prompt 18: Check Batch Job Status
"Get the status of batch job [BATCH_JOB_ID]"

### Prompt 19: Get Batch Results
"Get all results from the batch processing job [BATCH_JOB_ID]"

## End-to-End Scenarios

### Prompt 20: Full DNA Workflow
"Analyze DNA sequences step by step:
1. Generate 3 DNA sequences with prompts=['ATG', 'GCG', 'TAC'] using 100 tokens each
2. Score the generated sequences for quality
3. Submit embeddings extraction for the scored sequences
4. Show me the final results and analysis"

### Prompt 21: Variant Analysis Pipeline
"Complete variant analysis workflow:
1. Load the first 20 variants from examples/data/example_variants.csv with examples/data/NC_001422_1.fna
2. Predict their pathogenicity effects
3. Generate a summary report of high-impact variants"

### Prompt 22: Phage Design Workflow
"Design novel phage genomes:
1. Use examples/data/NC_001422_1.fna as reference
2. Submit phage genome design for 3 designs with target length 6000
3. Monitor progress and get results when complete"

### Prompt 23: Long-Running Task Management
"Demonstrate job management:
1. Submit a large sequence embeddings job for examples/data/NC_001422_1.fna
2. Check its status every 30 seconds
3. While it's running, submit another DNA generation job
4. List all jobs to see their status
5. Get logs from both jobs"

### Prompt 24: Error Recovery Scenario
"Test error handling and recovery:
1. Submit a job with invalid parameters
2. Show me the error message
3. Fix the parameters and resubmit
4. Verify the corrected job completes successfully"

### Prompt 25: Mixed Sync/Async Workflow
"Combine synchronous and asynchronous operations:
1. First, quickly generate 2 DNA sequences (sync)
2. Then submit a long embeddings extraction job (async)
3. While that runs, score some sequences (sync)
4. Finally, get the async results when ready"

## Performance and Stress Tests

### Prompt 26: Maximum Sync Limits
"Test synchronous tool limits:
1. Generate DNA sequences with exactly max allowed tokens
2. Score exactly max allowed sequences
3. Predict exactly max allowed variants"

### Prompt 27: Concurrent Job Submission
"Test concurrent job handling:
1. Submit 3 different jobs simultaneously
2. Check all their statuses
3. Monitor until all complete
4. Get all results"

### Prompt 28: Job Queue Management
"Test job queue behavior:
1. Submit 5 DNA generation jobs rapidly
2. List jobs to see queue status
3. Cancel the 3rd job
4. Monitor remaining jobs to completion"

## Integration and File Handling Tests

### Prompt 29: File Path Resolution
"Test file path handling:
1. Use relative paths: 'examples/data/NC_001422_1.fna'
2. Use absolute paths with the same file
3. Verify both work correctly"

### Prompt 30: Output File Management
"Test output file creation:
1. Generate sequences with custom output path
2. Score sequences with custom output path
3. Verify files are created correctly
4. Check file contents are valid"

## Advanced Feature Tests

### Prompt 31: Species-Specific Generation
"Test species-specific DNA generation:
1. Generate sequences with species='E. coli'
2. Generate sequences with species='S. cerevisiae'
3. Compare the differences in output"

### Prompt 32: Custom Analysis Parameters
"Test parameter customization:
1. Use sequence embeddings with layer='blocks.20'
2. Use sequence embeddings with layer='blocks.30'
3. Compare the embedding differences"

### Prompt 33: Large File Handling
"Test large file handling:
1. Submit variant prediction for the full examples/data/example_variants.csv file with examples/data/NC_001422_1.fna
2. Monitor memory usage and progress
3. Ensure job completes successfully"

---

## Expected Results Summary

### Sync Tools (should complete in < 60 seconds)
- `generate_dna_sequences`: Returns generated sequences in FASTA format
- `predict_variant_effects`: Returns variant pathogenicity scores
- `score_sequences`: Returns likelihood scores for sequences

### Submit API (returns job_id immediately)
- All `submit_*` tools: Return `{"status": "submitted", "job_id": "xxx"}`
- Status progression: pending → running → completed
- Results available via `get_job_result()` when completed

### Job Management
- `get_job_status()`: Returns current job state and metadata
- `get_job_log()`: Returns recent log lines
- `list_jobs()`: Returns all jobs with filtering
- `cancel_job()`: Stops running job

### Error Handling
- Invalid file paths: Clear error messages
- Parameter validation: Helpful parameter requirements
- Resource limits: Graceful handling of oversized requests

### File Outputs
- All tools create valid output files in specified locations
- FASTA files are properly formatted
- CSV files have correct headers and data
