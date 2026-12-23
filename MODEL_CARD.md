# Model Card: Pocket Producer Ranking and Grouping

The models that propose library fragments in an open Audiotool session, and
the score that helps group captured fragments into projects: what each one
computes, what it was fitted on, and how it was evaluated beyond the
headline numbers in the [README](README.md#evaluation).

For the current [Library and Projects workflow](docs/library-first.md), Memory and Producer decide project membership. Hybrid mode adds Fusion evidence. The optional local Project Fit experiments are outside the evaluation reported here.

## Overview

The goal is to propose fragments that would help continue the piece in the
session. No model measures that directly. Every score is a proxy
(similarity, tempo and key agreement, beat-level fit), and the musician
makes every decision. Model weights do not change while the app runs.

## Rankers

Nine rankers are registered in the deployment. The default is `rules-v1`;
the others can be chosen in the panel. Registration, inputs and the
fallback to `rules-v1` are described in
[ARCHITECTURE.md](ARCHITECTURE.md#rankers).

| Ranker | Fitted weights | What it computes |
|---|---|---|
| `rules-v1` | No, 7 hand-set weights | Weighted sum of seven features in [0, 1]: tempo match 0.25, key match 0.20, intent match 0.20, role gap 0.15, tag overlap with fragments already inserted 0.10, tag novelty 0.05, recency 0.05. Roles in the session are inferred from the tags of inserted fragments, because the DAW reports only track kinds. When no role is known, role gap is not scored. |
| `fusion-5sig-v1` | Yes, 5 weights | Weighted sum of five signals: mean and maximum MS-CLAP cosine to the session's audio regions (`audio_cos_mean` 6.843134, `audio_cos_max` 8.332282), tempo (1.980148), key (0.367365) and tag Jaccard overlap (1.497088). Weights: [`artifacts/fusion-deploy/weights.json`](artifacts/fusion-deploy/weights.json). |
| `beat-fit-v1` | No | Beat-synchronous chroma agreement plus onset-pattern correlation on the project's beat grid, each standardized over the request's candidates. Rhythm is compared only on beats where both parts sound. Needs the project tempo, region positions and stored beat frames. |
| `harmonic-fit-v1` | No | Similarity of the session's mean chroma and the candidate's 12-bin chroma under the best of 12 transpositions. It measures fit after transposing, and the product never transposes, so it cannot tell a candidate from a transposed copy (behavioral test P2: 0.49). |
| `role-gap-v1` | No | Zero-shot CLAP probe of each candidate's instrument role (drums, bass, melody, and so on); favors roles the session regions lack. |
| `audio-cosine-v1` | No | The typed intent is encoded into MS-CLAP's audio space and compared with each candidate's audio embedding. |
| `text-only-v1` | No | Voyage `voyage-3` cosine between the typed intent and the candidate's text embedding. |
| `mean-session-v1` | No | Cosine to the mean MS-CLAP embedding of the session's audio regions. |
| `recency-v1` | No | Newest fragment first. |

Some details matter for reading the scores:

- **Typed intent.** `rules-v1` and the two cosine rankers read role words
  such as "add a synth hook". `fusion-5sig-v1` uses the intent only through
  a BPM or key parsed from it when the session has none. Audiotool sessions
  never report a key, so the fusion key term is zero unless the intent
  states one. `beat-fit-v1` does not read the intent.
- **Beat Fit coverage.** A rhythm value measured for just one candidate is
  shown on its card but does not change the order. Fragments without stored
  beat frames are left out; see the
  [design notes](research/design-online-signals.md).
- **Session audio.** The fusion and cosine rankers use pooled region audio
  and metadata. `beat-fit-v1` adds approximate timeline placement from the
  session's first 10 seconds. None of them reproduces offsets, loops, mixing
  or effects of real DAW playback.

### Audio representation

MS-CLAP 2023 (1024 dimensions) is the deployed audio embedding.
LAION-CLAP music and MERT-v1-95M were used in research only (licenses in
[DATA_CREDITS.md](DATA_CREDITS.md#pretrained-models-code-and-services)),
and the audit of LAION-CLAP's training data provenance is incomplete. How
each stored vector records its model and revision is in
[ARCHITECTURE.md](ARCHITECTURE.md#representation-contract-backendrankingrepresentationspy).

### Research models (not deployed)

A capacity ladder of three trained rankers was built to test whether more
capacity helps on weak labels. They are served only when
`POCKET_LADDER_DIR` points at their checkpoints, which the deployment does
not set. All stay under a 500,000-parameter budget and run on CPU.

| Model | Trainable parameters | Architecture |
|---|--:|---|
| `linear-v1` | 2 | Cosine similarity plus bias |
| `deepsets-v1` | 295,425 | Set of CLAP embeddings pooled by a DeepSets network |
| `pocketrank-context-v1` | 400,449 | Shared projection, 2-layer Transformer, attention pooling, low-rank interaction |

Counts are for the trained configuration
([`artifacts/pocketrank-context-fsld-v1/config.json`](artifacts/pocketrank-context-fsld-v1/config.json),
`structured_dim=0`). CPU latency is measured by
`backend/ranking/research/capacity.py` and depends on the machine, so no
figure is quoted here.

## Training data

**Fusion weights.** The five weights were trained on the 1,389 loops of the
484 training packs in the frozen Freesound Loop Dataset (FSLD) split
described in the [README](README.md#evaluation). The weak label is pack
co-membership: two loops from the same sample pack count as belonging
together, a proxy for "fits this session". The loss is BPR (Bayesian
Personalized Ranking, a pairwise loss that prefers the positive over each
negative). It is source-weighted, so each pack contributes equally, and
`hard_similar` negatives (the loop from another pack closest to the positive
in embedding space) count double. The served weights are the mean over 5
seeds (20260725, 20260801 to 20260804).

**Ladder models.** 1,755 leave-one-out pairs from the 2,558 annotated,
well-cut FSLD loops, split by pack into 1,236 training and 519 validation
pairs (seed 20260725). Negatives are of three types: random, matched in
tempo and key, and close in embedding space.

**Licenses.** Each FSLD loop has its own license; the counts for the
manifest and for the training split are in
[DATA_CREDITS.md](DATA_CREDITS.md#freesound-loop-dataset-fsld).

**Logged feedback.** An offline prototype can refit the fusion weights from
logged inserts, skips and undos
([research/README.md](research/README.md#feedback-training)). No refit
weights have been deployed.

## Evaluation

**Held-out pack co-membership.** Of 121 held-out packs, 54 supplied 323 queries.
The [LAION-CLAP](artifacts/heldout-eval-correction/sensitivity.json) and
[MS-CLAP](artifacts/msclap-sensitivity-correction/sensitivity.json) results
use the [corrected protocol](research/README.md#held-out-uncertainty-table-1).
A [post hoc check](artifacts/uploader-overlap-check/msclap.json) restricted
queries to uploaders absent from training. On those 135 queries from 25 packs,
the MS-CLAP `hard_similar` gain fell from +9.9 pp [+4.4, +15.4] to
+3.9 pp [−1.9, +10.3]. The subset estimate is too imprecise to establish a
gain or explain how much of the full result depends on uploader overlap.

**Behavioral tests** (MUSDB18-HQ stems with controlled changes such as
transposition or a shift of a few beats;
[`research/results-behavioral-v1.md`](research/results-behavioral-v1.md)).
The deployed fusion passes only the tape-speed test (P3). Beat-aligned chroma
and onset pattern pass more of the five tests, which is why `beat-fit-v1`
was built from them.

**Stem retrieval** (MUSDB18-HQ,
[`research/results-retrieval-v1.md`](research/results-retrieval-v1.md)).
Adding chroma to onset pattern did not improve on onset pattern alone
(point estimates; no paired interval was computed).

**Ladder models** (weak labels, validation split,
[`artifacts/pocketrank-context-fsld-v1/metrics.json`](artifacts/pocketrank-context-fsld-v1/metrics.json)):

| Model | Validation pairwise accuracy |
|---|--:|
| `linear-v1` | 0.8795 |
| `deepsets-v1` | 0.7203 |
| `pocketrank-context-v1` | 0.7425 |

The two-parameter baseline beats both larger models. This benchmark mostly
rewards embedding proximity, so it says little about musical usefulness.

## Grouping

Grouping answers a different question from ranking: which captured
fragments belong to the same project, judged by feeling and theme. In the
deployed `hybrid` mode Gemini decides and is shown the fusion score as a
hint; in the undeployed `fusion` mode the score decides
(`backend/ranking/grouping.py`). All three modes are described in
[ARCHITECTURE.md](ARCHITECTURE.md#who-decides-grouping).

The fusion grouping threshold, 15.31, is the smallest score at which
same-pack precision reaches 0.50 on the 484 training packs. On the 121
held-out packs it gives precision 0.937 [0.822, 0.995] and recall 0.325
[0.221, 0.480], and fusion's average precision is 0.127 [0.039, 0.206]
above plain MS-CLAP cosine
([`research/results-grouping-threshold-v1.md`](research/results-grouping-threshold-v1.md)).
Precision at a fixed threshold depends on library size, and in the app the
tags, tempo and key come from the product's own analysis, so these numbers
will not carry over exactly to a user's library.

## Limitations

Model-specific limits are stated with each result above. The system-level
list is in the [README](README.md#limitations).

## Ethical considerations

- Ranking only draws on the user's own library; other users' fragments are
  never proposed.
- Short retrieval experiments cannot show that the tool makes anyone more
  creative, and no such claim is made.
- Session audio uploaded for ranking is decoded in memory to compute
  embeddings, chroma and beat frames. The application does not save it or
  send it to third parties, though the web framework may spool a large
  upload to a temporary file while parsing the request.
- Feedback exports are pseudonymized and stay on the author's machine
  ([research/data/README.md](research/data/README.md#rules)).

## Intended use

Session-conditioned fragment suggestions during music production in
Audiotool, inside Pocket Producer. Not intended for general music
recommendation, playlist generation, or use outside this application.

## Contact

Chuling Li, chuling.li.cs@gmail.com
