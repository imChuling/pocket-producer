# Verification Status

See [Library and Projects](docs/library-first.md) for the current workflow and offline checks. The [R25 release checks](docs/release-r25.md) and earlier measurements below describe archived experiments. They do not establish musician preference, intent recognition or correction accuracy in the product.

<details>
<summary>Archived experimental results from rounds 14–25</summary>

[Round twenty-five](e2e/round-twenty-five.md) protected more shared entrances
and simulated pickups. Continuous offset hits were unchanged on the primary
window and some controlled corrections regressed. See the
[protocol](e2e/round25-protocol.md) and [measurements](e2e/intent-results.json).

[Round twenty-four](e2e/round-twenty-four.md) increased recovery of deliberate
offsets and also moved more synchronized performances. Keep the checkpoint
opt-in. See the [protocol](e2e/round24-protocol.md) and
[paired measurements](e2e/phrase-results.json).

[Round twenty-three](e2e/round-twenty-three.md) distinguishes controlled shifts
from continuous waveform offsets and reports a chord ablation and contrasting
instrument preferences. See the [protocol](e2e/round23-protocol.md) and
[results](e2e/joint-results.json). This checkpoint is for local audition only.


[Round twenty-two](e2e/round-twenty-two.md) separates preserving a performance
from recovering injected errors. See the [experiment plan](e2e/round22-protocol.md)
and [paired results](e2e/preserve-results.json). The guard remains experimental
because it can miss genuine entry errors.

[Round twenty-one](e2e/round-twenty-one.md) covers hidden accompaniment
prediction, shift recovery, controlled timing changes and local preference
tests. See the [protocol amendment](e2e/round21-protocol.md) and
[results](e2e/melody-results.json). Hums are synthesized from vocal tracks.

[Round twenty](e2e/round-twenty.md) separates cross-song ranking with a withheld
backing reference, controlled placement recovery, actual audio rendering and
simulated personal choices. See [the protocol](e2e/round20-protocol.md) and
[offline results](e2e/harmonic-results.json). No participant ratings were collected.

[Round nineteen](e2e/round-nineteen.md) uses identical candidate pools for
both versions. [Results](e2e/context-results.json) distinguish frozen
checkpoints, a retrospective matched-budget diagnostic, temporal ablations,
and simulated preference checks. [Protocol amendments](e2e/round19-protocol.md)
explain the rollout limits. The bounded checkpoint is local and opt-in.

[Round eighteen](e2e/round-eighteen.md) covers older-recording retrieval,
scale and rejection checks, vocal/backing timing and future preference
validation. [Results](e2e/library-results.json) distinguish automatic hits
from manually requested comparisons. No human preferences were collected.

[Round seventeen](e2e/round-seventeen.md) records paired recall and
false-proposal checks, a separate short-loop transfer split, both failed
large-pool experiments, and the browser learning tests. See the
[aggregate results](e2e/recall-results.json).

[Round sixteen](e2e/round-sixteen.md) separates annotation proxies, cross-song
transfer, automatic routing replay and a private, offline listening exercise.
The [protocol](e2e/sketch-protocol.md) records the post-hoc routing changes.

[Round fifteen](e2e/round-fifteen.md) covers frozen model selection,
independent song splits, instrumental transfer, serving replay and
the offline end-to-end workflow. See the [protocol](e2e/part-protocol.md).

See [round fourteen](e2e/round-fourteen.md) for local encoder and browser
tests, the independent project player, a live Audiotool draft and the limitations
of the mixed-library retrieval diagnostic. The [product and literature review](docs/model-first-review.zh.md)
is separate from the submitted work.

</details>

## How to run the tests

Start with the [clean checkout commands](README.md#verify-a-clean-checkout) for the public suites. They use the runtime requirements and test tools. The additional research packages below are optional for those checks.

### Recording recovery

Run these focused checks from the repository root after the
[clean checkout setup](README.md#verify-a-clean-checkout). Activate the
backend Python environment first.

```bash
(cd frontend && ./node_modules/.bin/vitest run src/components/audio-recorder.test.tsx src/hooks/use-take-recovery.test.ts src/app/capture/page.test.tsx)
(cd backend && python -m pytest -q tests/test_capture_latency.py tests/test_api_integration.py::TestRecordingReceipts)
```

For a browser check, install Google Chrome and add `playwright` and
`mongomock` to the Python environment. The [test harness](e2e/musician_flow.py)
builds a temporary frontend, runs FastAPI on loopback and feeds a generated
tone to Chrome. It uses simulated login, storage, database and remote services.
No private recordings, model checkpoints or cloud credentials are required.

```bash
python e2e/musician_flow.py --interrupt-take
python e2e/musician_flow.py --interrupt-take --mobile
python e2e/musician_flow.py --mobile
python e2e/musician_flow.py --lost-receipt
python e2e/take_recovery_browser.py
python e2e/take_recovery_browser.py --late
python e2e/take_recovery_browser.py --mobile
python e2e/take_recovery_browser.py --mobile --late
python e2e/take_order_browser.py
python e2e/take_order_browser.py --mobile
python e2e/take_order_browser.py --confirm
python e2e/take_order_browser.py --confirm --mobile
python e2e/take_order_browser.py --restored
python e2e/take_order_browser.py --restored --mobile
```

| Scenario | Expected behavior |
|---|---|
| `--interrupt-take` on desktop or with `--mobile` | Leave Capture at 0:03. Return, reload and download a nonempty draft before any upload. Retry once. A second reload shows no draft. |
| `--mobile` alone | Stop normally and block the first upload. After reload the musician can retry the same take. |
| `--lost-receipt` alone | Allow the server to save the recording and drop the response. The client finds the saved fragment by its receipt. |

[The same-tab tests](e2e/take_recovery_browser.py) block IndexedDB and fail the
first upload before navigation or, with `--late`, after Capture reopens. The
draft must remain downloadable in the original tab. Only an explicit retry
can upload it. The test compares the downloaded bytes with the stored file
and checks playback. The synthetic recording lives in a temporary directory.
Never commit recorded audio or browser downloads.

[The draft order tests](e2e/take_order_browser.py) let the second recording
fail before the first. After a failed retry and navigation, the download
must still match the selected recording byte for byte. Cancel keeps it.
Discard removes only that recording. Neither recording reaches storage.

With `--confirm`, the upload succeeds after Capture reopens. With `--restored`,
IndexedDB becomes available on retry, and that retry succeeds after navigation.
The current view must acknowledge the save without a second submission.
Each successful save leaves one fragment, one receipt and one audio object.

The musician flow also exercises ranking, preview, insert and undo.
Mobile runs use Chrome emulation. These checks do not cover browser termination
or physical devices. Run the recovery and interruption checks separately from
[the archived browser suite](e2e/rc-browser.sh).

### Frontend production build

From a clean checkout with the frontend dependencies installed, run the same build as [CI](.github/workflows/ci.yml). Firebase needs configuration at import time. These placeholders are for compilation only. The build may download public fonts.

```bash
(
  cd frontend || exit 1
  export NEXT_TELEMETRY_DISABLED=1
  export NEXT_PUBLIC_API_URL=http://localhost:8080
  export NEXT_PUBLIC_FIREBASE_API_KEY=ci-placeholder
  export NEXT_PUBLIC_FIREBASE_AUTH_DOMAIN=ci-placeholder.firebaseapp.com
  export NEXT_PUBLIC_FIREBASE_PROJECT_ID=ci-placeholder
  export NEXT_PUBLIC_AUDIOTOOL_CLIENT_ID=ci-placeholder
  pnpm exec next build
)
```

### Additional research checks

- Python 3.11 or newer, with the backend and research dependencies from
  `backend/pyproject.toml` and the test tools:
  `python -m pip install -e "backend[research]"` in the environment above.
- Torch and torchvision must be a compatible pair, or pytest fails while
  collecting the tests.
- On a machine with restricted file permissions, point Numba at a writable
  cache, for example `NUMBA_CACHE_DIR=/tmp/pocket-numba-cache` before each
  pytest command.
- Install FFmpeg and libsndfile for upload validation and WebM tests.
- The frontend suite uses `pnpm install --frozen-lockfile` in `frontend/`.

```bash
# From the repository root
(cd backend && python -m pytest -q)
(cd backend && ruff check .)
python -m pytest -q research/tests
(cd frontend && pnpm run check)       # eslint, tsc, then Vitest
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

The [browser and live checks](e2e/README.md) cover the musician workflow
and describe how to separate service availability from audio readiness.

<details>
<summary>Regression notes and historical measurements from rounds 5–13</summary>

The [round five measurements](e2e/round-five.md) separate audio and text
startup from Gemini grouping and list the live services used for each check.
The [round six results](e2e/round-six.md) cover shared decoding, Gemini latency,
a slow list read and the final live checks. Regression tests include
`test_capture_latency.py`, `test_compact_grouping.py` and `src/lib/api.test.ts`.

The [round seven checks](e2e/round-seven.md) cover microphone receipts,
recovery after reload, startup scheduling and repeated Gemini decisions.
See also TestRecordingReceipts in backend/tests/test_api_integration.py
and the Capture tests in frontend/src/app/capture/page.test.tsx.

The [round eight measurements](e2e/round-eight.md) cover startup
contention, pitch evidence and the difference between an unknown key
and a confident estimate. See backend/tests/test_music_evidence.py
and e2e/measure_music.py for synthetic examples.

The [round nine checks](e2e/round-nine.md) cover tempo ambiguity, bounded
Gemini calls, late intent responses during playback and Memory evidence.
The offline diagnostic also tests ten click rates. See
`backend/tests/test_round_nine.py` for injected latency and rate limits.

The [round ten checks](e2e/round-ten.md) cover duplicate automatic grouping,
capture replay, cold Rules requests and the coverage tradeoff on real recordings.
See `backend/tests/test_round_ten.py`, `backend/tests/test_compact_grouping.py`
and `e2e/real_music.py`.

The [round eleven checks](e2e/round-eleven.md) cover cold uploads,
variable timing, guitar subdivisions and complementary voice/backing pairs.
The local audio diagnostics include `e2e/expressive_timing.py` and
`e2e/paired_music.py`.

The [round twelve checks](e2e/round-twelve.md) cover the handoff from
Memory to Producer, bounded Gemini requests, recorded piano performances,
first WebM validation and the live Audiotool test with local inference.
See `backend/tests/test_round_twelve.py` and `e2e/concert_timing.py`.

The [round thirteen checks](e2e/round-thirteen.md) cover voice and
accompaniment evidence on 96 training songs, Gemini output limits, fresh
process WebM timing and an Audiotool round trip. See
`backend/tests/test_round_thirteen.py`, `backend/tests/test_compact_grouping.py`,
`e2e/paired_music.py` and `e2e/first_webm.py`.

</details>

Run the additional MS-CLAP integration check from `backend/` with cached weights.

```sh
HF_HUB_OFFLINE=1 POCKET_RESEARCH_MODELS=1 python -m pytest -q tests/ranking/test_msclap_adapter.py
```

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
| Automatic grouping | Bounded Memory and Producer turns, first recording without peers, no-group decision, invented or foreign members, unrelated matches, stale edits, full workflow for complex cases | `test_compact_grouping.py` |
| Real-model smoke tests (skipped by default) | MS-CLAP audio embedding is finite, unit-norm and 1024-d. Reloaded audio and text graphs match the upstream encoder within float32 tolerance. MERT is 768-d, has no text tower, and loads no weights on import | `test_msclap_adapter.py`, `test_mert_adapter.py` |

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
| [Recording recovery](#recording-recovery) | Late audio chunks, account changes, unavailable storage, explicit retry and lost acknowledgments |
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
| Corrupt or adversarial audio | Upload tests cover corrupt bytes, a duration limit, a misleading extension and WebM without a duration header. Broader adversarial and truncated-file coverage remains open. | Decode failures are reported per file by `/session-embed`; rankers leave out candidates they cannot score, and if none can be scored the request falls back to `rules-v1`. |

## Known limitations left open

- **Regrouping.** `backend/tests/test_regroup_restore.py` and
  `e2e/test_library_projects.py` cover abstention, direct tool calls, new and
  existing targets, and saves during inference. A mix or action history
  protects existing members. Agent replies alone cannot merge projects.
  A committed move from an unprotected project can still dissolve it.
  The per-user lock is process-local. Mock transactions do not exercise
  Atlas write-conflict retries, multiple instances or crash recovery.
- **Explicit removal.** `e2e/library_project_browser.py` checks cancellation,
  retention of an unrelated mix, a note edit and confirmed dissolution on
  mobile and desktop. The API tests check ownership, stale confirmation
  and automatic reattachment. The project and its history cannot be
  restored through the UI after confirmed dissolution.

- **Daily LLM allowance.** Only `/ingest` and `/intent` count against it.
  Reanalysis, text edits, notes, comments and the grouping endpoints also
  call the model. Rate limits are keyed on a hash of the bearer token, so a
  refreshed token starts a new bucket.
- **Reanalysis and client disconnects.** If the client disconnects during
  `/reanalyze`, the pipeline slot is released while the analysis keeps
  running, so the concurrency limit can be exceeded. The session encoder
  keeps its slot until the active worker has returned.
- **Model calls without an HTTP timeout.** The Gemini client has no request
  timeout; `asyncio.wait_for` abandons the worker thread, which keeps the
  shared thread pool busy until the call returns.
- **Audiotool tokens.** The document client is built from exported tokens and
  refreshes them independently of the browser client. If Audiotool rotates
  refresh tokens, a long session may need to sign in again. Not yet checked
  against a live session.
- **Audiotool importer on Capture.** An error returned from Audiotool's
  consent screen is not shown in the importing tab.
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

