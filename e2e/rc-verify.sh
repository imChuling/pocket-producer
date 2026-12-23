#!/bin/bash
# Local acceptance for the Library and Projects workflow. No deployments, API keys or remote probes.
set -eu
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 NEXT_TELEMETRY_DISABLED=1
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=2 POCKET_TORCH_THREADS=1
export PY="${PY:-$PWD/backend/.venv/bin/python}"
export PYTHONPATH="$PWD/backend:$PWD/e2e${PYTHONPATH:+:$PYTHONPATH}"
export OUT="${OUT:-$(mktemp -d)}"
export FSLD16="${FSLD16:-$PWD/features/fsld16}"
export EXTRA17="${EXTRA17:-$PWD/features/extra17}"
export PARTS15="${PARTS15:-$PWD/features/parts15}"
unset POCKET_GROUPING_MODE POCKET_PART_MATCH_WEIGHTS POCKET_SKETCH_WEIGHTS POCKET_RESEARCH_MODELS
mkdir -p "$OUT"
echo "Writing results to $OUT"
case "${1:-}" in
  core)
    "$PY" -m pip check
    "$PY" -m ruff check e2e
    (cd research && "$PY" -m ruff check .)
    (cd backend && "$PY" -m ruff check . && "$PY" -m pytest -q tests -rs --tb=short)
    "$PY" -m pytest -q research/tests e2e -rs --tb=short
    "$PY" research/check_paper_numbers.py
    (cd frontend && npm run check)
    ;;
  models)
    (cd backend && POCKET_RESEARCH_MODELS=1 "$PY" -m pytest -q tests/ranking/test_msclap_adapter.py)
    export POCKET_PART_MATCH_WEIGHTS="$PWD/.local-models/part-match-v1.json"
    export POCKET_SKETCH_WEIGHTS="$PWD/.local-models/sketch-25-intent.json"
    "$PY" e2e/model_first_flow.py
    "$PY" e2e/library_flow.py "$FSLD16" "$EXTRA17"
    ;;
  train)
    old="$PWD/.local-models/sketch-24-phrase.json"
    "$PY" e2e/train_intent.py "$PARTS15" "$FSLD16" "$old" "$OUT/trial.json"
    "$PY" e2e/calibrate_intent.py "$PARTS15" "$FSLD16" "$OUT/trial.json" "$OUT/verify.json"
    cmp "$OUT/verify.json" .local-models/sketch-25-intent.json
    echo "PASS byte-identical R25 checkpoint"
    ;;
  browser) bash e2e/rc-browser.sh ;;
  *) echo "Usage: bash e2e/rc-verify.sh core|models|train|browser" >&2; exit 2 ;;
esac
