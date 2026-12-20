#!/usr/bin/env bash
# Start the Python edition: one process serving REST API on 9527 and UI on 6866.
set -e
cd "$(dirname "$0")"
export PYTHONPATH="$(pwd)/.pydeps:$(pwd)"
exec python3 serve.py
