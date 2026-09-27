#!/usr/bin/env python3
"""Test script for evo2 MCP server."""

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent / "src"))

from server import mcp
import json

def test_sync_dna_generation():
    """Test synchronous DNA generation."""
    print("Testing synchronous DNA generation...")
    result = mcp.call_tool("generate_dna_sequences", {
        "prompts": ["ACGT", "ATCG"],
        "tokens": 50
    })
    print(f"Result: {json.dumps(result, indent=2)}")
    assert result.get("status") == "success"
    print("✓ DNA generation test passed")

def test_job_management():
    """Test job management tools."""
    print("\nTesting job management...")

    # List jobs
    result = mcp.call_tool("list_jobs", {})
    print(f"List jobs result: {json.dumps(result, indent=2)}")
    assert result.get("status") == "success"
    print("✓ List jobs test passed")

def test_submit_dna_generation():
    """Test submit API for DNA generation."""
    print("\nTesting submit DNA generation...")
    result = mcp.call_tool("submit_dna_generation", {
        "prompts": ["ACGTACGT"],
        "tokens": 100,
        "job_name": "test_job"
    })
    print(f"Submit result: {json.dumps(result, indent=2)}")
    assert result.get("status") == "submitted"
    job_id = result.get("job_id")

    # Check status
    status_result = mcp.call_tool("get_job_status", {"job_id": job_id})
    print(f"Status result: {json.dumps(status_result, indent=2)}")

    print("✓ Submit DNA generation test passed")
    return job_id

if __name__ == "__main__":
    try:
        test_sync_dna_generation()
        test_job_management()
        job_id = test_submit_dna_generation()

        print(f"\n✅ All tests passed!")
        print(f"Submitted job ID: {job_id}")
        print(f"You can check its status with: get_job_status('{job_id}')")

    except Exception as e:
        print(f"\n❌ Test failed: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)