#!/bin/sh
# Runs each test file in its own database, at the same time.
# Needs PostgreSQL (pgvector) and Redis; override the addresses with TEST_PG and TEST_REDIS.
cd "$(dirname "$0")" || exit 1
python="${PYTHON:-.venv/bin/python}"
out=$(mktemp -d); slot=0; pids=""
for file in tests/test_*.py; do
  slot=$((slot + 1)); name=$(basename "$file" .py)
  (TEST_SLOT=$slot "$python" -m pytest -q --tb=short -p no:cacheprovider "$file" >"$out/$name" 2>&1; echo $? >"$out/$name.code") &
  pids="$pids $!"
done
for pid in $pids; do wait "$pid"; done
failed=0
for code in "$out"/*.code; do
  log="${code%.code}"
  if [ "$(cat "$code")" = 0 ]; then echo "PASS $(basename "$log"): $(tail -1 "$log")"; else failed=1; echo "FAIL $(basename "$log")"; tail -${LINES_SHOWN:-60} "$log"; fi
done
rm -r "$out"; exit $failed
