# Reproducing the ISMIR 2026 LBD Results

Versioned artifacts in `artifacts/` are the evidence for the reported
numbers. This document maps result families to scripts and rerun commands.
`research/check_paper_numbers.py` is a **partial legacy cross-check**, not
coverage of every behavioural/retrieval claim. Its LaTeX checks expect
`docs/ismir2026/lbd.tex`, which is not distributed here, and therefore skip
those assertions. Report passes **and** skips when quoting its result.
The dated v1 protocol errata supersede unsupported background statements
without replacing the frozen text or raw reports.

## Prerequisites

Python 3.11 or newer on macOS, Linux or Windows.

```bash
git clone https://github.com/imChuling/pocket-producer && cd pocket-producer
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
python -m pip install -r backend/requirements.txt
```

That is enough for every result script (numpy and the `ranking` package; no
GPU, no torch). The scripts start from embedding files in
`research/data/fsld/`, which are **not in this repository**: they are derived
from other people's audio (the Freesound Loop Dataset) and nothing derived
from it is redistributed here. Build them once as described in the next
section, then:

```bash
python research/reproduce.py
```

re-runs every paper-facing script below into a scratch directory and prints
the largest numeric difference against the committed artifact for each one.
Expected wall-clock on a laptop CPU, once the embedding files exist:

| Step | Script | Time |
|------|--------|------|
| split | `make_heldout_split.py` | 10 s |
| fusion | `run_fusion.py` | about 10 min |
| ablation | `run_ablation.py` | about 5 min |
| heldout-laion | `run_heldout_correction.py --mode laion` | about 1.5 min |
| heldout-msclap | `run_heldout_correction.py --mode msclap` | about 1.5 min |
| weights | `export_fusion_weights.py` | about 1.5 min |

## Regenerating the embeddings from FSL10K

The paper's corpus is the Freesound Loop Dataset (FSL10K), Zenodo record
[3967852](https://zenodo.org/records/3967852), CC BY 4.0 as a collection
with a per-loop license inside. Download `FSL10K.zip` (8.8 GB) and
`annotations.zip` from that record into `research/data/fsld/`. Then install
the two audio models and run the chain:

```bash
python -m pip install -e "backend[research]"   # torch, msclap, laion-clap
# Linux without a GPU: install torch from https://download.pytorch.org/whl/cpu first

# 1. Per-loop license manifest (reads metadata.json out of the zip, needs network
#    only if the zip is not local)
python research/build_fsld_manifest.py

# 2. Embed the annotated, well-cut, research_ok subset (2,558 loops) in both spaces
python research/embed_fsld_subset.py --zip research/data/fsld/FSL10K.zip \
  --adapter msclap-2023 --out research/data/fsld/items.jsonl
python research/embed_fsld_subset.py --zip research/data/fsld/FSL10K.zip \
  --adapter laion-clap-music --out research/data/fsld/items_laion-clap-music.jsonl

# 3. Chroma for the harmonic signal (role_prompts.json is already tracked)
python research/extract_fsld_features.py --items research/data/fsld/items_laion-clap-music.jsonl

# 4. Pack-only corpus and the train side of the frozen split, in both spaces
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

Step 2 is the slow one: on a laptop CPU the model alone costs about 0.14 s per loop for
MS-CLAP and 0.68 s for LAION-CLAP, so with audio decoding expect roughly 20
minutes for the MS-CLAP pass and 45 minutes for the LAION-CLAP pass, after the
model weights download on first use. `embed_fsld_subset.py` is resumable, so
an interrupted run continues where it stopped.

**What to expect.** The corpus, split and every downstream computation are
deterministic, but the embedding step was not when the paper's files were
made: MS-CLAP picked its 7 s analysis window at random inside longer loops
(51% of the pack-only loops exceed 7 s), and LAION-CLAP truncates to 10 s the
same way. The MS-CLAP adapter has since been changed to crop the first 7 s,
so a regenerated MS-CLAP file is stable run to run, but neither regenerated
file is identical to the ones behind the paper, and `reproduce.py` will
report small differences (the conclusions, not the third decimal). The exact
files the paper used have the sha256 hashes listed in
`research/data/fsld/README.md`; I will share them with anyone who asks, for
non-commercial research use, since 263 of the 1,797 pack-only loops are
CC BY-NC or Sampling+ licensed.

The commands below are what `reproduce.py` runs, one table at a time. Run
them from the repository root with the virtual environment activated.

## Corpus and split (§3)

Pack-only filtering (drops `user:`-grouped sources; keeps true Freesound
packs → 1,797 items, 605 packs):

```bash
python research/filter_pack_only.py \
  --items research/data/fsld/items_laion-clap-music.jsonl \
  --output research/data/fsld/items_laion-clap-music_packonly.jsonl
```

Frozen held-out split (seed 20260810, 121 held-out / 484 train sources;
committed before any evaluation touched it):

```bash
python research/make_heldout_split.py \
  --items research/data/fsld/items_laion-clap-music_packonly.jsonl \
  --seed 20260810 --fraction 0.2 \
  --output artifacts/heldout-split-packonly/split.json
```

## Dev-set results (§3: cosine 0.929 / 0.8136, fusion 0.925 / 0.8133)

Five-signal fusion vs frozen cosine, 5 source-grouped splits on the
train side only:

```bash
python research/run_fusion.py \
  --items research/data/fsld/items_laion-clap-music_packonly_train.jsonl \
  --output artifacts/fusion-packonly
```

## Observations (§4)

### Label sensitivity (+4.0 pp under mixed labels)

The earlier mixed-label corpus (same-uploader grouping, 949 sources) is
preserved as `artifacts/fusion-7sig/fusion.json`, produced by the same
`run_fusion.py` on `items_laion-clap-music.jsonl`. The paper cites its
hard_similar delta to show the gain vanishes under pack-only labels.

### Regime dependence (LOSO: tempo −0.96 pp / +0.68 pp)

```bash
python research/run_ablation.py \
  --items research/data/fsld/items_laion-clap-music_packonly_train.jsonl \
  --output artifacts/ablation-packonly
```

### Held-out uncertainty (Table 1)

Corrective protocol (`protocol-heldout-correction-v1.md`): retrain on all
484 train sources, evaluate once on the held-out split. The paper labels
these results exploratory because they postdate an initial
training-protocol mismatch.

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

Bootstrap CIs (10,000 source-level resamples, mean over 5 seeds) are
computed inside these scripts.

## Deployed weights (§2.4)

Trains fusion-5sig on the full pack-only train side in MS-CLAP space
with source-weighted BPR and exports the shipped weights:

```bash
python research/export_fusion_weights.py \
  --items research/data/fsld/items_msclap_packonly_train.jsonl \
  --output artifacts/fusion-deploy/weights.json
```

## Supporting artifacts (not cited in the paper body)

| Artifact | Script | Purpose |
|----------|--------|---------|
| `artifacts/factorial/factorial.json` | `run_factorial.py` | 2×2 representation × training comparison (dev side only); the representation factor also changes the mined test negatives, and dev negatives cross the split (protocol errata, 2026-11-16) |
| `artifacts/heldout-eval-packonly/` | `run_heldout_eval.py` | superseded first held-out run (kept for the corrective-disclosure audit trail) |
| `artifacts/ablation-7sig-packonly/ablation.json` | `run_ablation_7sig.py` | 7-signal LOSO on the pack-only train side; role_gap and harmonic add nothing over fusion-5sig. Here `delta_overall` is ablated minus full, the opposite sign |
| `artifacts/standardize-check/` | `run_standardize_check.py` | per-signal standardization before BPR; worse on both LAION and MS-CLAP dev splits, not adopted |
| `artifacts/keymask-check/keymask_msclap.json` | `run_keymask_check.py` | train/serve key mismatch: serving the shipped weights with key = 0 costs nothing on dev (+0.5 pp overall); retraining with key masked recovers +0.02 pp, so the shipped weights stay. Dev negatives cross the split, as in the factorial errata |
| `artifacts/heldout-eval-mert/sensitivity.json` | `embed_mert_from_previews.py` + `run_heldout_correction.py --mode mert` | third representation column (MERT-v1-95M from Freesound preview MP3s); fusion advantage persists but the MERT cosine baseline is weaker (0.848 overall) |
| `artifacts/heldout-eval-decoupled/sensitivity.json` | `run_heldout_correction.py --mode decoupled --items-mining items_mert_packonly.jsonl` | hard_similar mined in MERT space, signals scored in LAION-CLAP space: CLAP cosine on hard_similar rises to 0.957 and the fusion advantage shrinks to +1.4 pp, so most of the CLAP-mined hard_similar gain comes from mining negatives in the scored space |
| `artifacts/uploader-overlap-check/{msclap,laion}.json` | `run_uploader_overlap_check.py` | the pack-level split leaves 39 uploaders on both sides (58 of 121 held-out packs); re-scoring the frozen pairs with the committed weights on queries without a shared uploader gives hard_similar +3.9 pp [−1.9, +10.3] (MS-CLAP) and +0.3 pp [−4.4, +4.6] (LAION), against +9.9 and +2.1 on all queries |
| `artifacts/fusion-feedback/weights.json` (once data exists) | `finetune_from_feedback.py` | fusion weights fine-tuned on logged musician decisions (`ranking_requests.candidate_signals` + `ranking_feedback`), warm-started from the deployed weights |

## Behavioural tests, retrieval and the guardrail

A separate study from the paper above: does a compatibility scorer react to
the changes a musician would hear (wrong key, wrong tempo, a bar late)?
Protocols are frozen in `protocol-behavioral-v1.md`,
`protocol-retrieval-v1.md` and `protocol-assignment-v1.md`; results are in
`results-behavioral-v1.md`, `results-retrieval-v1.md` and
`results-assignment-v1.md`. Code: `research/compat_tests/`.

The assignment study is retrieval turned around: given one stem, rank the
context it came from among 50 contexts missing the same stem type. It
measures whether a part fits a musical context, the question the session
rankers answer (`beat-fit-v1`), and is filed with that evidence, not with
grouping, which the product does on emotional and thematic kinship. Same-role
Recall@1: `classic_onset` 0.540 [0.496, 0.584] and fusion plus onset 0.604
[0.559, 0.649], against MS-CLAP cosine 0.141 and the deployed fusion 0.207;
six of seven predictions held. It reuses the recordings of the behavioural and retrieval studies, so it is not independent; the onset combination was chosen post hoc on them; the stems are studio multitrack with a steady beat; and prediction A1 (similarity at most 0.10) was not supported. Run it with
`python -m research.compat_tests.run_assignment --store <store> --output
artifacts/compat-assignment-musdb18`.

**Data.** MUSDB18-HQ, Zenodo record
[3338373](https://zenodo.org/records/3338373), `musdb18hq.zip` (md5
`12d4f2ecd55245a4688754dd76363103`), for research use under its own terms.
It is not redistributed here. Keep the zip as it is; the reader streams
tracks out of the archive.

**Models.** The research extras (MS-CLAP, LAION-CLAP) plus COCOLA:

```bash
python -m pip install -e "backend[research]" lightning efficientnet_pytorch
git clone https://github.com/gladia-research-group/cocola ../../cocola
# Download COCOLA_HP_v1.ckpt (link in the COCOLA README) into ../../cocola/
```

`compat_tests/cocola_scorer.py` looks for the checkout two levels above
this repository.

**Commands**, from the repository root:

```bash
# 1. Features: every scorer on every pair and its altered copies (594 pairs)
python -m research.compat_tests.run_behavioral features \
  --dataset musdb18hq --root /path/to/musdb18hq.zip \
  --store research/data/compat/musdb18_v1

# 2. Reports: behavioural endpoints, then retrieval on the same store
python -m research.compat_tests.run_behavioral report \
  --store research/data/compat/musdb18_v1 --output research/data/compat/behavioral-report
python -m research.compat_tests.run_retrieval \
  --store research/data/compat/musdb18_v1 --output research/data/compat/retrieval-report

# 3. Guardrail: compare a weights file with the deployed fusion on P1 to P5
python -m research.compat_tests.guardrail \
  --weights artifacts/fusion-deploy/weights.json \
  --output research/data/compat/verdict.json
```

Step 1 writes one file per pair and skips pairs already done, so it can be
stopped and resumed; `--shard i/n` splits it across processes (each loads
all three models, so watch memory). Step 3 reads the store at
`research/data/compat/musdb18_v1` by default (`--store` to change it) and
exits with code 1 when it rejects the weights or cannot verify the data.
Empty/partial stores cannot accept: applicable perturbations, finite scores,
unique pairs, multiple songs and all P1–P5/gain summaries are required.
The default manifest binds the inspected 594-pair / 149-song MUSDB cache.
It was captured after results on 2026-11-16, not frozen before evaluation. Use
`--manifest manifest.json` with explicit `pair_ids` and `track_ids` to enforce
an expected inventory. Baseline self-acceptance is only a sanity check on a
complete store, not proof of P1–P5 quality. `research/finetune_from_feedback.py
--guardrail-store` runs the same check on newly fitted weights and exits
with code 2 on a rejection. Its matching override is
`--guardrail-manifest`. Direct unbound Python checks are development-only;
manifest cache-file hashes are provenance records, while the gate checks
exact pair/song identities.
`python -m research.compat_tests.render_report --report
research/data/compat/behavioral-report/report.json --output
research/data/compat/behavioral-report/figures` redraws the figures.

Expected wall-clock on a laptop CPU:

| Step | Time |
|------|------|
| 1. features | 35 to 40 s per pair: about 6 h in one process, about 4 h in two shards |
| 2. reports | about 10 min together, mostly bootstrap |
| 3. guardrail | under a minute |

Everything is written under `research/data/compat/`, which git ignores.
The committed reports in `artifacts/compat-behavioral-musdb18/`,
`artifacts/compat-retrieval-musdb18/` and
`artifacts/compat-assignment-musdb18/` are what steps 1 and 2 produced once,
with the code as frozen; compare a rerun with them rather than copying it
over them.

## Embedding-stage determinism (caveat)

The numbers above are reproducible from the `items_*.jsonl` embedding
files onward. The embedding step itself is not: `msclap` embeds a
7 s window and picks it at random from longer clips (`CLAPWrapper.py`,
`random.randrange`), and `embed_fsld_subset.py` set no seed. 51% of the
pack-only loops exceed 7 s (27% exceed 14 s), so re-running
`embed_fsld_subset.py` yields different vectors for those items. LAION-CLAP
without fusion truncates to 10 s the same way. The deployed adapter now
crops to the first 7 s before calling the model (`ranking/adapters/msclap.py`),
so online session embeddings are deterministic; the research files were
produced before that change and are kept as-is.

## Verification

Number consistency check (paper ↔ artifacts). The paper source is not in
this repository, so here it runs the 47 artifact checks and skips the checks
against the paper's TeX:

```bash
python research/check_paper_numbers.py
```

Unit tests (signal functions):

```bash
python -m pytest backend/tests/ranking -q
```

## Artifact inventory (paper-facing)

| Artifact | Source script | Paper reference |
|----------|---------------|-----------------|
| `artifacts/heldout-split-packonly/split.json` | `make_heldout_split.py` | §3 (605/484/121, seed 20260810) |
| `artifacts/fusion-packonly/fusion.json` | `run_fusion.py` | §3 dev-set accuracies |
| `artifacts/fusion-7sig/fusion.json` | `run_fusion.py` (mixed labels) | §4 label sensitivity (+4.0 pp) |
| `artifacts/ablation-packonly/ablation.json` | `run_ablation.py` | §4 regime dependence (LOSO); `delta_overall` is full minus ablated, so positive means the signal helps |
| `artifacts/heldout-eval-correction/sensitivity.json` | `run_heldout_correction.py --mode laion` | Table 1, LAION column |
| `artifacts/msclap-sensitivity-correction/sensitivity.json` | `run_heldout_correction.py --mode msclap` | Table 1, MS-CLAP sw-BPR column |
| `artifacts/fusion-deploy/weights.json` | `export_fusion_weights.py` | §2.4 deployment configuration |
| `artifacts/heldout-eval/` | `run_heldout_eval.py`, `bootstrap_heldout.py`, `loso_heldout.py` (mixed labels) | Superseded by `artifacts/heldout-eval-packonly/`; kept for the audit trail |
| `artifacts/msclap-sensitivity/` | `run_msclap_sensitivity.py` | Superseded by `artifacts/msclap-sensitivity-correction/`; kept for the audit trail |


### Corrections and current status

The behavioural and retrieval v1 protocols carry dated errata at the end
(the factorial and MS-CLAP sensitivity protocols have their own); read them
with the results files, which were updated to match. The raw result JSON and the
frozen scorer definitions did not change. Three corrections matter most.
`COCOLA_HP_v1` was trained on MoisesDB, Slakh2100 and CocoChorales, not
MUSDB18-HQ, and nobody has checked its training files for overlap. The
tempo-matched pool in retrieval v1 counts stems, not nine different songs.
And retrieval v1 places each candidate as it is, without stretching or
aligning it, so it is neither a preference test nor a test of adapted loops.

Feedback training matches vectors by their recorded signal names and
availability masks. Extended weights are research-only and the online
five-signal ranker cannot load them. Beat Fit is deployed as a selectable
ranker, but older fragments have not been backfilled with beat frames, and
nothing learns online; see the [online design notes](design-online-signals.md).
Historical extended logs without masks cannot be repaired by reading a zero
as a real measurement.
