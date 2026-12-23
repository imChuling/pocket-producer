# How to find a backing part for a vocal idea

This is an offline design study for Pocket Producer, separate from the
submitted evaluation. It changes no deployed ranker, grouping policy,
default model, learned weight or audio placement.

## Product decision

Treat similarity, musical compatibility and membership in a project as
three questions. A musician can want another take with a similar sound,
a different part to play alongside it, or all sketches they wrote for a
particular song. An audio pair can answer the first two questions only
partially. A note saying “save this for another song” takes priority over
either score.

- Capture can store the existing MS-CLAP vector, tempo confidence, pitch
  evidence and timed frames once. The encoder is a third-party model.
  Pocket Producer learns its own five-signal fusion weights with BPR.
- Library can offer two distinct searches for similar sounds and for
  complementary parts. Give the latter multiple candidates to audition.
  Keep a low score distinct from missing measurements.
- Memory and Projects can show the measured reasons for a connection
  alongside creator context. Preserve the current hybrid decision and
  disagreement logs while testing alternative proposals without writes.
  Text-only fragments need a separate path.
- In Audiotool, distinguish a placed loop from an unplaced sketch. The
  session clock is authoritative for placed material. For a rough sketch,
  offer a reversible preview with an adjustable start. Keep Rules as the
  default and learned scoring selectable.
- Gemini can translate evidence into useful language. In an experimental
  model-led workflow, keep audio scores, candidate IDs and placements
  outside the generated text. The deployed system still uses Gemini for
  tags and relationship decisions. A true summary-only variant would need
  to remove the text-vector prerequisite for audio grouping, provide
  independent roles, and handle missing audio without asking a language
  model to decide.

Measure the next product iteration with blinded top-three auditions
and a separate “belongs in this project” choice. A retained insert and
an explicit rejection from the same served list can supervise offline
ranking. An undo invalidates that positive. A skipped or unplayed result
does not establish dislike. Keep weights fixed online.

## Diagnostic

```sh
HF_HUB_OFFLINE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=2 \
  backend/.venv/bin/python e2e/complementary_retrieval.py "$TRAIN_ARCHIVE" --blocks 6
backend/.venv/bin/python -m pytest -q e2e/test_complementary_retrieval.py
```

Use the cached MS-CLAP 2023 model and the local MUSDB18-HQ archive. Six
disjoint blocks of 16 training songs follow [the paired recording
diagnostic](paired_music.py). Each song contributes a high-vocal-energy
20 s passage. The query is its first 10 s. All 16 candidates have the
opposite role. Each is cropped at 0 s or 1 s into its own passage. The
same condition applies to every candidate in a pool. The reverse search
uses the backing as the query. The experiment supplies the roles and
uses no Gemini or text embeddings. It does not test automatic role
identification. All 96 tracks were already used for local diagnostics.
The first two blocks informed previous cue development.

The target is the corresponding stem from the original recording. Higher
ranks count as better. A tie across the cutoff earns fractional credit
under uniform tie breaking. Random Recall@1 is 6.25% and Recall@3 is
18.75%. The two directions share songs. Treat their average as a
descriptive measure, with no assumption of independent samples.

| Label | Score |
|---|---|
| Cosine | Frozen MS-CLAP audio similarity |
| Fusion | Existing library pair scorer using the frozen five weights, measured BPM and key, and supplied role tags. Opposite roles have no tag overlap. This differs from scoring an open DAW session. |
| Cue then Fusion | Prioritize a shared accent run or alignment in both halves, then sort by Fusion |
| Anchored | Sum the ranks of onset correlation and changing pitch-class agreement. Allow at most two analysis hops of jitter |
| Flexible | Same comparison, searching for an onset offset up to 1.25 s either way |
| With Fusion | Add the rank of the existing Fusion score to the two temporal ranks, without fitting coefficients |

The two temporal variants compare pitch classes in roughly half-second
bins at the inferred lag against unordered overlap. Neither uses the true
offset in scoring. Neither is the released Beat Fit implementation.
If timing evidence is unavailable for any candidate, the temporal
comparisons fall back to Fusion for the entire query. The additional
offset check was added after examining the first 32 retrieval examples.
It measures localization on the known partner, independently of retrieval.

Same-song recovery can exploit recording and production cues, including
bleed. The vocal stem may contain harmonies. A displaced crop still
overlaps the query by nine seconds. Free timing, different performances,
unknown roles, absent partners, and artist preference require separate
tests. These exploratory results do not establish superiority over
Gemini or validate automatic project creation.


## Exploratory results, 19 December 2026 UTC

Each condition below includes 96 vocal queries and 96 backing queries.
All 192 queries in each condition had timing features available. Scores
are percentages pooled across the two directions.

| Method | Aligned R@1 | Aligned R@3 | Later crop R@1 | Later crop R@3 |
|---|---:|---:|---:|---:|
| Cosine | 15.6 | 37.0 | 14.1 | 37.0 |
| Fusion | 14.6 | 38.5 | 15.1 | 41.1 |
| Cue then Fusion | 24.5 | 42.2 | 16.1 | 42.2 |
| Anchored | 44.5 | 66.8 | 20.2 | 38.2 |
| Anchored with Fusion | 39.2 | 67.9 | 22.8 | 45.4 |
| Flexible | 35.3 | 52.5 | 25.3 | 48.7 |
| Flexible with Fusion | 34.9 | 56.8 | 30.1 | 55.5 |

In the last four blocks alone, anchored timing retrieved the aligned
partner in the top three 67.6% of the time. Including Fusion yielded
66.1%. The small pooled advantage of adding Fusion for aligned R@3
did not persist in this subset. For the later crop, flexible timing
with Fusion reached 52.3% compared with 38.3% for Fusion alone.

On the correct partner, the peak correlation was within two analysis
hops of the known delay for 104/192 aligned and 23/192 displaced queries.
The latter result argues against moving a recording automatically.

Use these numbers to design auditions. They do not tell us which timing
condition a new recording belongs to. The figures are separate conditions,
not performance of a system that knows which algorithm to pick on its own.
The next comparison should include independent takes, no-match queries
and musicians' choices, with the policy frozen before evaluation.
