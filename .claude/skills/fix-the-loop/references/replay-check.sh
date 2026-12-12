#!/usr/bin/env bash
# The replay check: every saved run directory replays the same, byte for byte, before and
# after a change to the loop. No inference, no key, no spend.
#
#   replay-check.sh save    OUT_DIR RUN_DIR ...   before the change: keep each replay's output
#   replay-check.sh compare OUT_DIR RUN_DIR ...   after it: name each run directory that differs
#
# Ends with "replay diffs: <k> of <n>" and exits 1 when k is not 0.
set -u
mode=${1:-}
out=${2:-}
if [ "$mode" != save ] && [ "$mode" != compare ] || [ -z "$out" ] || [ $# -lt 3 ]; then
  echo "usage: $0 save|compare OUT_DIR RUN_DIR ..." >&2
  exit 2
fi
shift 2
mkdir -p "$out"
n=0
k=0
for run in "$@"; do
  run=${run%/}
  name=$(printf '%s' "$run" | tr '/' '_')
  got=$(uv run --quiet auto-hillclimb replay "$run" 2>&1)
  n=$((n + 1))
  if [ "$mode" = save ]; then
    printf '%s' "$got" > "$out/$name.txt"
  elif [ "$got" != "$(cat "$out/$name.txt" 2>/dev/null)" ]; then
    echo "DIFF $run"
    k=$((k + 1))
  fi
done
if [ "$mode" = save ]; then
  echo "saved $n replay(s) in $out"
  exit 0
fi
echo "replay diffs: $k of $n"
[ "$k" -eq 0 ]
