#!/bin/bash
# Install strands-decider for CPU in its own virtual environment (not the kit's .venv: it brings torch).
# Usage: bash install.sh [VENV_DIR]    default VENV_DIR: .venv next to this script
# GPU hosts: install "strands-decider[cuda]" instead of the CPU torch wheels (strands-decider docs).
set -euo pipefail
cd "$(dirname "$0")"
VENV="${1:-.venv}"
uv venv "$VENV" --python 3.12
# torch and torchvision from the same CPU index; a torchvision from PyPI does not match the CPU torch
uv pip install --python "$VENV/bin/python" torch torchvision --index-url https://download.pytorch.org/whl/cpu
uv pip install --python "$VENV/bin/python" "strands-decider==0.4.0"
"$VENV/bin/python" -c "import torch, torchvision; from transformers.models.qwen3_5 import modeling_qwen3_5; print('torch', torch.__version__, 'torchvision', torchvision.__version__)"
echo "INSTALL OK: $VENV/bin/strands-decider"
