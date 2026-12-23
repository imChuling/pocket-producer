# Reproducing the ISMIR 2026 LBD Results

This directory holds the offline evaluation behind the Pocket Producer
late-breaking demo, plus a separate set of label-free behavioral tests. Each
section names the script that produces a committed result and how to run it
again.

The versioned JSON files in `artifacts/` are the evidence for every reported
number. They can be read offline, with no credentials or audio. Section
references (§2 to §4, Table 1) are to the paper.

## Terms used below

- **Corpus.** Loops from the Freesound Loop Dataset (FSL10K, called FSLD in
  file names), restricted to loops that belong to a Freesound pack: 1,797
  loops in 605 packs. Each pack is one "source".
- **Frozen split.** 484 train packs and 121 held-out packs, drawn once with
  seed 20260810 and committed before any evaluation used it.
- **Weak labels.** Two loops from the same pack count as a fitting pair. This
  is a proxy for "made for the same session"; no musician labeled anything.
- **Negative types.** Each context is tested against loops from other packs:
  `easy` (tempo or key incompatible), `hard_tempo_key` (tempo and key both
  compatible) and `hard_similar` (the loop whose embedding is closest to the
  true one). Accuracy is the share of tests where the true loop scores higher.
- **fusion-5sig.** A linear score over five signals (mean and max audio
  cosine, tempo match, key match, tag overlap), one weight per signal,
  trained with BPR (a pairwise ranking loss). The MS-CLAP recipe,
  "source-weighted BPR", gives every pack the same total weight and doubles
  the weight of `hard_similar` negatives.
- **pp.** Percentage points. Intervals are 95% source-level bootstrap
  intervals.

## Prerequisites

Python 3.11 or newer on macOS, Linux or Windows.

```bash
git clone https://github.com/imChuling/pocket-producer && cd pocket-producer
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
python -m pip install -r backend/requirements.txt
```

That is enough for every result script (numpy and the `ranking` package; no
GPU, no torch). Run all commands from the repository root with the virtual
environment active.

The scripts start from embedding files in `research/data/fsld/`, which are
not in this repository because they are derived from other people's audio
([DATA_CREDITS.md](../DATA_CREDITS.md)). Build them once as described in the next section, then run:

```bash
python research/reproduce.py
```

This re-runs every paper-facing script into a scratch directory and prints
the largest numeric difference against the committed artifact for each one.
From the original embedding files every artifact matches to 1e-6. Expected
wall-clock on a laptop CPU, once the embedding files exist (about 20 minutes
in total):

| Step | Script | Time |
|------|--------|------|
| split | `make_heldout_split.py` | 10 s |
| fusion | `run_fusion.py` | about 10 min |
| ablation | `run_ablation.py` | about 5 min |
| heldout-laion | `run_heldout_correction.py --mode laion` | about 1.5 min |
| heldout-msclap | `run_heldout_correction.py --mode msclap` | about 1.5 min |
| weights | `export_fusion_weights.py` | about 1.5 min |

`python research/reproduce.py --only fusion` runs one step, and
`--out my-run` keeps the outputs.

## Regenerating the embeddings from FSL10K

FSL10K is Zenodo record [3967852](https://zenodo.org/records/3967852),
CC BY 4.0 as a collection with a per-loop license inside. Download
`FSL10K.zip` (8.8 GB) and `annotations.zip` from that record into
`research/data/fsld/`. Then install the two audio models and run the chain:

```bash
python -m pip install -e "backend[research]"   # torch, msclap, laion-clap
# Linux without a GPU: install torch from https://download.pytorch.org/whl/cpu first

# 1. Per-loop license manifest (reads metadata.json out of the zip; needs
#    network only if the zip is not local)
python research/build_fsld_manifest.py

# 2. Embed the annotated, well-cut, research-licensed subset (2,558 loops)
#    with both models
python research/embed_fsld_subset.py --zip research/data/fsld/FSL10K.zip \
  --adapter msclap-2023 --out research/data/fsld/items.jsonl
python research/embed_fsld_subset.py --zip research/data/fsld/FSL10K.zip \
  --adapter laion-clap-music --out research/data/fsld/items_laion-clap-music.jsonl

# 3. Chroma for the harmonic signal (role_prompts.json is already tracked)
python research/extract_fsld_features.py --items research/data/fsld/items_laion-clap-music.jsonl

# 4. Pack-only corpus (drops loops grouped only by uploader), then its train
#    side under the committed split, for both models
python research/filter_pack_only.py --items research/data/fsld/items_laion-clap-music.jsonl \
  --output research/data/fsld/items_laion-clap-music_packonly.jsonl
python research/filter_pack_only.py --items research/data/fsld/items_laion-clap-music_packonly.jsonl \
  --train-only artifacts/heldout-split-packonly/split.json \
  --output research/data/fsld/items_laion-clap-music_packonly_train.jsonl
python research/filter_pack_only.py --items research/data/fsld/items.jsonl \
  --output research/data/fsld/items_msclap_packonly.jsonl
python research/filter_pack_only.py --items research/data/fsld/items_msclap_packonly.jsonl \
  --train-only artifacts/heldout-split-packonly/split.json \
  --output research/data/fsld/items_msclap_packonly_train.jsonl
```

Step 2 is the slow one. On a laptop CPU the model alone costs about 0.14 s
per loop for MS-CLAP and 0.68 s for LAION-CLAP, so with audio decoding expect
roughly 20 minutes for the MS-CLAP pass and 45 minutes for the LAION-CLAP
pass, after the model weights download on first use. `embed_fsld_subset.py`
is resumable, so an interrupted run continues where it stopped.

The MERT file (`items_mert_packonly.jsonl`) is built from Freesound preview
MP3s with `research/download_all_previews.py` and then
`research/embed_mert_from_previews.py`.

### Regenerated embeddings will differ slightly

Everything from the `items_*.jsonl` files onward is deterministic. The
embedding step was not when the paper's files were made. MS-CLAP embeds a
7 s window and picked it at random inside longer clips (`random.randrange`
in the msclap package's `CLAPWrapper.py`), and `embed_fsld_subset.py` set no
seed. 51% of the pack-only loops exceed 7 s (27% exceed 14 s). LAION-CLAP
without its fusion mode truncates to 10 s in the same random way.

The MS-CLAP adapter (`backend/ranking/adapters/msclap.py`) now crops to the
first 7 s before calling the model, so a regenerated MS-CLAP file and the
online session embeddings are stable from run to run. Neither regenerated
file is identical to the ones behind the paper, so `reproduce.py` will
report small differences in the third decimal, with the same conclusions.

The exact files the paper used have the sha256 hashes listed in
[`data/fsld/README.md`](data/fsld/README.md). I will share them with anyone
who asks, for non-commercial research use only, because some pack-only loops
are CC BY-NC or Sampling+ licensed
([DATA_CREDITS.md](../DATA_CREDITS.md#freesound-loop-dataset-fsld)).

## Corpus and split (§3)

Step 4 above builds the pack-only corpus. The split is committed; this
command regenerates it:

```bash
python research/make_heldout_split.py \
  --items research/data/fsld/items_laion-clap-music_packonly.jsonl \
  --seed 20260810 --fraction 0.2 \
  --output artifacts/heldout-split-packonly/split.json
```

## Dev-set results (§3: cosine 0.929 / 0.8136, fusion 0.925 / 0.8133)

Five-signal fusion against plain cosine, on 5 source-grouped splits of the
train side only. The two numbers are overall and `hard_similar` accuracy.

Correction (2026-11-30): the splits keep queries apart by source, not
candidates. Pairs are mined from the whole train side before the split, so
training queries meet negatives from validation sources. This is the defect
recorded as erratum 3 of [`protocol-factorial-v1.md`](protocol-factorial-v1.md),
which used the same inputs, pair seed and split seeds. The numbers do not
change on a rerun, but neither they nor the leave-one-signal-out deltas below
measure generalisation to unseen candidate sources; the held-out evaluation
does. `protocol-heldout-v2.md` is not edited, because its freeze terms forbid
later changes.

```bash
python research/run_fusion.py \
  --items research/data/fsld/items_laion-clap-music_packonly_train.jsonl \
  --output artifacts/fusion-packonly
```

## Observations (§4)

### Label sensitivity (+4.0 pp under mixed labels)

An earlier corpus also grouped loops by uploader (949 sources). Its result
is kept as `artifacts/fusion-7sig/fusion.json`, produced by the same
`run_fusion.py` on `items_laion-clap-music.jsonl`. The paper cites its
`hard_similar` gain to show that the gain disappears under pack-only labels.

### Regime dependence (leave-one-signal-out: tempo −0.96 pp / +0.68 pp)

Leave-one-signal-out (LOSO) retrains fusion without each signal in turn.
Removing tempo costs 0.96 pp on `hard_similar` and gains 0.68 pp on
`hard_tempo_key`. In the output, `delta_overall` is full minus ablated, so a
positive value means the signal helps.

```bash
python research/run_ablation.py \
  --items research/data/fsld/items_laion-clap-music_packonly_train.jsonl \
  --output artifacts/ablation-packonly
```

### Held-out uncertainty (Table 1)

The corrective protocol ([`protocol-heldout-correction-v1.md`](protocol-heldout-correction-v1.md))
retrains on all 484 train packs and evaluates once on the held-out split.
The paper labels these results exploratory because they come after an
earlier run that used the wrong training protocol.

```bash
# LAION-CLAP column
python research/run_heldout_correction.py \
  --items research/data/fsld/items_laion-clap-music_packonly.jsonl \
  --split artifacts/heldout-split-packonly/split.json \
  --output artifacts/heldout-eval-correction \
  --mode laion

# MS-CLAP + source-weighted BPR column
python research/run_heldout_correction.py \
  --items research/data/fsld/items_msclap_packonly.jsonl \
  --split artifacts/heldout-split-packonly/split.json \
  --output artifacts/msclap-sensitivity-correction \
  --mode msclap
```

The split reserves 121 packs. [Query construction](../backend/ranking/weak_pairs.py)
requires at least two context loops and one positive from the same pack.
Only 54 packs supplied queries, giving 323 queries and one `hard_similar`
comparison per query. Smaller packs can still supply negatives. The 95%
intervals use 10,000 pack-level bootstrap draws, shared across the five seeds.

A post hoc check kept the trained weights and candidate pairs fixed and
filtered by the query pack's uploader. Removing queries whose uploader also
had a training pack left 25 packs and 135 queries for both
[MS-CLAP](../artifacts/uploader-overlap-check/msclap.json) and
[LAION-CLAP](../artifacts/uploader-overlap-check/laion.json). These counts
apply to this retrieval comparison. The grouping-threshold experiment has
its own evaluation protocol.

The held-out differences between fusion and cosine change with the
configuration (embedding model, training weights, which uploaders are
included; see the uploader-overlap row below). They show how sensitive the
comparison is; they do not show that any one signal causes a gain.

## Deployed weights (§2.4)

Trains fusion-5sig on the full pack-only train side in MS-CLAP space with
source-weighted BPR and exports the weights the product ships:

```bash
python research/export_fusion_weights.py \
  --items research/data/fsld/items_msclap_packonly_train.jsonl \
  --output artifacts/fusion-deploy/weights.json
```

## Supporting artifacts (not cited in the paper body)

| Artifact | Script | What it shows |
|----------|--------|---------------|
| `artifacts/factorial/factorial.json` | `run_factorial.py` | 2×2 comparison of representation and training recipe (dev side only). Changing the representation also changes the mined test negatives, and dev negatives cross the split (protocol errata, 2026-11-16) |
| `artifacts/heldout-eval-packonly/` | `run_heldout_eval.py` | the superseded first held-out run, kept so the correction can be audited |
| `artifacts/heldout-eval/` | `run_heldout_eval.py`, `bootstrap_heldout.py`, `loso_heldout.py` | the same run on the mixed-label corpus, superseded by `heldout-eval-packonly/` |
| `artifacts/msclap-sensitivity/` | `run_msclap_sensitivity.py` | the first MS-CLAP held-out run, superseded by `msclap-sensitivity-correction/` |
| `artifacts/ablation-7sig-packonly/ablation.json` | `run_ablation_7sig.py` | 7-signal LOSO on the pack-only train side; the two session-structure signals (`role_gap`, `harmonic`) add nothing over fusion-5sig. Here `delta_overall` is ablated minus full, the opposite sign to `ablation-packonly` |
| `artifacts/standardize-check/` | `run_standardize_check.py` | standardizing each signal before BPR; worse on both the LAION-CLAP and MS-CLAP dev splits, so not adopted |
| `artifacts/keymask-check/keymask_msclap.json` | `run_keymask_check.py` | train/serve key mismatch. Serving the shipped weights with key = 0 costs nothing on dev (+0.5 pp overall); retraining with key masked recovers +0.02 pp, so the shipped weights stay. Dev negatives cross the split, as in the factorial errata |
| `artifacts/heldout-eval-mert/sensitivity.json` | `download_all_previews.py`, `embed_mert_from_previews.py`, then `run_heldout_correction.py --mode mert` | a third representation (MERT-v1-95M on Freesound preview MP3s). Fusion minus cosine on `hard_similar` is +11.1 pp [+6.2, +16.3], against a weaker MERT cosine baseline (0.848 overall) |
| `artifacts/heldout-eval-decoupled/sensitivity.json` | `run_heldout_correction.py --mode decoupled --items-mining research/data/fsld/items_mert_packonly.jsonl` | Post hoc, not defined in the MERT protocol: `hard_similar` negatives mined in MERT space, signals scored in LAION-CLAP space, with a different training recipe (source-weighted BPR, `hard_similar` weighted 2x). CLAP cosine on `hard_similar` rises from 0.879 to 0.957 and the fusion advantage moves from +2.1 pp to +1.4 pp; both intervals cross zero, so this does not show where the gain comes from |
| `artifacts/heldout-eval-mert/sensitivity-comparison.png` | `render_three_rep_figure.py` | LAION-CLAP, MS-CLAP, MERT and decoupled side by side, per negative regime |
| `artifacts/uploader-overlap-check/{msclap,laion}.json` | `run_uploader_overlap_check.py` | the pack-level split leaves 39 uploaders on both sides (58 of 121 held-out packs). Re-scoring the frozen pairs with the committed weights, on queries without a shared uploader, gives `hard_similar` +3.9 pp [−1.9, +10.3] (MS-CLAP) and +0.3 pp [−4.4, +4.6] (LAION-CLAP), against +9.9 pp [+4.4, +15.4] and +2.1 pp on all queries |
| `artifacts/grouping-threshold/grouping_threshold.json` | `run_grouping_threshold.py` | the score threshold the product uses to group fragments, chosen on train packs and checked once on held-out packs ([protocol](protocol-grouping-threshold-v1.md), [results](results-grouping-threshold-v1.md)) |

## Behavioral tests, retrieval and assignment

This is a separate study from the paper above. It asks whether a
compatibility scorer reacts to the changes a musician would hear: a wrong
key, a wrong tempo, a part one bar late. It needs no labels, because each
test compares a real stem with an altered copy of itself. Code is in
`research/compat_tests/`.

| Study | Protocol | Results |
|-------|----------|---------|
| Behavioral tests | [`protocol-behavioral-v1.md`](protocol-behavioral-v1.md) | [`results-behavioral-v1.md`](results-behavioral-v1.md) |
| Retrieval | [`protocol-retrieval-v1.md`](protocol-retrieval-v1.md) | [`results-retrieval-v1.md`](results-retrieval-v1.md) |
| Assignment | [`protocol-assignment-v1.md`](protocol-assignment-v1.md) | [`results-assignment-v1.md`](results-assignment-v1.md) |

Each protocol was frozen before its study was scored on MUSDB18-HQ.

**Assignment** is retrieval turned around: given one stem, rank the context
it came from among 50 contexts that are missing the same stem type. It
measures whether a part fits a musical context, which is the question the
session rankers answer (`beat-fit-v1`). Grouping in the product is a
different question (emotional and thematic kinship). In the
[assignment results](results-assignment-v1.md), the post hoc combination
of Fusion, beat-aligned chroma and onset pattern reached a same-role
Recall@1 of 0.604 [0.559, 0.649]. Six of seven predictions held. Prediction
A1 (similarity at most 0.10) was not supported. The study reuses the
recordings from the other two studies.

### Data

MUSDB18-HQ, Zenodo record [3338373](https://zenodo.org/records/3338373),
`musdb18hq.zip` (md5 `12d4f2ecd55245a4688754dd76363103`), for research use
under its own terms. It is not redistributed here. Keep the zip as it is;
the reader streams tracks out of the archive.

### Models

The feature step scores every pair with three models: MS-CLAP, LAION-CLAP
(the research extras) and COCOLA, an external stem-coherence model that
needs its own source checkout and checkpoint:

```bash
python -m pip install -e "backend[research]" lightning efficientnet_pytorch
git clone https://github.com/gladia-research-group/cocola ../../cocola
# Download COCOLA_HP_v1.ckpt (link in the COCOLA README) into ../../cocola/
```

`compat_tests/cocola_scorer.py` looks for the `cocola` checkout two
directory levels above the repository root. The commit and checkpoint
sha256 used for the committed results are recorded in
`research/manifests/musdb18-behavioral-v1-cache.json`. The assignment
report loads COCOLA too.

### Commands

```bash
# 1. Features: every scorer on every pair and its altered copies (594 pairs)
python -m research.compat_tests.run_behavioral features \
  --dataset musdb18hq --root /path/to/musdb18hq.zip \
  --store research/data/compat/musdb18_v1

# 2. Reports: behavioral tests, retrieval and assignment on the same store
python -m research.compat_tests.run_behavioral report --dataset musdb18hq \
  --store research/data/compat/musdb18_v1 --output research/data/compat/behavioral-report
python -m research.compat_tests.run_retrieval --dataset musdb18hq \
  --store research/data/compat/musdb18_v1 --output research/data/compat/retrieval-report
python -m research.compat_tests.run_assignment \
  --store research/data/compat/musdb18_v1 --output research/data/compat/assignment-report

# 3. Guardrail: compare a weights file with the deployed fusion on P1 to P5
python -m research.compat_tests.guardrail \
  --weights artifacts/fusion-deploy/weights.json \
  --output research/data/compat/verdict.json

# Optional: redraw the behavioral figures
python -m research.compat_tests.render_report \
  --report research/data/compat/behavioral-report/report.json \
  --output research/data/compat/behavioral-report/figures
```

Step 1 writes one file per pair and skips pairs already done, so it can be
stopped and resumed. `--shard i/n` splits it across processes; each process
loads all three models, so watch memory.

Expected wall-clock on a laptop CPU:

| Step | Time |
|------|------|
| 1. features | 35 to 40 s per pair: about 6 h in one process, about 4 h in two shards |
| 2. reports | about 10 min together, mostly bootstrap |
| 3. guardrail | under a minute |

Everything is written under `research/data/compat/`, which git ignores. The
committed reports in `artifacts/compat-behavioral-musdb18/`,
`artifacts/compat-retrieval-musdb18/` and
`artifacts/compat-assignment-musdb18/` are what steps 1 and 2 produced once,
with the code as frozen. Compare the SHA-256 of each rerun `report.json` with
the committed one, and keep the rerun in its own directory.

A match from the same feature store confirms the step from features to
report. It does not confirm feature extraction from the original audio: the
full extraction environment and a per-window manifest of the raw audio were
not rebuilt.

### The guardrail

The guardrail compares a new set of fusion weights with the deployed ones
on the behavioral endpoints P1 to P5 (defined in the behavioral
protocol). Every endpoint the deployed weights pass must still pass, and
the win rate under a 6 dB gain change may not sit further from 0.5 than the
deployed weights' rate. It reads the store at
`research/data/compat/musdb18_v1` by default (`--store` changes it) and
exits with code 1 when it rejects the weights or cannot verify the data.

- It refuses an empty or partial store before any comparison. It needs
  applicable perturbations, finite scores, unique pairs, more than one song,
  and summaries for every endpoint and for the gain criterion.
- By default it requires the exact 594 pairs from 149 songs listed in
  `research/manifests/musdb18-behavioral-v1-cache.json`. That manifest was
  written on 2026-11-16, after the results, so it documents the cache; it
  was not frozen before evaluation. For another dataset, pass
  `--manifest manifest.json` with non-empty, unique `pair_ids` and
  `track_ids`.
- The gate checks pair and song identities only. The cache file hashes in
  the manifest are provenance records, and the gate does not check where
  training data came from.
- A complete evaluation protects only the endpoints the deployed weights
  already pass, plus the gain criterion. The deployed weights pass P3 only,
  so P3 and the gain criterion are what bind. It is neither an equivalence
  test nor a fresh held-out confirmation after repeated model selection.
- The key and tag weights are not tested: stems carry no key or tags, so
  those two terms score zero and any value of their weights passes.
- The deployed weights accepting themselves on a complete store is a sanity
  check, not evidence of P1 to P5 quality.
- `research/finetune_from_feedback.py --guardrail-store` runs the same check
  on newly fitted weights, always against the deployed weights (not the
  `--weights` it starts from), and exits with code 2 on a rejection;
  `--guardrail-manifest` overrides its manifest.
- Calling `check(..., manifest=None)` directly from Python is a development
  shortcut and does not tie the result to the 594-pair set.

## Feedback training

`research/finetune_from_feedback.py` fine-tunes the fusion weights offline
on logged decisions (`ranking_requests.candidate_signals` and
`ranking_feedback`), starting from the deployed weights. It writes to its
`--output` path (for example `artifacts/fusion-feedback/weights.json`) only
after the weights pass the guardrail. No feedback-trained weights are
committed.

Training pairs:

- Each pair compares a proposal that was inserted and kept in the session
  with an explicitly rejected proposal from the same served list.
- Feedback marked unverified and rows with conflicting participant hashes
  are dropped.
- An accept without a logged insert counts only as an attempt.
- Retries for the same region ID count once, and undo cancels that region.
- Older exports lack region IDs, so the trainer counts unmatched insertions
  in server timestamp order, using file order for ties or undated histories.
  Duplicate events and incorrect attribution in those older logs cannot be
  resolved.

Signal vectors:

- Vectors are matched by `candidate_signal_names`, and optional beat
  measurements need an availability mask.
- Older unnamed five-signal rows are read in their known order; ambiguous
  extended rows are refused. A historical extended log without masks cannot
  be repaired by reading a zero as a real measurement.
- Seven-signal weights, which add the two beat signals, are for research
  only: the online fusion loader accepts exactly its five signals.

Before each training attempt, earlier output and verdict files are renamed
with a run ID, so an old accepted file cannot be mistaken for a new one.

Manual edits in the DAW and missing telemetry limit what the recorded
outcomes establish. Accuracy on the training pairs and the logged display
positions do not show that the weights generalize or that position bias is
gone.

The feedback report (`research/analyze_feedback.py`) groups Beat Fit lists
by the code revision that served them. For older lists it uses the logged
signal names to tell full-window from shared-beat measurements. Lists with
neither field go into their own unknown-revision group.

The [online design notes](design-online-signals.md) describe how the beat
signals are computed and logged in the app, and what is not yet rolled out,
such as the beat-frame backfill of older fragments.

## Corrections

The behavioral and retrieval v1 protocols carry dated errata (2026-11-16)
at the end (the factorial and MS-CLAP sensitivity protocols have their own);
read them with the results files, which were updated to match. The errata
explain the limits of the results without changing any number: the raw
result JSON and the frozen scorer definitions did not change. Three
corrections matter most:

- `COCOLA_HP_v1` was trained on MoisesDB, Slakh2100 and CocoChorales, not
  MUSDB18-HQ, and nobody has checked its training files for overlap with
  MUSDB18-HQ.
- The tempo-matched pool in retrieval v1 counts stems, not nine different
  songs.
- Retrieval v1 places each candidate as it is, without stretching or
  aligning it, so it is neither a preference test nor a test of adapted
  loops.

## Checking the paper numbers

`check_paper_numbers.py` compares the numbers quoted in the paper with the
artifact JSONs. It covers the paper only, not every behavioral or
retrieval claim in these documents. Its second layer checks that each number
appears in the paper's LaTeX source (`docs/ismir2026/lbd.tex`), which is not
distributed here, so those checks are skipped. In this repository it runs
47 artifact checks (all should pass) and skips 95; report both counts when
quoting it.

```bash
python research/check_paper_numbers.py
```

The unit tests, including those for the signal functions, are run as
described in [VERIFICATION.md](../VERIFICATION.md#how-to-run-the-tests).
