# Verification Status

What Pocket Producer's evaluation pipeline verifies, what it does not, and what we know about the gap.

Regression tests cover fail-closed cache integrity, named feedback vectors
and availability, research-only extended weights, artifact-to-loader scoring,
beat-fit ties and negative correlation, corrupt-record isolation and bounded
finite beat inputs. Function-level agreement with the frozen research
signals (their full-grid definitions) does not validate real DAW rendering with offsets, loops or effects; no
automated live-DAW test exists, and the production beat-frame backfill has
not been run.

## Ranking pipeline

### Verified (unit-tested, deterministic)

| Component | What the tests prove | Test file |
|---|---|---|
| Registered rankers | Nine rankers are registered in the default deployment (with `POCKET_ENABLE_CLAP=1` and the fusion weights present, as deployed): `rules-v1`, `recency-v1`, `mean-session-v1`, `text-only-v1`, `audio-cosine-v1`, `role-gap-v1`, `harmonic-fit-v1`, `beat-fit-v1` and `fusion-5sig-v1`. Each has its own row below | `test_service.py`, per-ranker files |
| Rules ranker (rules-v1) | Tempo/key/intent/novelty/tag-overlap/recency/role-gap features score correctly; a candidate filling a missing role outranks one repeating a role already in the session; evidence labels match contributions; limit truncation; empty-candidate edge case; stable tie-breaking by fragment ID; the offline stand-in uses a subset of the live signals | `test_baselines.py`, `test_features.py` |
| Beat Fit ranker (beat-fit-v1) | An in-step candidate ranks first with beat evidence; rhythm is compared only on beats where both parts sound, and a candidate whose accents oppose the session gets a signed negative correlation, not a match; a rhythm value measured for one candidate is reported without changing the order; candidates without beat data are skipped, and no tempo or no scorable candidate raises; a corrupt candidate does not discard a valid one | `test_beat_fit_ranker.py` |
| Fusion ranker (fusion-5sig-v1) | Closer audio embedding ranks first; tempo breaks audio tie; key signal is zero when session key is absent (Audiotool never provides key); a key typed in the intent matches a compact fragment key such as `Em`; tag Jaccard uses context_tags; candidates without embeddings are left out and the ranker refuses when none can be scored; evidence is relative to the served set and sorted; the signal vector is exposed for exposure logging; weight arity check at load | `test_fusion_ranker.py` |
| Grouping score | Pair score takes every fusion term for an identical pair; cosine fills both audio terms; symmetric in the two fragments; a compact key matches its spoken form; unusable vectors raise | `test_grouping_score.py` |
| Fusion grouping (flag) | Threshold equals the calibrated value; joins the project whose members score highest, by member mean; below threshold stays ungrouped; new project takes every close ungrouped fragment; unscorable vectors counted; ties go to the project. In fusion mode the decision is executed and recorded; generated words cannot change it; a creator note saying "stands alone" wins; a note naming a place, or a fragment without an audio vector, goes to the agent path and is recorded; no note means no model call; the mode defaults to `llm`, which runs the agent path unchanged; weights resolve from the repository root | `test_fusion_grouping.py` |
| Hybrid grouping and edit context (flags) | Hybrid mode scores the library and states what the fusion rule would choose; the deciding prompt gets the scores, the threshold and what it means, puts emotion and theme first with the score as one supporting link, and is unchanged outside hybrid mode; memory neighbors carry their score or "no score" only in hybrid mode; agreement with the fusion rule is recorded for join, new project and no group. The edit profile is compiled from the user's recorded edits; a user with no edits, or the flag off, gives exactly today's prompts; each purpose sees only its part; typed text cannot close the data block; tagging and next-action prompts receive it. The title, tags and skip-action routes record what changed | `test_hybrid_and_edit_context.py`, `api/test_edit_recording.py` |
| Audio cosine ranker | Prefers candidate closest to intent; evidence attached; candidates without embeddings are left out, refusal when none remain; empty intent raises; scores bounded and sorted; limit respected with stable ties | `test_audio_cosine.py` |
| Session encoding (`/session-embed`) | Returns CLAP vector and 12-dim chroma per region (stereo downmixed, deterministic 7 s window for CLAP, 60 s cap for chroma); per-file failure reasons and a partial result on timeout; 503 when CLAP is disabled | `test_ranking_routes.py`, `test_msclap_preprocessing.py` |
| Decision pairs and fine-tuning | Within one served list, a proposal with a retained logged insertion is paired with an explicitly rejected one; an accept without an insert is not a positive, undo cancels its insertion, preview is not a decision; unverified or mismatched exposures are dropped; warm-started BPR stays anchored to the base weights; deterministic per seed | `test_feedback_pairs.py` |
| Rate limiting and quota | Buckets are per signed-in user (token hash), not per NAT address; the daily LLM allowance is exact and rejections are not counted | `test_rate_limit_key.py`, `test_daily_quota.py` |
| Mean session ranker | Ranks by similarity to mean of region embeddings; single-region context works; missing region embeddings raises | `test_more_baselines.py` |
| Text cosine ranker | Prefers closest candidate in text space; candidates without a text embedding are left out; empty intent raises | `test_more_baselines.py` |
| Recency ranker | Newest fragment ranks first; evidence uses recency code; ties stable by ID and limit respected | `test_more_baselines.py` |
| Harmonic fit | Identical chromas score 1; transposed chromas detected; different quality scores lower; zero/both-zero chromas handled; score in valid range; sine wave peaks at correct chroma bin; silence returns zero | `test_harmonic.py` |
| Role probe | Valid roles returned; aligned embedding classifies correctly; zero embedding yields zero confidence; confidence sums to one; threshold boundary; missing/present/all-filled role gap logic | `test_role_probe.py` |
| Ranking service | Known healthy adapter resolves without fallback; unknown model falls back to rules; unhealthy adapter falls back; adapter exception falls back; response carries server request ID; direct rules request is not marked fallback; model cards listed | `test_service.py` |
| Feature functions | Tempo match: exact=1, close=high, far=0, missing=0, bounded, half/double tempo=0. Key match: case-insensitive, relative mode, fifth mode. Intent match, novelty, recency | `test_features.py` |

### Verified (integration-level)

| Component | What the tests prove | Test file |
|---|---|---|
| Fragment ingest API | Text ingestion lifecycle; empty/oversized input rejected; prompt injection flagged but accepted; XML tag injection stripped; invalid/nonexistent fragment IDs handled; text truncation at max chars; edit creates history | `test_api_integration.py` |
| Rescue score | Single-fragment, high/medium/low score projects; no-emotion-tags edge case; near-complete demo scenario; specific sample calculation | `test_rescue_score.py` |

### Verified (offline evaluation harness)

| Component | What the tests prove | Test file |
|---|---|---|
| Offline eval | Rules scores a constructed example; audio cosine uses precomputed intent embedding; missing intent is a reported skip (not a silent zero); per-participant grouping; unknown model rejected; non-pairwise labels rejected; mean session skips/scores correctly; every comparison model, baselines and learned, is scorable on one dataset; learned models skip without context; ladder IDs without scorers rejected | `test_offline_eval.py` |
| Metrics | Pairwise accuracy: counts correct orderings, tie=0.5, empty rejected. Log loss: bounds enforced, uniform probability is log2. nDCG: graded labels required/computed, perfect order is 1. MRR: requires single positive, computes | `test_metrics.py` |

### Verified (representation/embedding layer)

| Component | What the tests prove | Test file |
|---|---|---|
| CLAP adapter (MS-CLAP) | Audio embedding is finite, unit-norm, 1024-d; text and audio live in comparable space; style scores run on real model | `test_msclap_adapter.py` |
| MERT adapter | Import does not load weights; text tower absent; audio embedding is finite, unit-norm, 768-d; different audio gives different embeddings | `test_mert_adapter.py` |
| Adapter caching | Same audio yields same embedding; different audio yields different embedding; text encoding deterministic; record carries full lineage; NaN output rejected; cache hit skips recompute; different model revision is cache miss | `test_adapters.py` |
| Representation records | Valid record roundtrips; missing revision/input hash rejected; dims mismatch rejected; NaN/Inf vectors rejected; unknown modality rejected; legacy embedding becomes text representation; fragment without embedding returns none | `test_representations.py` |
| Enrichment | Owned fragment gets stored vector; legacy text embedding attached; foreign fragment never leaks a vector; missing/invalid IDs stay none; existing embeddings not overwritten | `test_enrichment.py` |

### Verified (training/research)

| Component | What the tests prove | Test file |
|---|---|---|
| Weak-pair generation | Positive shares source with context; negatives never from context source; context size 2-4; small sources skipped; deterministic given seed; different seed changes sampling; negative types labeled; no source in both splits; split is deterministic; val fraction respected | `test_weak_pairs.py` |
| Model training | Linear model learns above chance; context model trains with finite loss; training is deterministic given seed | `test_training.py` |
| Model ladder | Forward is finite on CPU; region token order invariant; padding does not change output; candidate content changes output; context model under 500k params at full size; ladder capacity strictly increasing; save/load reproduces outputs; checkpoint records param count | `test_model_ladder.py` |
| Ladder adapter | Scores and orders candidates; missing/non-finite/wrong-dimension regions raise; all-unscorable candidates raise; wrong-dim/non-finite candidates skipped; unscorable request falls back to rules; model card has provenance and no filesystem path | `test_ladder_adapter.py` |
| Ladder E2E | Each ladder model serves without fallback; unscorable candidates fall back to rules; model cards expose ladder provenance | `test_ladder_e2e.py` |
| Capacity harness | Reports all three ladder rungs; parameters increase and stay in budget; latencies positive and outputs finite; parameter counts deterministic | `test_capacity_harness.py` |

### Verified (data export/feedback)

| Component | What the tests prove | Test file |
|---|---|---|
| Feedback export | Identity and auth fields stripped; participant ID hashed one-way and stably; an empty salt is refused; research fields kept for both feedback events and served lists. The export script asks the database only for allowlisted fields, writes no raw user ID or free text even if the database returned whole documents, and its output feeds the feedback pair builder | `test_feedback_export.py`, `test_export_feedback_script.py` |
| Zero-shot style scoring | Scores cover fixed vocabulary only; deterministic; scores are cosines in valid range; top styles ordered by score | `test_zero_shot.py` |
| Retrieval | Returns ranked matches for owner only; deleted fragments hard-filtered; k truncates; empty library returns empty; dimension mismatch raises; scores are descending cosines | `test_retrieval.py` |
| Intent parsing | Lowercases/dedupes/caps tags; roles restricted to vocabulary; out-of-range BPM dropped; unparseable key dropped; empty result is none; parses structured response; empty text returns none without API call; failure returns none; cache hits skip second call. Apply: no parsed intent = identity; expands text intent with new tokens only; LLM fills blank BPM/key only; live session values always win; original request not mutated | `test_intent.py` |


## Not verified

These are known gaps. They are listed here so that reviewers can distinguish between "tested and works" and "believed to work but not proven."

| Gap | Why it matters | Mitigation |
|---|---|---|
| End-to-end ranking quality against human preference | Unit tests verify that each signal fires correctly in isolation, but nothing here tests whether the rankings agree with what a musician would choose. | Three kinds of evidence are kept apart: offline experiments on proxy labels (pack co-membership, controlled perturbations, stem retrieval), which are reported with intervals; usage logs (previews, accepts, rejects, inserts, undos), which are recorded but not yet analysed; and preference validation with musicians, which has not been done. No result is described as preference-validated. |
| Session audio embedding quality in production | Adapter tests prove embeddings are finite, unit-norm, and deterministic, but do not verify that the learned embedding space captures musically meaningful similarity for the genres Pocket Producer users actually record. | The bakeoff harness (`test_bakeoff.py`) tests pack co-membership recall as a proxy for musical coherence. MS-CLAP and MERT are published, peer-reviewed models; we verify our adapter wrapping, not the upstream model. |
| Key signal (zero unless typed) | Audiotool sessions never expose key metadata, so the fusion ranker's key term contributes only when the typed intent states a key; then it is compared with the stored compact fragment key after both are converted to the two-word form. | `test_key_signal_zero_when_session_key_none` and `test_typed_key_matches_compact_fragment_key`. |
| Explanation accuracy in a live DAW session | Component tests check that candidates and their evidence are rendered (`continuation-panel.test.tsx`), but whether the explanation shown matches what the musician hears in a real Audiotool session has not been verified end to end. | The evidence schema is stable (`RankEvidence` in `schemas.py`) and typed end to end; evidence labels state measurements, not judgements. |
| Latency under concurrent load | The ranking API has a 2-second timeout and falls back to the rules ranker, but there is no load test proving the timeout fires correctly under realistic concurrency. | The timeout is a standard `asyncio.wait_for`; the fallback path is tested (`test_service.py`). |
| Fragment audio validation | Audio files are accepted if `soundfile` can decode them, but there is no test for corrupt, truncated, or adversarial audio input beyond what soundfile itself rejects. | `soundfile.read` failures are caught and return empty embeddings; audio rankers leave out candidates they cannot score, and when none can be scored the request falls back to `rules-v1`. |

## How to run the tests

```bash
cd backend
python -m pytest tests/ -x -q
```

Adapter tests that require model weights (`test_msclap_adapter.py`, `test_mert_adapter.py`) are skipped automatically when weights are not present. Ladder E2E tests require `POCKET_LADDER_DIR` to point at trained checkpoints.
