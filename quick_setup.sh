#!/bin/bash
# Quick setup script for Evo2 MCP
# DNA sequence analysis using the Evo2 foundation model

set -e
cd "$(dirname "$0")"

echo "Setting up Evo2 MCP..."

# Create conda/mamba environment with Python 3.10
(command -v mamba >/dev/null 2>&1 && mamba create -p ./env python=3.10 -y) || \
(command -v conda >/dev/null 2>&1 && conda create -p ./env python=3.10 -y) || \
(echo "Warning: Neither mamba nor conda found, creating venv instead" && python3 -m venv ./env)

# Install Python dependencies
./env/bin/pip install pandas numpy tqdm pathlib typing

# Install additional dependencies
./env/bin/pip install loguru --ignore-installed
./env/bin/pip install openpyxl biopython

# Install MCP dependencies
./env/bin/pip install --ignore-installed fastmcp

echo "Setup complete for Evo2 MCP!"
echo "To activate: conda activate ./env"
