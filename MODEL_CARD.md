# Model Card: Pocket Producer Ranking and Grouping

This card describes the models that propose library fragments in an open
Audiotool session and that group captured fragments into projects: what
each one computes, what data it was fitted on, how it was evaluated, and
where the evidence stops.

## Overview

A musician captures audio and lyric fragments. Gemini tags them, and two
agents (memory and producer) group them into projects. When the musician
opens an Audiotool session, a ranker proposes fragments from their own
library. The musician previews, inserts, skips or undoes each proposal, and
those actions are logged.

The goal is to propose fragments that would help continue the piece in the
session. No model measures that directly. Every score is a proxy
(similarity, tempo and key agreement, beat-level fit), and the musician
makes every decision. Model weights do not change while the app runs.

## Rankers

Nine rankers are registered in the deployment (`POCKET_ENABLE_CLAP=1`, with
the fusion weights file present). The default is `rules-v1`; the others can
be chosen in the panel. If a ranker cannot score a request, or does not
answer within 2 seconds, the request is served by `rules-v1` and marked as a
fallback.

| Ranker | Fitted weights | What it computes |
|---|---|---|
| `rules-v1` | No, 7 hand-set weights | Weighted sum of seven features in [0, 1]: tempo match 0.25, key match 0.20, intent match 0.20, role gap 0.15, tag overlap with fragments already inserted 0.10, tag novelty 0.05, recency 0.05. Roles in the session are inferred from the tags of inserted fragments, because the DAW reports only track kinds. When no role is known, role gap is not scored. |
| `fusion-5sig-v1` | Yes, 5 weights | Weighted sum of five signals: mean and maximum MS-CLAP cosine to the session's audio regions (`audio_cos_mean` 6.843134, `audio_cos_max` 8.332282), tempo (1.980148), key (0.367365) and tag Jaccard overlap (1.497088). Weights: [`artifacts/fusion-deploy/weights.json`](artifacts/fusion-deploy/weights.json). |
| `beat-fit-v1` | No | Beat-synchronous chroma agreement plus onset-pattern correlation on the project's beat grid, each standardized over the request's candidates. Rhythm is compared only on beats where both parts sound. Needs the project tempo, region positions and stored beat frames. |
| `harmonic-fit-v1` | No | Similarity of the session's mean chroma and the candidate's 12-bin chroma under the best of 12 transpositions. It measures fit after transposing, and the product never transposes, so it cannot tell a candidate from a transposed copy (behavioral test P2: 0.49). |
| `role-gap-v1` | No | Zero-shot CLAP probe of each candidate's instrument role; favors roles the session regions lack. |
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
  shown on its card but does not change the order. Fragments captured
  before beat frames were stored are left out; the backfill script has not
  been run on production data. See the
  [design notes](research/design-online-signals.md).
- **Session audio.** The fusion and cosine rankers use pooled region audio
  and metadata. `beat-fit-v1` adds approximate timeline placement from the
  session's first 10 seconds. None of them reproduces offsets, loops, mixing
  or effects of real DAW playback.

### Audio representation

MS-CLAP 2023 (1024 dimensions) is the deployed audio embedding.
LAION-CLAP music and MERT-v1-95M were used in research only; MERT's
license is non-commercial, and the audit of LAION-CLAP's training data
provenance is incomplete. Every stored vector records its `model_id`, `revision` (for
MS-CLAP, the SHA-256 of the checkpoint file when it can be located), `input_sha256`, `dims` and pooling
method, so vectors from different models or revisions are never mixed.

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

All fitted weights come from the Freesound Loop Dataset (FSLD), using pack
co-membership as a weak label: two loops from the same sample pack are
treated as belonging together, a proxy for "fits this session".

**Fusion weights.** The pack-only corpus has 1,797 loops from 605 packs. A
frozen split (seed 20260810) holds out 121 packs and leaves 484 packs
(1,389 loops) for training. The five weights were trained on those 1,389
loops with BPR (Bayesian Personalized Ranking, a pairwise loss that prefers
the positive over each negative). The loss was source-weighted, so each
pack contributes equally, and `hard_similar` negatives (the loop from
another pack closest to the positive in embedding space) count double. The
served weights are the mean over 5 seeds (20260725, 20260801 to 20260804). The split groups by
pack only: 58 of the 121 held-out packs share an uploader with
the training side.

**Ladder models.** 1,755 leave-one-out pairs from the 2,558 annotated,
well-cut FSLD loops, split by pack into 1,236 training and 519 validation
pairs (seed 20260725). Negatives are of three types: random, matched in
tempo and key, and close in embedding space.

**Licenses.** Each FSLD loop has its own license. Across the 9,493-item
manifest: CC-BY 4,827, CC0 3,230, CC-BY-NC 1,215, Sampling+ 221. The
1,389-loop training split behind the served weights is CC-BY 635, CC0 547,
CC-BY-NC 129, Sampling+ 78. Details and attribution are in
[DATA_CREDITS.md](DATA_CREDITS.md).

**Logged feedback.** Inserts, skips and undos can be turned into training
pairs, and `research/finetune_from_feedback.py` can refit the fusion
weights offline. The refit writes no weights unless they pass the
behavioral guardrail (`research/compat_tests/guardrail.py`). A
seven-signal variant that adds the two beat signals is research-only, and
the online loader refuses it. No refit weights have been deployed.

## Evaluation

All results use proxy labels (pack co-membership, controlled perturbations
of multitrack stems, stem retrieval). No listening study or human rating
was run, so none of these numbers says whether musicians prefer the
suggestions or whether the tool helps them create. Intervals are 95%
bootstrap intervals.

**Held-out pack co-membership.** The metric is pairwise accuracy: the
fraction of (positive, negative) pairs in which the positive is ranked
higher. On the 121 held-out packs, fusion minus MS-CLAP cosine is
+9.9 pp [+4.4, +15.4] on `hard_similar` negatives and +2.6 pp [+1.0, +4.2]
overall
([`artifacts/msclap-sensitivity-correction/sensitivity.json`](artifacts/msclap-sensitivity-correction/sensitivity.json)).
These numbers were obtained after a correction to the training protocol and
are exploratory. Restricted to the 25 held-out query packs whose uploader
has no pack on the training side (135 `hard_similar` queries), the
difference is +3.9 pp [−1.9, +10.3]
([`artifacts/uploader-overlap-check/msclap.json`](artifacts/uploader-overlap-check/msclap.json)),
too few queries to say whether the larger gain depends on recognizing
uploaders. With LAION-CLAP embeddings and unweighted BPR, the
`hard_similar` difference is +2.1 pp [−1.0, +5.3]. The two setups differ in
embedding, loss and mined negatives, so the gap shows configuration
sensitivity. It does not show what causes the gain or which setup is
better.

**Behavioral tests** (MUSDB18-HQ stems with controlled changes such as
transposition or a shift of a few beats;
[`research/results-behavioral-v1.md`](research/results-behavioral-v1.md)).
The deployed fusion passes only the tape-speed test (P3). Beat-aligned chroma
and onset pattern pass more of the five tests, which is why `beat-fit-v1`
was built from them.

**Retrieval and assignment** (MUSDB18-HQ). Given one stem, the task is to
find the context it came from among 50 that lack the same stem type.
Beat-aligned chroma plus onset pattern ranks the right context first for
54.0% of 594 stems [49.6, 58.4], MS-CLAP cosine for 14.1% and the deployed
fusion for 20.7%
([`research/results-assignment-v1.md`](research/results-assignment-v1.md)).
This study reuses the recordings of the earlier studies, the onset
combination was chosen after seeing them, the stems are studio recordings
with a steady beat, and one of its seven predictions (A1) was not supported.
In stem retrieval, adding chroma to onset pattern did not improve on onset
pattern alone (point estimates; no paired interval was computed). The
`COCOLA_HP_v1` comparison model was trained on MoisesDB, Slakh2100 and
CocoChorales, and its training files have not been checked for overlap with
the evaluation data.

**Ladder models** (weak labels, validation split,
[`artifacts/pocketrank-context-fsld-v1/metrics.json`](artifacts/pocketrank-context-fsld-v1/metrics.json)):

| Model | Validation pairwise accuracy |
|---|--:|
| `linear-v1` | 0.8795 |
| `deepsets-v1` | 0.7203 |
| `pocketrank-context-v1` | 0.7425 |

The two-parameter baseline beats both larger models. This benchmark mostly
rewards embedding proximity, so it says little about musical usefulness.

**Evaluation harness.** `backend/ranking/research/offline_eval.py` accepts
only pairwise labels, counts examples a model cannot score as skips (never
as zero), and can group logged pairs by hashed participant.

## Grouping

Grouping answers a different question from ranking: which captured
fragments belong to the same project, judged by feeling and theme.

In the deployed mode (`POCKET_GROUPING_MODE=hybrid`), Gemini decides from
the tags, the text, the creator's notes and a summary of the creator's own
edits. It is also shown the fusion score between fragments as a hint of how
alike two recordings sound. Whether Gemini's choice agrees with what the
fusion score alone would pick is recorded for each fragment. With `llm`, the
default when the variable is unset, Gemini decides without the scores.

A third mode, `fusion`, is implemented but not deployed. There the fusion
score decides (`backend/ranking/grouping.py`) and Gemini only writes the
narrative, project title and next action. Its threshold, 15.31, is the
smallest score at which same-pack precision reaches 0.50 on the 484
training packs. On the 121 held-out packs it gives precision 0.937
[0.822, 0.995] and recall 0.325 [0.221, 0.480], and fusion's average
precision is 0.127 [0.039, 0.206] above plain MS-CLAP cosine
([`research/results-grouping-threshold-v1.md`](research/results-grouping-threshold-v1.md)).
Precision at a fixed threshold depends on library size, and in the app the
tags, tempo and key come from the product's own analysis, so these numbers
will not carry over exactly to a user's library. No grouping mode has been
compared with how musicians group their own work.

## Limitations

The limits of each evaluation are stated with its result above. Two more
apply to the system as a whole:

- **Edit summaries change prompts only.** With `POCKET_EDIT_CONTEXT=1` (on
  in the deployment), Gemini is shown a summary of the user's own edits
  (tags added or removed, titles replaced, suggestions completed or skipped)
  when it writes tags, titles, suggestions and grouping decisions. Its
  effect has not been evaluated, and the behavioral guardrail does not
  cover it.
- **Similarity is not fit.** Two loops can be close in every embedding and
  still not belong in the same track. This is one reason `rules-v1` stays the
  default.

## Ethical considerations

- Ranking only draws on the user's own library; other users' fragments are
  never proposed.
- Short retrieval experiments cannot show that the tool makes anyone more
  creative, and no such claim is made.
- Session audio uploaded for ranking is decoded in memory to compute
  embeddings, chroma and beat frames. The application does not save it or
  send it to third parties, though the web framework may spool a large
  upload to a temporary file while parsing the request.
- Feedback is exported with `backend/scripts/export_feedback.py`, which
  fetches only allowlisted fields and replaces user IDs with a salted
  one-way hash. Exports stay on the author's machine.

## Intended use

Session-conditioned fragment suggestions during music production in
Audiotool, inside Pocket Producer. Not intended for general music
recommendation, playlist generation, or use outside this application.

## Contact

Chuling Li, chuling.li.cs@gmail.com
