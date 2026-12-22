#!/bin/bash
# Everything: page logic (Node), then the backend (pytest, in parallel halves).
set -e
cd "$(dirname "$0")/.."

echo "=== Page script and logic ==="
node tests/test_frontend.js
node tests/test_map_arc.js | tail -1

echo "=== Backend ==="
python3 -m pytest tests/test_api.py &
api=$!
python3 -m pytest tests/test_data.py
wait $api
