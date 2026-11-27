# Reproduce the results

This page explains how to run the test suites and regenerate the committed
behavioral, retrieval and assignment reports from the source tree. The
README describes what is deployed, and
[`research/README.md`](../../research/README.md) maps every paper number to
the script that produces it.

## Tests

You need Python 3.11 or newer with the backend and research dependencies
from `backend/pyproject.toml` (`pip install -e "backend[research]"`). Torch and
torchvision have to be a compatible pair, or the tests fail while pytest
collects them. On a machine with restricted file permissions, point Numba
at a writable cache:

```bash
NUMBA_CACHE_DIR=/tmp/pocket-numba-cache python -m pytest \
  research/tests backend/tests/ranking backend/tests/api -q
cd frontend
pnpm install
pnpm run check
```

COCOLA is an external stem-coherence model used as one of the frozen
scorers. Its tests skip when the separate COCOLA checkout, its checkpoint,
`lightning` or `efficientnet_pytorch` is missing (setup in
`research/README.md`, "Models"). In every other test, an import error from
a missing dependency is a failure. One API test uses a deliberately slow
ranker, which logs an exception after its timeout; judge the run by the
pytest exit code and counts.

## Committed results

The committed result JSONs in `artifacts/` can be read offline, with no
credentials or audio. The dated errata in the protocols (2026-11-16)
explain their limits without changing any number.
`research/check_paper_numbers.py` checks the numbers in the paper against
these files. It does not cover every statement in the documentation, and
its skips should be reported along with its passes.

With the MUSDB18-HQ feature cache available, regenerate each study into a
new output directory:

```bash
python -m research.compat_tests.run_behavioral report \
  --store /path/to/musdb18_v1 --output /tmp/behavioral-rerun --dataset musdb18hq
python -m research.compat_tests.run_retrieval \
  --store /path/to/musdb18_v1 --output /tmp/retrieval-rerun --dataset musdb18hq
python -m research.compat_tests.run_assignment \
  --store /path/to/musdb18_v1 --output /tmp/assignment-rerun
```

Then compare each new `report.json` with the committed one in
`artifacts/compat-behavioral-musdb18/`, `artifacts/compat-retrieval-musdb18/`
or `artifacts/compat-assignment-musdb18/` by SHA-256.

This reruns the step from cached features to report; it does not
re-extract features from the original audio. The COCOLA source commit
and checkpoint hash are recorded in
`research/manifests/musdb18-behavioral-v1-cache.json`, but the full
extraction environment and a per-window manifest of the raw audio were not
rebuilt. That manifest was written on 2026-11-16, after the results, so it
documents the cache; it was not part of the original freeze.

## The behavioral guardrail

The guardrail compares a candidate set of fusion weights with the deployed
weights on the behavioral endpoints P1 to P5. It and the feedback trainer
use `research/manifests/musdb18-behavioral-v1-cache.json` by default (594
pair IDs from 149 songs). For any other dataset, pass `--manifest` to the
guardrail or `--guardrail-manifest` to the trainer, listing non-empty,
unique `pair_ids` and `track_ids`. This checks which pairs and songs are
used, not file hashes or where the training data came from.

```bash
python -m research.compat_tests.guardrail \
  --weights artifacts/fusion-deploy/weights.json --store /path/to/musdb18_v1 \
  --output /tmp/guardrail-verdict.json
```

An evaluation with missing or unusable endpoints is rejected before any
comparison. A complete one protects only the endpoints the deployed weights
already pass, plus the gain win-rate criterion. It is not an equivalence
test or a fresh held-out confirmation after repeated model selection. Calling
`check(..., manifest=None)` directly from Python is a development shortcut
and does not tie the result to the 594-pair set.

## Feedback training

`research/finetune_from_feedback.py` fine-tunes the fusion weights offline
on logged decisions and must pass the guardrail before it writes any
weights. No feedback-trained weights are committed.

Each training pair compares a proposal that was inserted and kept in the
session with an explicitly rejected proposal from the same served list. The
join drops feedback marked unverified and rows with conflicting participant
hashes. An accept without a logged insert counts as an attempt, not as a
positive. Retries for the same region ID count once, and undo cancels that
region.

Older exports lack region IDs, so the trainer counts unmatched insertions
in server timestamp order, using file order for ties or undated histories.
Duplicate events and incorrect attribution in those older logs cannot be
resolved. Manual edits in the DAW and missing telemetry also limit what the
recorded outcomes establish.

The feedback report (`research/analyze_feedback.py`) groups Beat Fit lists
by the code revision that served them. For older lists it uses the logged
signal names to tell full-window from shared-beat measurements. Lists with
neither field go into their own unknown-revision group.

Feedback vectors are matched by `candidate_signal_names`, and optional beat
measurements need an availability mask. Older unnamed five-signal rows are
read in their known order; ambiguous extended rows are refused.
Seven-signal weights are for research only: the online fusion loader
accepts exactly its five signals. Before each training attempt, earlier
output and verdict files are renamed with a run ID, so an old accepted file
cannot be mistaken for a new one. Accuracy on the training pairs and the
logged display positions do not show that the weights generalise or that
position bias is gone.
