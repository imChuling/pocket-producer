# Evaluation Protocol v3: Frozen Held-Out Evaluation

Status: **FROZEN** upon commit `3726d0a9`. Any change after the freeze
commit requires a new version file (`protocol-heldout-v2.md`); results
obtained under a modified protocol must be labeled exploratory.

Frozen date: 2026-08-09

## Motivation

The 5-signal fusion and all baselines were trained and evaluated on the
full 949-source FSLD corpus, so there was no held-out data. The "294 unused
packs" are quality-rejected (annotated=False in the FSLD manifest), not a
random hold-out: they lack the BPM, key and tag annotations the signals
need.

This protocol adds a frozen held-out corpus: a 20% source-stratified
carve-out from the 949 usable FSLD sources.

## Design overview

```
949 usable FSLD sources
├── Train split (759 sources, ~2045 items)
│   └── Retrain 5-signal fusion (same hyperparams, same 5 seeds)
└── Held-out split (190 sources, ~513 items, 99 multi-item)
    └── Offline weak-label pairwise accuracy
        └── ~422 LOO examples, ~1266 pairs (3 negative types)
```

## Frozen artifacts

| Artifact | Value | Location |
|---|---|---|
| Base commit | `3726d0a95b70c8a1012fc6723a7311475ec15a86` | repo HEAD at freeze |
| Split seed | `20260809` | not committed; superseded by `protocol-heldout-v2.md` |
| Split fraction | 0.20 (190 of 949 sources) | same |
| Held-out ID SHA-256 | `82a6191c6e53b3c2...bb8beaed` | same |
| Embedding model | LAION-CLAP music, 512-dim | `items_laion-clap-music.jsonl` |
| Pair-construction seed | `20260725` (unchanged) | `run_fusion.py:PAIR_SEED` |
| Training seeds | `[20260725, 20260801, 20260802, 20260803, 20260804]` | `run_fusion.py:SEEDS` |
| BPR training | Adam, lr=0.05, 300 epochs, val_fraction=0.25 | `run_fusion.py:train_logistic` |
| Signals (5-signal fusion) | `audio_cos_mean, audio_cos_max, tempo, key, tag_jaccard` | `run_fusion.py:SIGNALS[:5]` |
| Cosine baseline | `cosine-mean-v1` (mean-pooled, no training) | `run_fusion.py` |

## Split construction

```python
import random
from collections import defaultdict

items_by_source = load_items_grouped_by_source("items_laion-clap-music.jsonl")
all_sources = sorted(items_by_source.keys())  # 949 sources
random.seed(20260809)
n_heldout = round(len(all_sources) * 0.20)    # 190
heldout = set(random.sample(all_sources, n_heldout))
train = set(all_sources) - heldout            # 759
```

The split is at the **source level** (pack or user), not the item level,
to prevent within-source leakage. Items from the same source never
appear in both train and held-out.

---

## Offline weak-label evaluation

### Procedure

1. **Retrain** 5-signal logistic fusion on train-split sources only
   (759 sources), using the same 5 seeds, same BPR loss, same
   hyperparameters, same source-grouped internal val splits
   (val_fraction=0.25, grouped within train sources only).

2. **Construct LOO pairs** from held-out multi-item sources (99 sources,
   ~422 LOO examples). Same pair-construction code (`build_weak_pairs`
   with `PAIR_SEED=20260725`), same 3 negative types (easy,
   hard_tempo_key, hard_similar). Candidate pool for hard_similar
   negatives: **held-out items only** (no train-set items as negatives).

3. **Evaluate** pairwise accuracy of:
   - Frozen cosine baseline (cosine-mean-v1, no training)
   - 5-signal fusion (retrained on train split)
   - Each individual signal in isolation

4. **Report** mean ± std over 5 seeds, per negative type.

### Primary endpoint

**hard_similar pairwise accuracy**: fusion vs cosine-mean, mean over 5
seeds. This is the hardest negative type and the one where fusion showed
+4.0 pp on the full dataset.

### Secondary endpoints

- Overall pairwise accuracy (all negative types pooled)
- Per-negative-type accuracy (easy, hard_tempo_key, hard_similar)
- Per-signal LOSO contribution (leave-one-signal-out delta on hard_similar)

### Success criterion

Fusion hard_similar accuracy exceeds cosine-mean hard_similar accuracy
in ≥4 of 5 seeds. This is a descriptive criterion, not an inferential
test: the 5 seeds share the same held-out data and are not independent.

---

## Reporting

All results are reported regardless of outcome: the held-out accuracy table
per seed and negative type, and the per-signal LOSO deltas.

## Timeline

| Day | Task |
|---|---|
| 0 (freeze) | Commit protocol and split |
| 1 | Embed held-out items, retrain fusion on the train split, run the evaluation |
