#!/usr/bin/env bash
# Runs on every start: the API and the chat page on one public port.
cd "$(dirname "$0")/.."
export DATA_DIR="${DATA_DIR:-$PWD/data}"
export PYTHONPATH="$PWD"
pkill -f 'uvicorn python_backend.main' 2>/dev/null || true
nohup python -m uvicorn python_backend.main:app --host 0.0.0.0 --port 8000 > /tmp/api.log 2>&1 &
sleep 3
tail -5 /tmp/api.log || true
