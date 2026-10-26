#!/usr/bin/env bash
# Oracle fix: installs the corrected allocator and transport over the
# buggy ones and leaves /app/arqmux in a state that must score reward 1.
set -euo pipefail
cp "$(dirname "$0")/reference_allocator.py" /app/arqmux/allocator.py
cp "$(dirname "$0")/reference_solver.py" /app/arqmux/transport.py
echo "reference fix applied to /app/arqmux/allocator.py and /app/arqmux/transport.py"
