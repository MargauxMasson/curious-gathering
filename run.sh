#!/usr/bin/env bash
# Start the Curious Gatherings control room on http://localhost:8000
set -euo pipefail
cd "$(dirname "$0")"
if [ ! -d .venv ]; then
  uv venv -p 3.12 .venv
  uv pip install -p .venv -r requirements.txt
fi
exec .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port "${PORT:-8000}"
