#!/usr/bin/env bash
# Create the local virtualenv and install the test dependencies.
#
# Usage: ./setup_dev.sh
#
# The deploy script runs the unit tests from .venv/bin/python when it exists,
# so the tests keep working even if the global Python install changes or
# disappears. Safe to re-run: an existing .venv is reused.
#
# Prerequisites:
# - Python 3.12 or newer on PATH as python3
#
# Environment overrides:
# - PYTHON: the interpreter used to create the virtualenv (default python3)

set -euo pipefail

PYTHON="${PYTHON:-python3}"

# Always run from the repo root, whatever directory this was called from
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

VENV="$REPO_ROOT/.venv"

if [ ! -x "$VENV/bin/python" ]; then
  echo "Creating virtualenv at .venv using $PYTHON..."
  "$PYTHON" -m venv "$VENV"
else
  echo "Reusing existing virtualenv at .venv"
fi

echo "Installing requirements-dev.txt..."
"$VENV/bin/python" -m pip install --upgrade pip >/dev/null
"$VENV/bin/python" -m pip install -r "$REPO_ROOT/requirements-dev.txt"

echo ""
echo "Done. Run the tests with:"
echo "  PYTHONPATH=src .venv/bin/python -m pytest tests/ -q"
