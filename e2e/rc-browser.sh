#!/bin/bash
# Isolated, serial production-mode Chrome checks. Run at the repository root.
set -eu
: "${FSLD16:?Set the extracted FSLD feature directory}"
: "${EXTRA17:?Set the additional feature directory}"
: "${OUT:?Set a fresh directory for local logs}"
PY="${PY:-$PWD/backend/.venv/bin/python}"
export NEXT_TELEMETRY_DISABLED=1 HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=2 POCKET_TORCH_THREADS=1
export POCKET_PART_MATCH_WEIGHTS="$PWD/.local-models/part-match-v1.json"
export POCKET_SKETCH_WEIGHTS="$PWD/.local-models/sketch-25-intent.json"
unset POCKET_GROUPING_MODE
mkdir -p "$OUT"
failures=0
check() {
  local label="$1"
  shift
  if "$PY" "$@" > "$OUT/$label.log" 2>&1; then
    echo "PASS $label"
  else
    echo "FAIL $label"
    tail -18 "$OUT/$label.log"
    failures=$((failures + 1))
  fi
}
harmony() {
  local label="$1"
  shift
  check "$label" e2e/harmonic_browser.py "$FSLD16" "$EXTRA17" "$@"
}
harmony mobile --drift --mobile
harmony suggested --piano
harmony pitch --piano --pitch
harmony timing --piano --timing
harmony alternate-vocal --drift
check auto-desktop e2e/library_project_browser.py
check auto-mobile e2e/library_project_browser.py --mobile
check full-library e2e/context_browser.py "$FSLD16" "$EXTRA17"
check model-desktop e2e/model_first_flow.py --browser
check model-mobile e2e/model_first_flow.py --browser --mobile
unset POCKET_PART_MATCH_WEIGHTS POCKET_SKETCH_WEIGHTS
check desktop e2e/musician_flow.py
check recovery e2e/musician_flow.py --mobile
check lost e2e/musician_flow.py --lost-receipt
check slow e2e/musician_flow.py --slow-read
exit "$failures"
