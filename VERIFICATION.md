# Verification Status

## How to run the tests

Setup:

- Python 3.11 or newer, with the backend and research dependencies from
  `backend/pyproject.toml` and the test tools:
  `pip install -e "backend[research]" pytest ruff`.
- Torch and torchvision must be a compatible pair, or pytest fails while
  collecting the tests.
- On a machine with restricted file permissions, point Numba at a writable
  cache, for example `NUMBA_CACHE_DIR=/tmp/pocket-numba-cache` before each
  pytest command.
- The frontend suite needs `pnpm install` first.

```bash
# From the repository root
(cd backend && python -m pytest -q)   # 533 pass, 2 skipped, about 30 s
(cd backend && ruff check .)
python -m pytest -q research/tests    # 119 pass, about 3 min
(cd frontend && pnpm run check)       # eslint, tsc, then 114 Vitest tests in 13 files
```

Reading the results:

- The two skipped backend modules are real-model smoke tests
  (`test_msclap_adapter.py`, `test_mert_adapter.py`). They run when
  `POCKET_RESEARCH_MODELS=1` is set and the model weights are installed.
- The ladder end-to-end tests load the committed checkpoints under
  `artifacts/pocketrank-context-fsld-v1/` and skip only if those are missing.
- The COCOLA tests skip when the separate COCOLA checkout, its checkpoint,
  `lightning` or `efficientnet_pytorch` is missing (setup in
  [research/README.md](research/README.md#models)). In every other test, an
  import error from a missing dependency is a failure.
- One API test uses a deliberately slow ranker, which logs an exception
  after its timeout. Judge the run by the pytest exit code and counts.

Unless a path is given, backend test files are in `backend/tests/ranking/`,
`backend/tests/api/` or `backend/tests/`.

## What is tested

### Rankers

| Component | What the tests check | Test file |
|---|---|---|
| Ranker registry and service | A known healthy ranker resolves without fallback; an unknown, unhealthy or failing ranker falls back to `rules-v1` and says so; a direct `rules-v1` request is not marked as a fallback; a missing fusion weights file is logged; the response carries a server request ID; model cards are listed | `test_service.py` |
| `rules-v1` | Each feature scores correctly; a candidate that fills a missing role outranks one that repeats a role; role gap is not scored when no role is known; evidence matches contributions; limit truncation; empty candidate list; ties sort by fragment ID; the offline stand-in uses a subset of the live signals | `test_baselines.py`, `test_features.py` |
| Feature functions | Tempo match (exact, close, far, missing, half or double tempo), key match (case, relative and fifth relations), intent match, novelty, recency, including mixed time-zone timestamps | `test_features.py`, `test_recency_timezones.py` |
| `beat-fit-v1` | An in-step candidate ranks first with beat evidence; rhythm is compared only on beats where both parts sound; opposed accents give a signed negative correlation; a rhythm value measured for one candidate is reported without changing the order; candidates without beat data are skipped; no tempo or no scorable candidate raises; a corrupt candidate does not discard a valid one; corrupt logged beat frames do not break fusion logging | `test_beat_fit_ranker.py` |
| Beat grid and frame analysis | The grid starts at zero and covers whole beats in 10 s; regions land at their positions and stop at their end; overlapping regions combine; invalid tempos, non-finite values and malformed stored frames are rejected or marked unavailable; frame analysis, pooling and signals match the research implementation numerically | `test_beat_sync.py` |
| `fusion-5sig-v1` | Closer audio ranks first; tempo breaks an audio tie; the key term is zero when the session has no key; a key typed in the intent matches a compact fragment key such as `Em`; tag Jaccard uses the session's context tags; candidates without embeddings are left out, and the ranker refuses when none can be scored; evidence is relative to the served set; the signal vector is exposed for logging; the loader rejects wrong arity and research-only files | `test_fusion_ranker.py` |
| Served weights | The backend copy of the fusion weights is identical to `artifacts/fusion-deploy/weights.json` | `test_deployed_weights.py` |
| `audio-cosine-v1` | Prefers the candidate closest to the intent; candidates without embeddings are left out; refuses when none remain; empty intent raises; scores bounded and sorted; limit and stable ties | `test_audio_cosine.py` |
| `mean-session-v1`, `text-only-v1`, `recency-v1` | Ranking by similarity to the mean region embedding; missing region embeddings raise; closest text candidate first; newest fragment first; stable ties and limit | `test_more_baselines.py` |
| `harmonic-fit-v1` | Identical chromas score 1; transposed chromas are detected; a different chord quality scores lower; zero chromas handled; a sine wave peaks in the right chroma bin | `test_harmonic.py` |
| `role-gap-v1` | Valid roles; an aligned embedding is classified correctly; zero embedding gives zero confidence; confidences sum to one; role gap logic | `test_role_probe.py` |
| Intent parsing | Tags lowercased, deduplicated and capped; roles limited to the vocabulary; out-of-range BPM and unparseable keys dropped; failures return nothing; cache hits skip a second call. Applying the intent only fills a blank BPM or key, and live session values always win | `test_intent.py` |

### API and grouping

| Component | What the tests check | Test file |
|---|---|---|
| Ranking routes | Ranking requires a signed-in user; exposures are logged, including on fallback, with fusion signal vectors; a failing intent step, database read or exposure log does not fail the request; a slow ranker triggers the 2-second timeout fallback; feedback uses the server-side user ID and is marked verified only when a logged exposure exists | `api/test_ranking_routes.py` |
| Session encoding (`/session-embed`) | Returns an MS-CLAP vector, 12-bin chroma and beat data per region; stereo is downmixed and long clips are cropped to the model window deterministically; per-file failure reasons; a timeout keeps completed files; 503 when CLAP is disabled | `api/test_ranking_routes.py`, `test_msclap_preprocessing.py` |
| Fragment API | Text ingest lifecycle; empty or oversized input rejected; prompt injection flagged and XML tags stripped; invalid and missing IDs; edits keep history and do not overwrite concurrent edits or newer analysis; account deletion removes ranking logs and quota | `test_api_integration.py` |
| Audiotool project links | Linking creates or reuses a session project; unlinking and fragment deletion clean up placements; concurrent links and deletions stay consistent; undo removes one placement and retries are idempotent | `api/test_projects_audiotool.py` |
| Rate limiting and quota | Buckets are per signed-in user (token hash), so two users behind one NAT address are separate; the daily allowance is exact and rejections are not counted | `api/test_rate_limit_key.py`, `api/test_daily_quota.py` |
| Grouping score | An identical pair takes every fusion term; cosine fills both audio terms; symmetric; a compact key matches its spoken form; unusable vectors raise | `test_grouping_score.py` |
| Fusion grouping mode | The threshold equals the calibrated value; a fragment joins the project whose members score highest on average; below the threshold it stays ungrouped; the decision is executed and recorded, and generated text cannot change it; a creator note saying "stands alone" wins; a note naming a place, or a fragment without an audio vector, goes to the agent path; the mode defaults to `llm` | `test_fusion_grouping.py` |
| Hybrid grouping and edit context | In hybrid mode the deciding prompt gets the scores and the threshold, puts emotion and theme first, and is unchanged in other modes; agreement with the fusion rule is recorded. The edit summary is built from the user's own recorded edits; with no edits or the flag off, prompts are exactly as before; typed text cannot close the data block. Title, tag and skip routes record what changed | `test_hybrid_and_edit_context.py`, `api/test_edit_recording.py` |
| Rescue score | High, medium and low projects; single fragment; no emotion tags; a project with a near-complete demo recording; one worked calculation | `test_rescue_score.py` |
| Supporting services | Upload and playback MIME types agree; the deploy script exits according to readiness; the MCP client shim passes auth; the resurrect job does not repeat a notification | `test_audio_mime.py`, `test_deploy_readiness.py`, `test_mcp_client_shim.py`, `test_resurrect_job.py` |

### Representations and retrieval

| Component | What the tests check | Test file |
|---|---|---|
| Adapter caching | Same audio gives the same embedding; text encoding is deterministic; records carry full lineage; NaN output rejected; a cache hit skips recompute; a new model revision is a cache miss | `test_adapters.py` |
| Representation records | Round trip; missing revision or input hash rejected; dimension mismatch, NaN or Inf rejected; unknown modality rejected; legacy text embeddings converted | `test_representations.py` |
| Enrichment | An owned fragment gets its stored vector; another user's fragment never leaks a vector; existing embeddings are not overwritten | `test_enrichment.py` |
| Retrieval | Matches only the owner's fragments; deleted fragments filtered; `k` truncates; dimension mismatch raises; scores are descending cosines | `test_retrieval.py` |
| Zero-shot style scoring | Fixed vocabulary only; deterministic; scores in range and ordered | `test_zero_shot.py` |
| Real-model smoke tests (skipped by default) | MS-CLAP audio embedding is finite, unit-norm and 1024-d; MERT is 768-d, has no text tower, and loads no weights on import | `test_msclap_adapter.py`, `test_mert_adapter.py` |

### Feedback, training and offline evaluation

| Component | What the tests check | Test file |
|---|---|---|
| Decision pairs and refitting | Within one served list, a retained logged insertion is paired with an explicit rejection; an accept without an insert is not a positive; undo cancels its insertion; a preview is not a decision; unverified or mismatched exposures are dropped; signals are aligned by name; warm-started BPR stays anchored to the base weights and is deterministic per seed | `test_feedback_pairs.py` |
| Feedback export | Identity and auth fields stripped; participant ID hashed one-way and stably; an empty salt is refused; the script asks the database only for allowlisted fields and its output feeds the pair builder | `test_feedback_export.py`, `test_export_feedback_script.py` |
| Offline evaluation and metrics | Only pairwise labels accepted; an unscorable example is a reported skip, never a zero; a pair with one candidate outside the returned list counts by rank, and one with neither returned is reported as `skipped_unreturned`; per-participant grouping; unknown models rejected. Pairwise accuracy (ties count 0.5), log loss, nDCG and MRR | `test_offline_eval.py`, `test_metrics.py` |
| Weak pairs and representation bakeoff | Positives share the context's pack and negatives never do; negative types labeled; no pack in both splits; deterministic per seed. The bakeoff harness computes pack co-membership recall correctly on constructed data | `test_weak_pairs.py`, `test_bakeoff.py` |
| Ladder models | Forward pass finite on CPU; token order and padding invariant; under the 500,000-parameter budget; save and load reproduce outputs; the adapter rejects bad inputs and falls back to rules; each checkpoint serves end to end; the capacity harness reports parameters and finite latencies | `test_training.py`, `test_model_ladder.py`, `test_ladder_adapter.py`, `test_ladder_e2e.py`, `test_capacity_harness.py` |

### Research code (`research/tests/`)

| Component | What the tests check |
|---|---|
| Behavioral guardrail | Fails closed on missing, partial or invalid stores and weight files; enforces the pinned manifest; accepts the baseline; a refit from logged decisions that goes against the guardrail writes no weights and quarantines existing ones; a five-signal refit loads and scores in the online ranker (`test_compat_guardrail.py`, `test_compat_finetune_guardrail.py`) |
| Perturbations and beat grid | Pitch, tempo, tape-speed and beat shifts change what they should and nothing else; the beat grid lands on true beats and is deterministic (`test_compat_perturb.py`, `test_compat_beatgrid.py`, `test_compat_progression.py`) |
| Datasets and studies | The MUSDB18-HQ loader, retrieval and assignment pools, COCOLA wrapper, report rendering, feedback analysis and the uploader-overlap check (`test_compat_musdb.py`, `test_compat_retrieval.py`, `test_compat_assignment.py`, `test_compat_cocola.py`, `test_compat_render.py`, `test_analyze_feedback.py`, `test_uploader_overlap_check.py`) |

### Frontend (`frontend/src/`, Vitest)

| Component | What the tests check |
|---|---|
| Insert and undo | The document is modified only after the sample upload is acknowledged; a region is created at the playhead in a real Nexus document; undo removes exactly what the insert created, keeps a musician's later copy, and is idempotent (`lib/audiotool/insert-fragment.test.ts`) |
| Suggestion panel | Candidates render with evidence; fallback results are labeled; only server-registered models are offered; preview and skip send feedback; skipped fragments can be restored (`components/audiotool/continuation-panel.test.tsx`) |
| Session reading | The session fingerprint is deterministic and reports a missing tempo as missing; session audio sends tempo and region positions, selects samples on the opening grid before the eight-file cap, and does not cache a partial encode (`lib/audiotool/session-fingerprint.test.ts`, `lib/audiotool/session-audio.test.ts`) |
| Audiotool page and client | Connection, project import, undo receipts and ranking context stay within the right project (`app/audiotool/page.test.tsx`, `lib/audiotool/client.test.ts`, `lib/audiotool/import-project.test.ts`) |

## What is not tested

| Gap | Why it matters | What exists instead |
|---|---|---|
| Ranking quality against what musicians would choose | The tests check that each signal is computed correctly. Nothing tests whether the rankings match a musician's choices. | Offline experiments on proxy labels (pack co-membership, controlled perturbations, stem retrieval), reported in the [README](README.md#evaluation) and [MODEL_CARD.md](MODEL_CARD.md#evaluation). Usage logs (previews, inserts, skips, undos) are recorded; an analysis script exists (`research/analyze_feedback.py`), and no analysis of them is reported. |
| Embedding quality for users' own recordings | Adapter tests check that embeddings are finite, unit-norm and deterministic. Whether they capture musically meaningful similarity for what users record is untested. | The bakeoff harness measures pack co-membership recall on FSLD as a proxy. MS-CLAP and MERT are published models; the tests cover the wrapping code only. |
| Real DAW playback | Beat signals are checked against the research implementation on the full beat grid. No automated test plays a session in Audiotool, so offsets, loops and effects are not covered. | The insert and undo flow is tested against a real Nexus document in Node. |
| Beat-frame backfill | Fragments captured before beat frames were stored are skipped by `beat-fit-v1`. The backfill script has not been run on production data. | `backend/scripts/backfill_representations.py` exists. |
| Explanations in a live session | Component tests check that evidence is rendered. Whether it matches what the musician hears is untested. | Evidence labels state measurements only (`RankEvidence` in `backend/ranking/schemas.py`). |
| Latency under concurrent load | A single slow ranker is tested to trigger the 2-second fallback, but there is no load test with many concurrent requests. | `test_slow_adapter_triggers_timeout_fallback` in `api/test_ranking_routes.py`. |
| Corrupt or adversarial audio | Audio is accepted if `soundfile` can decode it; there are no tests with corrupt, truncated or adversarial files beyond what `soundfile` rejects. | Decode failures are reported per file by `/session-embed`; rankers leave out candidates they cannot score, and if none can be scored the request falls back to `rules-v1`. |

## Known limitations left open

Found in a code review on 2026-11-30 and not fixed in this version.

- **Regrouping a two-fragment project replaces it.** When a fragment of a
  two-fragment project is regrouped, the project is dissolved before the
  agents decide, so a successful decision creates a new project: a new id
  and title, without the old completed and skipped actions.
- **Moving a neighbour.** When the agents attach a fragment that sits in a
  two-fragment project, that project is dissolved, as in regrouping. If the
  same run then fails, only the regrouped fragment's own project is restored.
- **Bridging projects.** The off-contract `bridge_projects` path deletes the
  bridged projects before it names the merged one; a failure in between
  loses them, and the restore does not cover them.
- **Daily LLM allowance.** Only `/ingest` and `/intent` count against it.
  Reanalysis, text edits, notes, comments and the grouping endpoints also
  call the model. Rate limits are keyed on a hash of the bearer token, so a
  refreshed token starts a new bucket.
- **Reanalysis and client disconnects.** If the client disconnects during
  `/reanalyze`, the pipeline slot is released while the analysis keeps
  running, so the concurrency limit can be exceeded. `/session-embed` does
  the same on cancellation.
- **Model calls without an HTTP timeout.** The Gemini client has no request
  timeout; `asyncio.wait_for` abandons the worker thread, which keeps the
  shared thread pool busy until the call returns.
- **Audiotool tokens.** The document client is built from exported tokens and
  refreshes them independently of the browser client. If Audiotool rotates
  refresh tokens, a long session may need to sign in again. Not yet checked
  against a live session.
- **Audiotool importer on Capture.** Switching the project quickly while one
  is still opening can import the samples of one project under the other's
  name. An error returned from Audiotool's consent screen is not shown.
- **Unbounded request fields.** Embedding and chroma vectors in `/rank`
  requests have no length limit, and tag lists have no size limit.
- **Prompt injection.** Creator text is checked and the result is logged,
  but titles are not sanitised and the grouping prompt does not wrap
  creator text in a delimited block.
- **Memory-agent MCP authentication.** One failed identity-token fetch
  disables MCP authentication for the rest of that instance's life.
- **Superseded queued uploads.** An upload that is edited, reanalysed or
  deleted while it waits for a pipeline slot still runs its analysis; its
  writes are discarded.
- **Cross-instance grouping.** The per-user grouping lock is in-process; two
  backend instances can group the same user's fragments at once.

