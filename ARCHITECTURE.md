# Architecture

[Library and Projects](docs/library-first.md) describes what a musician sees.
Follow a fragment through [capture](#capture-and-ingest) and
[grouping](#grouping-fragments-into-projects). An optional Audiotool session
adds [ranking](#session-ranking) and [insert and undo](#insert-undo-and-feedback).

[Data model](#data-model) · [Background jobs](#background-jobs) · [Deployment](#deployment) · [Frontend](#frontend) · [Security](#security)

<details>
<summary>Earlier experiments and configuration notes from rounds 14–25</summary>

> [Round twenty-five](e2e/round-twenty-five.md) adds per-pitch timing
> evidence, a tonic and mode prior, and a pitch-only audition. Project cue
> alignment preserves inter-note timing. The device can estimate adjustment
> ranges from explicit comparisons without changing playback.

> [Round twenty-four](e2e/round-twenty-four.md) adds an optional vocal
> phrase clock and functional harmony evidence. Audition starts as recorded.
> Timing only locks pitch and phrasing. The server rechecks every version
> before saving. Split preference histories can produce no hint.

> [Round twenty-three](e2e/round-twenty-three.md) scores pitch and entrance
> jointly for voluntary vocal auditions. A second timing check can reject an
> unsupported entrance. A learned accompaniment score reranks the pool.
> Piano and guitar version hints use separate histories on the device.


> [Round twenty-two](e2e/round-twenty-two.md) compares a vocal edit with
> keeping the original key and phrasing. The browser offers the recorded,
> guarded and more heavily edited versions for the same candidate. Confirmation
> checks the selected settings against recomputed options. Preference hints
> use opposite votes for versions of the same recordings on this device.

> [Round twenty-one](e2e/round-twenty-one.md) adds a vocal-only backing
> predictor to explicit harmony exploration. The optional monotone time map
> is shared by audition, project playback and WAV export. Automatic decisions
> stay bounded. A vote refers to the exact arrangement that was heard.

> [Round twenty](e2e/round-twenty.md) keeps automatic decisions on the bounded
> checkpoint. On request, a harmonic model compares foreign parts and a separate
> alignment model proposes an edit. Library previews, Projects and WAV rendering
> share the same local audio transform. Only confirmed mixes store the edit.

> [Round nineteen](e2e/round-nineteen.md) adds a local multi-resolution
> time model and two opt-in search policies. The bounded checkpoint keeps
> R18 abstentions and the previous maximum number of automatic results.
> The guarded research checkpoint can recover additional pairs at the cost
> of more false offers. Personalization groups explicit choices by their
> original query and discounts older comparisons. No shared weights change.

> [Round eighteen](e2e/round-eighteen.md) optionally scans the full owner's
> directory for cross-recording fits. At nine or more filtered candidates the
> local R18 checkpoint uses batched retrieval, a size-dependent cutoff and
> temporal reranking. The separate compare endpoint is listening-only.
> Optional on-device validation excludes previously heard pairs sharing
> either recording. The production configuration remains unchanged.

> [Round seventeen](e2e/round-seventeen.md) adds a local pulse model for
> 2–8 post-filter candidates. Its package keeps round sixteen for single
> and larger requests. An opt-in browser model learns from explicit
> post-audition votes within the eligible set. No vote is sent to the DAW
> or shared model. See the [protocol](e2e/recall-protocol.md).

> [Round sixteen](e2e/round-sixteen.md) adds opt-in cross-recording search
> with separate pulse and pitch scores. With model-first enabled and
> `POCKET_SKETCH_WEIGHTS` set, the Library requests `search=across`.
> An empty shortlist is valid. Only an explicit action restores the
> previous search. Confirmation checks the same mode and part filter.

> [Round fifteen](e2e/round-fifteen.md) adds an optional locally trained
> Part Match v1 checkpoint for library retrieval. Set `POCKET_PART_MATCH_WEIGHTS`
> to its absolute path in the isolated model-first experiment. Leaving it
> unset keeps the previous scoring policy. Paired projects also support
> non-destructive timing, loop, balance, saved settings and a local WAV export.

> An opt-in [model-first experiment](e2e/round-fourteen.md) supports audition
> and confirmation without a DAW. Set `POCKET_GROUPING_MODE=model_first` and
> `POCKET_ENABLE_CLAP=1` before backend startup with the Fusion artifact and
> MS-CLAP available. Use a separate test library. Restore the previous mode and
> restart to return to the workflow described below. Switching modes does not
> remove projects or retroactively analyze recordings.

</details>

File paths are relative to the repository root. Evaluation results and limitations are in
the [README](README.md#evaluation) and [MODEL_CARD.md](MODEL_CARD.md).

A few terms used throughout:

- **Fragment**: one captured idea, either an audio recording or a piece of
  text (a lyric, a note), stored with its tags and audio representations.
- **Project**: a group of fragments the system thinks belong together, such
  as parts of one song.
- **Session**: an Audiotool project that is open in the browser while the
  musician works.
- **Ranker**: a function that orders the musician's fragments by how well
  they might continue the open session.

---

## System overview

Pocket Producer runs as two deployed services that talk over HTTPS.

1. **Backend** (Google Cloud Run): a FastAPI app that stores audio in Google
   Cloud Storage (GCS) and data in MongoDB Atlas, calls Gemini, and runs two
   agents built with Google's Agent Development Kit (ADK).
2. **Frontend** (Vercel): a Next.js 16 progressive web app. Audiotool's
   Nexus SDK runs in the browser, so the open Audiotool project document
   never leaves it.

The code has two layers:

- The **capture and memory layer** (`backend/api/`, `backend/agents/`,
  `backend/skills/`, `backend/tools/`) builds the fragment library.
- The **ranking layer** (`backend/ranking/`, `/api/ranking/*`,
  `frontend/src/lib/audiotool/`) reads that library while a session is open
  and proposes fragments the musician can preview, insert, skip and undo.

---

## Capture and ingest

A recording can be saved while its analysis is still running. If a musician
cannot find a take, first check [where the audio is stored](docs/library-first.md#recover-a-recording).
For a reproducible case, see [Recording recovery](VERIFICATION.md#recording-recovery).

### Stage 1: save (synchronous)

[`POST /api/ingest`](backend/api/main.py) chooses a save path by the presence of
`take_id`. Both paths return HTTP 202 with a fragment ID on success. Only a
new fragment starts background analysis.

#### Microphone recordings

1. [AudioRecorder](frontend/src/components/audio-recorder.tsx) releases the
   microphone on navigation but still accepts the last audio chunk. A normal
   stop sends the take to the save path. A late stop after cleanup sends
   nonempty audio to local recovery only.
2. [useTakeRecovery](frontend/src/hooks/use-take-recovery.ts) assigns a UUID
   once per take. [IndexedDB](frontend/src/lib/take-store.ts) keys the file by
   account and UUID. If a write fails, an interrupted take can survive an
   in-app return to Capture in the same tab, but cannot survive a reload.
3. A normal save or **Retry save** posts the file and UUID together. The
   [receipt handler](backend/api/pipeline/receipts.py) binds the account and
   UUID to the file digest and a fragment ID. Reusing the ID with different
   bytes returns 409. Replaying a saved take returns the existing fragment.

Reopening Capture or reconnecting checks `GET /api/ingest/{take_id}`. The
browser sends no audio in that request.

| Receipt state | Meaning | Capture action |
|---|---|---|
| `saved` | The fragment exists, even if analysis is pending. | Clear the draft and show the saved fragment. |
| `deleted` | A previously saved fragment is gone. | Clear the draft so a retry cannot recreate it. |
| `saving` | A writer holds a live upload lease. | Check again up to four times at 2.5-second intervals. |
| `retry` | The upload failed or its lease expired. | Keep the draft for an explicit retry. |
| `missing` | There is no receipt, as expected for a local-only take. | Keep the draft until the musician saves or discards it. |

#### File uploads and text

Without `take_id`, the endpoint uses `_persist_fragment` and skips the
microphone receipt protocol. [Text sanitization](backend/api/deps.py) strips
control characters and reserved tags, limits text to 4,000 characters and
flags possible prompt injection.

Both audio paths [validate the file](backend/api/pipeline/validation.py)
before uploading to Cloud Storage. The limits are 10 MiB and five minutes.
The browser recorder has a separate one-minute limit. Successful new saves
consume the [daily allowance](#rate-limits-and-quotas) and insert a fragment
with `status: "processing"`.

#### Waiting for analysis

Background work waits up to 15 minutes for a pipeline slot
(`MAX_CONCURRENT_PIPELINES`, default 2). If processing is still unfinished
after 20 minutes, the [list endpoint](backend/api/routes/fragments.py)
flags the fragment as [stalled](backend/api/analysis_status.py) so the card
can offer reanalysis. `/api/fix-stuck` can persist the error state.

### Stage 2: tagging and encoding (background)

`process_fragment_background` in `backend/api/pipeline/processing.py`:

1. **Audio encoding for ranking** starts first, when `POCKET_ENABLE_CLAP=1`
   (`backend/ranking/ingest.py`). The audio is resampled to 44.1 kHz mono
   and hashed, and three records are stored under `representations`: an
   MS-CLAP audio embedding (`audio_semantic`), a 12-bin chroma profile
   (`chroma`, the energy in each of the 12 pitch classes) and beat frames
   (`beat_frames`). Work is skipped when the stored records already match
   the input hash and model revision. Because this runs before Gemini, a
   tagging failure never leaves a fragment unrankable.
   `backend/scripts/backfill_representations.py` encodes older fragments.
2. **Audio features** (librosa, `backend/tools/audio_features.py`): BPM, an
   estimated key (pitch class) and mode (major or minor, by correlating the
   mean chroma with major and natural-minor scale templates), energy curve,
   brightness (spectral centroid), onset density, pitch range, duration,
   rhythm complexity, spectral flatness, and dynamic range (90th over 10th
   percentile RMS).
3. **Gemini tagging** (`backend/api/pipeline/tagging.py`). Audio fragments
   are sent by GCS URI to `gemini-3-flash-preview`, which listens to the
   audio directly; text fragments use `gemini-3.1-flash-lite`. Both are set
   by `TAGGING_MODEL_AUDIO` and `TAGGING_MODEL`. The system instruction
   carries the `music-tagging` skill ([SKILLS.md](SKILLS.md#music-tagging)).
   The call returns structured JSON: title, emotions, themes, tags, structure hint,
   style, potential, key, BPM, a suggestion, and, for audio, a short
   transcript of any sung or spoken words.
4. **Text embedding**: Voyage AI `voyage-3` produces a 1,024-dimension
   vector from the text (in parallel with tagging) or, for audio, from the
   transcript or the generated tags.

If Gemini fails, tags are built from the librosa features. The stored key
is Gemini's when it gives one, otherwise librosa's; the stored BPM is
librosa's when it measured one. The fragment is then saved with
`status: "ready"`.

### Stage 3: grouping (background)

Once the text embedding exists, the grouping pipeline below decides whether
the fragment joins a project, starts one, or stays ungrouped.

---

## Grouping fragments into projects

### The agent pipeline

Two ADK agents run on Gemini (`gemini-3-flash-preview` by default, set by
`PRODUCER_MODEL` and `MEMORY_MODEL`). The skills each agent loads are listed
in [SKILLS.md](SKILLS.md).

```
Producer Agent (root, decides and writes)
  └─ calls Memory Agent as a tool (reads only)
       ├─ get_fragment_context(fragment_id)
       ├─ vector_search_fragment_neighbors(fragment_id)
       ├─ get_project_context(project_id)
       └─ returns neighbor relationships and a recommendation
  ├─ create_project_from_fragments() or attach_fragment_to_project()
  ├─ generate_project_title()
  ├─ generate_next_action()
  └─ refresh_project_score()
```

`backend/agents/_runner.py` owns the ADK `Runner` with an
`InMemorySessionService`. Before the run it builds the prompt from the
fragment's title, text, creator notes, timestamped comments, tags, emotions,
themes, key and BPM, plus a hint for the user's match mode (strict,
balanced or loose).

A `no_group` reply leaves an unassigned fragment available for later
consideration. It does not undo a tool write or remove an existing member
(see [Regrouping](#regrouping-and-reanalysis)).

### Producer Agent (`backend/agents/producer.py`)

The Producer calls the Memory Agent as an ADK `AgentTool`, so the
analysis comes back as a tool result and the Producer always emits the
final decision. (Wired as a sub-agent, Memory would take over the session
and the Producer's decision would never be returned.)

- **Write tools**:
  - `create_project_from_fragments(title, fragment_ids, connection_reason, connection_types)`
  - `attach_fragment_to_project(fragment_id, project_id, connection_reason, connection_types)`
  - `refresh_project_score(project_id, next_action)`: computes the Rescue
    Score in Python and stores score, breakdown, sections and next action.
  - `generate_project_title(fragment_ids, connection_types)`: a Gemini call.
  - `generate_next_action(project_id)`: a Gemini call for a concrete,
    musical next step.

Output, returned as JSON:

```json
{
  "decision": "join_project | new_project | no_group | needs_user_confirmation | bridge_projects",
  "project_id": "string or null",
  "match_id": "best matching fragment ID or null",
  "reasoning": "1-2 concrete sentences for the user",
  "narrative": "2-4 sentence first-person note to the creator",
  "connection_types": ["same_song_candidate", "..."],
  "next_action": {"action": "...", "estimated_time": "20 min"}
}
```

The fallback in `backend/api/pipeline/grouping.py` can create a project
or join one. It returns without writing for `needs_user_confirmation`
and `bridge_projects`. Neither reply opens a confirmation prompt or
merges projects. A tool call that already committed remains in effect.

### Memory Agent (`backend/agents/memory.py`)

- **Read tools**:
  - `get_fragment_context(fragment_id)`: fragment metadata without the
    embedding.
  - `vector_search_fragment_neighbors(fragment_id, limit=6)`: MongoDB
    `$vectorSearch` on the text embedding, filtered to the user, 100
    candidates, between 2 and 10 results. Neighbors below the similarity
    threshold are dropped: `SIMILARITY_THRESHOLD` (0.55 by default) or the
    floor set by the user's match mode (0.70, 0.55 or 0.45). Each neighbor
    is enriched with pairwise signals computed in code (tag overlap,
    feature proximity, structure complement, time between captures).
    The search goes through the MongoDB MCP server when `MCP_SERVER_URL`
    is set and falls back to pymongo if that fails. MCP (Model Context
    Protocol) is a standard way for a model to call external tools.
  - `get_project_context(project_id)`: a project and its member fragments,
    without embeddings.
  - `mongo_mcp_find` (when `MCP_SERVER_URL` is set and
    `ENABLE_MCP_MEMORY_TOOLS` is not `0`): a read-only `find` through the
    MCP server (scoping rules under [User isolation](#user-isolation)).

Output:

```json
{
  "analysis": [
    {
      "neighbor_id": "...",
      "neighbor_title": "...",
      "similarity_score": 0.82,
      "relationship": "same_song_candidate | related_theme | similar_emotion | unrelated",
      "signals": {"emotional_alignment": "...", "thematic_alignment": "...",
                  "musical_compatibility": "...", "temporal_pattern": "..."},
      "evidence": "specific reasons",
      "project_id": "... or null",
      "project_title": "... or null"
    }
  ],
  "recommendation": {
    "action": "join_project | new_project | no_group | needs_user_confirmation",
    "target_project_id": "... or null",
    "group_with_ids": ["fragment IDs"],
    "connection_types": ["same_song_candidate", "..."],
    "reasoning": "1-2 concrete sentences"
  }
}
```

The four relationship types and the evidence each needs are defined in the
[`relationship-rules` skill](SKILLS.md#relationship-rules).

### Who decides grouping

Projects are formed on emotional and thematic kinship, as judged by the
language model from tags, text, and the creator's notes and comments. The
fusion score (defined below) is shown to the model as one sound-similarity
cue among several; it is not the final decision-maker in the deployed
configuration.

`POCKET_GROUPING_MODE` selects the mode. The default when unset is `llm`;
the deployment configuration (`backend/deploy/cloudrun.env.yaml`) sets
`hybrid`.

| Stage | `llm` (default when unset) | `fusion` | `hybrid` (deployed) |
|---|---|---|---|
| Candidates considered | Voyage text-vector neighbors at or above the similarity threshold | Up to 500 of the user's most recent fragments with an MS-CLAP audio vector | Voyage neighbors as in `llm`, plus the highest fusion scores over up to 500 recent fragments |
| Creator note | Read by the agents as one input among others | Read only for an explicit instruction: "stands alone" is followed in code (no group); naming a place hands the fragment to the agent path | The prompt gives explicit notes priority. Membership changes still require a valid placement |
| Grouping decision | Memory and Producer agents | Code: `decide_grouping` in `backend/ranking/grouping.py`, fusion score against a fixed threshold | Memory and Producer agents, shown each neighbor's fusion score ("no score" without an audio vector) and what `decide_grouping` would choose |
| Fragments without an audio vector | Agent path | Agent path, recorded as `llm_fallback` (the pipeline first waits up to 90 s for the upload's audio encoding) | Agent path, shown "no score" |
| Narrative, project title, next action | Gemini | Gemini, given the decision; nothing it returns is read as a decision | Gemini; asked to name in the narrative any connection it groups on that the tags do not capture |

**The fusion score between two fragments** applies the deployed
`fusion-5sig-v1` weights ([MODEL_CARD.md](MODEL_CARD.md#rankers)) to five
signals: their MS-CLAP cosine (filling both the mean and max terms), tempo match averaged
over both directions, exact key match (compact keys such as `Em` are read as
`e minor`), and tag Jaccard overlap. In `fusion` mode a project's score is
the mean of the new fragment's scores against its members (average linkage).
The best project or ungrouped fragment wins if it reaches 15.31; an
ungrouped winner starts a new project with every ungrouped fragment at or
above the threshold. Otherwise the fragment stays ungrouped.

**In `hybrid` mode** the agents are told what the score means: how alike
two recordings sound, and nothing about emotion, theme or meaning. They are
given the threshold's held-out precision and recall in plain words. They are
also told that a score at or above the threshold is one supporting link and
never enough to group on its own, and that a low score is no argument
against grouping.
Whether a part fits an open DAW session (tempo, harmony, rhythm lining up)
is a separate question, answered by the session rankers.

How the threshold was chosen and how it performs on held-out packs is in
[MODEL_CARD.md](MODEL_CARD.md#grouping).

**What is recorded.** Each fragment stores `grouping_decided_by` and
`grouping_decision`. In `fusion` mode the value is `fusion`, `creator_note`
or `llm_fallback`, with score, threshold and number of fragments scored. In
`hybrid` mode it is `llm_with_fusion`, with the scores shown, what
`decide_grouping` would have chosen, the final grouping, and whether the two
agree. The agreement rate measures how often the agents' choice matches the
fusion rule; it is computed and never enforced. `llm` mode records nothing
extra. The `/api/fragments/{id}/group-with-agent` debug endpoint always runs
the plain agent path.

### The user's edits as prompt context

With `POCKET_EDIT_CONTEXT=1` (default `0`; the deployment sets `1`), the
Gemini calls that write tags (`backend/api/pipeline/tagging.py`), project
titles and next actions (`backend/agents/producer.py`) and the grouping
prompt (`backend/agents/_runner.py`) receive a delimited block that
summarizes the user's own edits. The block is compiled in code by
`backend/tools/edit_context.py` from:

- tags, emotions and styles the user added to or removed from generated
  ones, with counts;
- fragment titles the user replaced (most recent five);
- next-action suggestions the user completed or skipped (most recent five).

Each call sees only the relevant part. The block is marked as data, angle
brackets inside it are escaped so typed text cannot close it, and explicit
creator notes still take precedence. A user with no recorded edits gets
exactly the prompts they would get with the flag off.

The routes record these edits whatever the flag: the tags route stores what
was added and removed (`tag_edits`, last 20 per fragment), the title route
stores the replaced title (`title_history`, last 10), and skipping a next
action stores it (`skipped_actions`, last 20 per project). The edit summary does
not include explicit removals from a project.

This is prompt conditioning only. Model weights stay fixed, no ranking
weight changes, and the behavioral guardrail described under
[Feedback](#feedback) does not apply to it.

### Creator notes and comments

A fragment can carry `notes` (free-text intent such as "this is the chorus
for my rain song") and timestamped `comments` (up to 50). The agents are
told to weigh both heavily, with later comments reflecting the creator's
current thinking.

### Regrouping and reanalysis

Saving a nonempty note or comment, or editing text, can trigger grouping
again. Projects with a saved mix, completed actions or skipped actions keep
their existing members. A new fragment can still join. Both create and
attach check the previous project inside the membership transaction, even
when a tool selects a neighbour or the musician saves during inference.

For an unprotected project, only the edited fragment's link fields are
temporarily cleared. The project retains its ordered member list. A timeout,
cancellation, unusable decision or agent abstention restores the link if
no move committed. A successful move can dissolve a project left with fewer
than two members. In Fusion mode only, an explicit standalone instruction
can also separate a take from an unprotected project. An abrupt process
exit can interrupt temporary link repair.

**Remove from project** is the explicit control on ordinary project cards.
The client reads the current project and confirms the consequences before
`POST /api/projects/{id}/remove-fragment`. The transaction checks ownership,
membership and a snapshot token covering the mix and action history. A stale
confirmation cannot discard newer work. Removing a member clears a mix only
if it used that member. With fewer than two members left, the project and
its history are deleted. All fragments and their notes remain in the Library.
Automatic grouping respects the excluded project on a removed fragment or
the separated pair if the project dissolved. Audiotool mirrors use their
own insertion and undo routes.

`POST /api/fragments/{id}/reanalyze` (the refresh button) re-runs tagging
and embedding, then grouping, and streams progress as newline-delimited
JSON with a heartbeat every 10 s. For a text fragment whose text the creator
edited, it takes the text-edit path above. Otherwise the same regrouping
rules apply unless tagging fell back to the librosa tags. In that case the
fragment keeps its project. A retry skips regrouping if the preceding run
already placed the fragment in a different project. A newly ingested
fragment that a parallel run already grouped keeps its project.

`POST /api/reprocess-projects` runs grouping for every ready, ungrouped
fragment that has an embedding. `POST /api/reset-projects` deletes the
grouped projects and unlinks their fragments; Audiotool session mirrors stay.

### Rescue Score

The Rescue Score is a 0 to 100 heuristic for which project to pick up next.
It is not a probability and has not been calibrated against whether
projects get finished, so a score of 78 does not mean a 78% chance. It is
computed in Python (`backend/tools/rescue_score.py`) without LLM calls.

| Component | Max | What it measures |
|---|---|---|
| Richness | 30 | `fragment_count × 4 + total_text_length / 100`, capped at 30 |
| Structure completeness | 30 | Verse (+10), chorus (+10), hook (+5), bridge (+5) candidates present; a `near_complete_demo` gives 30 |
| Emotional coherence | 20 | Share of the most common emotion: ≥ 0.6 gives 20, ≥ 0.4 gives 15, ≥ 0.25 gives 10, otherwise 5 (10 when no emotions are tagged) |
| Freshness | 20 | Days since the most recent fragment activity: ≤ 3 gives 20, ≤ 14 gives 15, ≤ 30 gives 10, ≤ 90 gives 5, otherwise 0 |

| Score | Tier | Meaning |
|---|---|---|
| 70 to 100 | `high` | Good candidate for a finishing session |
| 40 to 69 | `medium` | Needs focused work to move forward |
| 0 to 39 | `low` | Sparse or dormant; expand or archive |
| n/a | `new` | Single-fragment project, not yet scored |

How the Producer explains a score is set by the
[`rescue-scoring` skill](SKILLS.md#rescue-scoring).

---

## Session ranking

The only LLM call in this layer is the optional intent parser (step 3
below), which runs outside the rank request.

### Request flow

1. **Session fingerprint** (`frontend/src/lib/audiotool/session-fingerprint.ts`).
   The browser reads the Nexus document: tempo from the `config` entity's
   `tempoBpm`, the set of track kinds present (audio, note, pattern,
   automation), up to 20 recent entity IDs, and the musician's typed intent
   (at most 240 characters). Audiotool documents carry no key signature, so
   `key` starts as `null` and is never estimated from audio; it is set only
   when the typed intent states a key. The SDK version used (Nexus 0.0.17)
   exposes no playhead either, so `playhead_seconds` is always 0 and inserts
   land at the start of the timeline.
2. **Session audio** (optional, `frontend/src/lib/audiotool/session-audio.ts`).
   Skipped for rankers that never read it (`rules-v1`, `recency-v1`,
   `text-only-v1`, `audio-cosine-v1`; see `needsSessionAudio`). Otherwise up
   to 8 unique samples used by audio regions are downloaded with
   `samples.download()` and posted, with the project tempo and each region's
   position, to `POST /api/ranking/session-embed`. That endpoint returns one
   MS-CLAP vector and one 12-bin chroma profile per sample, plus beat data
   for the session's first 10 s on the project's own beat grid. These become
   `region_audio_embeddings`, `region_chroma_vectors` and `session_beats` on
   the fingerprint. The endpoint answers 503 unless `POCKET_ENABLE_CLAP=1`;
   the client then ranks without audio and says why next to the model
   selector.
3. **Intent parsing** (optional, `POST /api/ranking/intent`). One Gemini
   call turns free text ("darker, more cinematic") into a `ParsedIntent`:
   tags, roles, BPM and key. It runs 800 ms after the musician stops typing;
   the result appears as removable chips, and only the chips left standing
   are sent back. On the rank path, `apply_parsed_intent`
   (`backend/ranking/intent.py`) is a pure function: live session values
   always win, and parsed values only fill blanks and add intent words.
4. **Rank** (`POST /api/ranking/rank`, `backend/api/routes/ranking.py`).
   Candidates arrive as IDs plus metadata, and the client sends no candidate
   vectors. `attach_audio_embeddings` (`backend/ranking/enrichment.py`) looks
   up each candidate's audio, chroma, beat-frame and text vectors in the
   database, scoped to the signed-in user. The selected ranker runs on its
   own two-thread pool with a 2 s budget. A missing or unhealthy ranker, a
   timeout, or an exception all fall back to `rules-v1` with `fallback_used: true`,
   which the UI shows. The served list is written to `ranking_requests`
   (IDs, ranking metadata and per-candidate signal values; no intent text
   and no embeddings) so later feedback has a denominator.
5. **Response**: `request_id`, the `model_id` actually served,
   `fallback_used`, and the ranked candidates. Each candidate has a score
   and evidence items (`code`, a readable `label`, a numeric
   `contribution`). Evidence comes from the ranker's own features; none of
   it is generated text.

### Rankers

Rankers are registered in `backend/ranking/service.py`
(`default_service`); `backend/ranking/registry.py` defines the interface.
Each ranker implements `healthy()` and `rank(request)`. `rules-v1` is
always registered and is the default. A ranker whose inputs are missing
raises an error, which triggers the same fallback, so no ranker scores on
partial signals. Candidates a ranker cannot score are left out of its list.
MS-CLAP is one shared instance per process
(`backend/ranking/adapters/shared.py`) with serialized inference, warmed in
the background at startup together with the role probe.

With `POCKET_ENABLE_CLAP=1` and the fusion weights present, the first nine
rankers in the table are registered.

| Model id | Needs |
|---|---|
| `rules-v1` | metadata only |
| `recency-v1` | creation time |
| `text-only-v1` | Voyage text vectors |
| `mean-session-v1` | session audio |
| `harmonic-fit-v1` | session and candidate chroma |
| `beat-fit-v1` | project tempo, region positions, candidate beat frames |
| `audio-cosine-v1` | `POCKET_ENABLE_CLAP=1` |
| `role-gap-v1` | `POCKET_ENABLE_CLAP=1`, session audio |
| `fusion-5sig-v1` | session audio, `backend/artifacts/fusion-deploy/weights.json` |
| `linear-v1`, `deepsets-v1`, `pocketrank-context-v1` | `POCKET_LADDER_DIR` checkpoints; not registered in the deployment |

What each ranker computes, its weights and how they were trained are in
[MODEL_CARD.md](MODEL_CARD.md#rankers).

Evidence codes are a closed set on `RankEvidence`
(`backend/ranking/schemas.py`): `tempo_match`, `key_match`, `track_gap`,
`intent_match`, `novelty`, `recency`, `model_signal`, `role_gap_fill`,
`harmonic_fit`, `timbral_match`, `tag_overlap`, `beat_harmony`,
`beat_rhythm`.

### Representation contract (`backend/ranking/representations.py`)

Every stored vector carries its lineage. A `RepresentationRecord` holds
`modality` (`text`, `audio_semantic`, `audio_music`), `model_id`,
`revision` (for MS-CLAP, the SHA-256 of the weights file, or the `msclap`
package version when the file cannot be found), `dims`, `input_sha256`, `sample_rate`, `window_policy`, `pooling`,
`created_at` and `license`. `dims` must match the vector length and every
value must be finite. Different models never share a field. The older
top-level `embedding` field is registered as what it is: a `voyage-3` text
embedding, whatever the fragment's media type.

---

## Insert, undo and feedback

### Insert and undo (`frontend/src/lib/audiotool/insert-fragment.ts`)

The fragment's audio is uploaded as an Audiotool sample, and the code waits
until the server acknowledges the bytes. Only then is the document changed,
in a single `document.modify` transaction. A failed upload therefore
never leaves a broken sample in the musician's project. The transaction
returns an `InsertReceipt` listing the new region and every entity it
created.

Undo removes the inserted region. It then checks whether anything else in
the document now points at the track, sample or routing it created. If the
musician has duplicated the region, those stay so the copy keeps playing;
otherwise they are removed too.

Each insert is also mirrored in the Projects view: the backend keeps one
project per Audiotool session (`POST /api/projects/audiotool-session` and
`/unlink`), titled "Audiotool: <project name>", with one placement per
inserted region. A fragment stays listed while any of its placements
remains. Older mirrors that recorded only fragment IDs keep one legacy
placement per fragment. The fragment document itself is not changed.

### Feedback

Feedback events (`preview`, `accept`, `reject`, `insert`, `undo`) carry the
`request_id`, `fragment_id`, `rank_position` and `model_id` of the served
list and are written to `ranking_feedback`, marked with whether the
`request_id` matches a logged exposure. Insert and undo also carry the
region ID from the receipt as `insertion_id`. The client queues events
locally (at most 200) and retries with backoff, so a flaky connection never
blocks editing (`frontend/src/lib/ranking-api.ts`).

`user_id` comes only from the verified Firebase token. Audiotool OAuth
tokens stay inside the Nexus client in the browser and are never sent to
the backend.

The deployed rankers do not change in response to feedback. Refitting the
fusion weights from logged decisions is an offline prototype, gated by the
behavioral guardrail (`research/compat_tests/guardrail.py`); see
[research/README.md](research/README.md#feedback-training).

### Project import (`frontend/src/lib/audiotool/import-project.ts`)

Up to 8 unique samples used by audio regions in the open project are
downloaded with `samples.download()` and posted to the ordinary
`/api/ingest` route, each with a note starting "Imported from Audiotool"
that names the source project, so material from old projects becomes
rankable in new sessions.

---

## Data model

The database is `pocketproducer` on MongoDB Atlas. The main collections
follow; examples are abridged.

### capture_receipts

One document per microphone take uses `user_id:take_id` as its MongoDB key.
It stores a digest, fragment ID, storage path and a 90-second upload lease.
The lease owner identifies the upload attempt. The user ID identifies the
musician. The [receipt states](#microphone-recordings) are derived from this
document and the corresponding fragment.

### fragments

```json
{
  "_id": "ObjectId",
  "user_id": "string",
  "type": "audio | text",
  "title": "string | null",
  "text": "string | null",
  "raw_text": "string | null (transcript for audio)",
  "audio_url": "gs://... | null",
  "upload": { "size_bytes": 102400, "duration_sec": 8.4 },
  "audio_features": {
    "bpm": 72.0,
    "estimated_key": "A",
    "estimated_mode": "minor",
    "duration_sec": 8.4,
    "pitch_range": [220.0, 440.0],
    "energy_mean": 0.042,
    "energy_curve": [0.03, 0.05, 0.06, 0.04],
    "brightness": 2100.5,
    "onset_density": 3.2,
    "rhythm_complexity": 0.0832,
    "spectral_flatness": 0.0241,
    "dynamic_range": 3.15
  },
  "tags": ["melody", "lyric", "hook idea"],
  "emotions": ["melancholy", "acceptance"],
  "themes": ["self-identity", "mental-health"],
  "structure_hint": "hook_candidate",
  "style": ["singer-songwriter"],
  "potential": "high",
  "key": "Am",
  "bpm": 72,
  "suggestion": "Record a cappella over the piano motif",
  "embedding": [0.012, -0.038, "... (1024 dims, voyage-3 text)"],
  "representations": {
    "audio_semantic": { "model_id": "...", "revision": "...", "vector": ["..."] },
    "chroma": { "revision": "chroma-cqt-mean-v1", "vector": ["12 values"] },
    "beat_frames": { "revision": "...", "...": "..." }
  },
  "project_id": "string | null",
  "project_title": "string | null",
  "connection_reason": "string | null",
  "connection_types": ["same_song_candidate"],
  "agent_narrative": "string | null (the Producer's note to the creator)",
  "grouping_decided_by": "fusion | creator_note | llm_fallback | llm_with_fusion",
  "grouping_decision": { "...": "..." },
  "notes": "string | null (the creator's own context)",
  "comments": [{"id": "hex", "text": "...", "created_at": "ISODate"}],
  "prompt_injection_flag": false,
  "status": "processing | ready | error",
  "pipeline_step": "string (progress shown on the card)",
  "analysis_started_at": "ISODate",
  "user_edited_fields": ["emotions"],
  "tag_edits": [{"...": "..."}],
  "title_history": [{"from": "...", "to": "...", "at": "ISODate"}],
  "edit_history": [{"id": "uuid", "text": "old text", "edited_at": "ISODate"}],
  "created_at": "ISODate"
}
```

`audio_features.estimated_key` is a pitch class (`"A"`) and
`estimated_mode` is `"major"` or `"minor"`; the top-level `key` uses the
compact form (`"Am"`).

### projects

```json
{
  "_id": "ObjectId",
  "user_id": "string",
  "title": "Rain Song",
  "fragment_ids": ["frag_001", "frag_042"],
  "connection_reasons": ["Shared melancholy imagery about rain"],
  "connection_types": ["same_song_candidate", "similar_emotion"],
  "sections": ["verse", "hook"],
  "rescue_score": 78,
  "score_breakdown": {
    "richness": 26,
    "structure_completeness": 20,
    "emotional_coherence": 15,
    "freshness": 17
  },
  "next_action": {
    "action": "Record vocals over the piano motif in Am at 72 BPM",
    "estimated_time": "20 min"
  },
  "completed_actions": [{"action": "...", "note": "...", "completed_at": "ISODate"}],
  "skipped_actions": [{"...": "..."}],
  "last_activity_at": "ISODate",
  "created_at": "ISODate"
}
```

Projects that mirror an Audiotool session also carry `audiotool_project_id`
and `audiotool_insertions` (one `{fragment_id, insertion_id}` per placement).

### user_dna

Written by the DNA Insights job:

```json
{
  "user_id": "string",
  "total_fragments": 47,
  "total_projects": 8,
  "emotions": {"melancholy": 12, "hope": 8, "anger": 5},
  "themes": {"self-identity": 7, "love": 6},
  "hourly_distribution": {"8": 5, "22": 12, "23": 8},
  "dominant_emotion": "melancholy",
  "top_styles": [{"_id": "indie-folk", "count": 9}],
  "structure_distribution": [{"_id": "verse_candidate", "count": 14}],
  "emotion_timeline": [{"week": "2026-W30", "emotions": {"...": 1}}],
  "peak_hours": "22:00 - 0:00",
  "updated_at": "ISODate"
}
```

### notifications

Written by the Resurrect job and the on-demand scan:

```json
{
  "user_id": "string",
  "type": "resurrect",
  "new_fragment_id": "string",
  "sleeping_project_id": "string",
  "similarity_score": 0.87,
  "read": false,
  "created_at": "ISODate"
}
```

The on-demand scan also stores titles and a message for display.

### Ranking and usage collections

- `ranking_requests`: one document per served list (see
  [Request flow](#request-flow)).
- `ranking_feedback`: one document per feedback event.
- `usage_quota`: per-user, per-day counters for LLM-backed actions.
- `user_settings`: match mode and similarity threshold.

### Vector search index

`$vectorSearch` queries use an Atlas Vector Search index named
`fragment_vector_index`. It is created in Atlas and not stored in this
repository; the expected definition is:

```json
{
  "fields": [
    { "type": "vector", "path": "embedding", "numDimensions": 1024, "similarity": "cosine" },
    { "type": "filter", "path": "user_id" }
  ]
}
```

---

## Background jobs

Both jobs run through authenticated `POST` endpoints (`/api/jobs/dna`,
`/api/jobs/resurrect` in `backend/api/routes/admin.py`). A caller such as
Cloud Scheduler authenticates with a shared secret (`JOB_TRIGGER_SECRET`)
or a Google OIDC token from the service account named in `JOB_INVOKER_SA`
for the audience `SERVICE_URL`. The scheduler setup is not part of this
repository.

### DNA Insights (`backend/jobs/dna_insights.py`)

MongoDB aggregation pipelines with no LLM calls compute the `user_dna`
fields shown above (themes and styles capped at the top 10) and upsert them
for each user. Besides the job endpoint,
a debounced per-user update (2 s) runs after ingest, reanalysis, regrouping
and `reprocess-projects`.

### Resurrect (`backend/jobs/resurrect.py`)

Looks for sleeping projects (no activity for more than 30 days) that contain
fragments close to a fragment created in the last 30 days (vector-search
score ≥ 0.85), and writes a `resurrect` notification for each new match.
`POST /api/resurrect-scan` runs a per-user version on demand for the newest
fragment (score ≥ 0.75).

---

## Deployment

### Backend (Cloud Run)

`backend/deploy/deploy.sh` builds and deploys the service (4 GiB memory,
2 CPUs); `backend/deploy/cloudrun.env.yaml` holds the non-secret
environment. Secrets come from Secret Manager.

The Docker image (`backend/Dockerfile`) contains the FastAPI app, the
skills, the fusion weights, CPU-only PyTorch with the MS-CLAP weights baked
in, `libsndfile1` and `ffmpeg` for audio decoding, and Node.js 20 with
`mongodb-mcp-server` 1.10.0. `backend/start.sh` starts that MCP server on
port 8081, waits for it, then starts uvicorn on `$PORT`. The deployed
configuration points `MCP_SERVER_URL` at a separate MongoDB MCP service
running the same pinned version.

Main environment variables (full list with comments in
`backend/.env.example`):

| Variable | Purpose |
|---|---|
| `MONGODB_CONNECTION_STRING` | Atlas connection string (secret) |
| `GOOGLE_CLOUD_PROJECT`, `GOOGLE_CLOUD_LOCATION=global`, `GOOGLE_GENAI_USE_VERTEXAI` | Gemini through Vertex AI; Gemini 3 models are served from the global endpoint |
| `VOYAGE_API_KEY` | Voyage AI text embeddings (secret) |
| `GCS_BUCKET` | Cloud Storage bucket for audio |
| `FIREBASE_CREDENTIALS_PATH` | Local development only; Cloud Run uses default credentials |
| `TAGGING_MODEL`, `TAGGING_MODEL_AUDIO`, `PRODUCER_MODEL`, `MEMORY_MODEL`, `INTENT_MODEL` | Gemini model overrides |
| `MCP_SERVER_URL`, `ENABLE_MCP_MEMORY_TOOLS` | MongoDB MCP endpoint and the Memory Agent's MCP read tool |
| `SIMILARITY_THRESHOLD` | Default text-similarity floor for neighbors |
| `MAX_CONCURRENT_PIPELINES` | Background pipeline slots |
| `POCKET_ENABLE_CLAP` | `1` loads MS-CLAP and enables the audio rankers and `/session-embed` |
| `POCKET_FUSION_WEIGHTS` | Path to the fusion weights (default `artifacts/fusion-deploy/weights.json`) |
| `POCKET_GROUPING_MODE` | `llm`, `fusion` or `hybrid` |
| `POCKET_EDIT_CONTEXT` | Edit summary in prompts |
| `POCKET_DAILY_LLM_QUOTA` | Per-user daily LLM allowance (default 30; deployment 200) |
| `POCKET_LADDER_DIR` | Research model checkpoints; unset in production |
| `JOB_TRIGGER_SECRET`, `SERVICE_URL`, `JOB_INVOKER_SA` | Job endpoint authentication |
| `AUDIO_SERVICE_URL` | Optional separate service for librosa feature extraction |
| `CORS_ORIGINS` | Allowed frontend origins |

### Frontend (Vercel)

A standard Next.js deployment. Environment (see `frontend/.env.example`):

- `NEXT_PUBLIC_API_URL`: backend URL
- `NEXT_PUBLIC_FIREBASE_API_KEY`, `NEXT_PUBLIC_FIREBASE_AUTH_DOMAIN`,
  `NEXT_PUBLIC_FIREBASE_PROJECT_ID`: Firebase config
- `NEXT_PUBLIC_AUDIOTOOL_CLIENT_ID`: the Audiotool OAuth client

### Local development (Docker Compose)

`docker-compose.yml` runs three services: `mongodb` (MongoDB 7 with a
persistent volume), `mongodb-mcp` (the MCP server over HTTP, exposed on
port 8081), and `backend` (the FastAPI app with MCP tools enabled, exposed on
port 8080). The frontend runs separately with `pnpm dev`.

---

## Frontend

### Pages

| Route | Purpose |
|---|---|
| `/` | Landing page; signed-in users go to `/capture` |
| `/capture` | Audio recorder, text input, file dropzone, Audiotool import, match-mode selector, fragment feed |
| `/audiotool` | Session flow: connect, session summary, suggestions, preview, insert, undo |
| `/projects` | Project list sorted by Rescue Score |
| `/projects/[id]` | Project detail with member fragments and next action |
| `/dna` | Creative DNA: fragment network, style bubbles, emotion radar, theme bar, hourly heatmap |
| `/login` | Firebase Google sign-in |
| `/privacy` | Privacy notice |

### Key components (`frontend/src/components/`)

- `AudioRecorder`: in-browser recording with the MediaRecorder API.
- `FileDropzone`: drag-and-drop upload (react-dropzone).
- `FragmentCard` (`fragment-card/`): tags, emotions, connection info,
  audio player, tag, notes and comments editors, and a reanalyze button
  shown on hover.
- `AudiotoolImporter`: the project import button.
- `audiotool/ConnectionPanel`, `SessionSummary`, `ContinuationPanel`,
  `CandidateCard`: the `/audiotool` page.
- `RescueScore`, `ProjectIntelligence`: project score breakdown and
  summary.
- `EmotionRadar`, `ThemeBar`, `HourlyHeatmap`, `StyleBubbles`,
  `FragmentNetwork`: the `/dna` charts (the network is drawn on a canvas).
- `MatchModeSelector`, `TopNav` (with notifications), `GuidedTour`,
  `BackendStatus`, `ServiceWorkerRegister` (PWA setup).

### State and API clients

- `hooks/use-auth.ts`: Firebase auth state.
- `hooks/use-fragments.ts`: fragment list, polled while any fragment is
  still processing.
- `hooks/use-projects.ts`: project list and detail.
- `hooks/use-notifications.ts`: notifications and unread count.
- `hooks/use-audiotool.ts`: Nexus client lifecycle (OAuth, opening and
  closing a document).
- `lib/api.ts`: API client that attaches the auth token.
- `lib/ranking-api.ts`: `/api/ranking` client.

### Design

Fonts are Cormorant (display), Inter (body) and IBM Plex Mono (data),
loaded with `next/font`. The palette is light with warm neutrals, the
landing page has a film-grain texture, and transitions use the Motion
library. The layout is mobile-first.

---

## Security

### Authentication

- Firebase Auth issues ID tokens in the browser; the backend verifies them
  with `firebase_admin.auth.verify_id_token()` (`backend/api/auth.py`).
- Every endpoint that touches user data requires a valid token. `/health`
  and `/ready` are public; the job endpoints use their own secret or OIDC
  check.
- `DELETE /api/account` deletes the user's fragments and their audio in
  GCS, projects, DNA, settings, notifications, ranking logs and usage
  counters.

### User isolation

- Every MongoDB query filters on `user_id`.
- Agent tools get the user and database through `ContextVar` bindings, so
  no user ID appears in agent prompts.
- The Memory Agent's MCP tool writes `user_id` into the filter after the
  model's own filter, so a filter naming another user is overridden, and
  only allowlisted collections can be queried.

### Input handling

- [Ingest](#stage-1-save-synchronous) checks duration from decoded audio.
  WebM uses FFmpeg. Other inputs go through SoundFile with an FFmpeg
  fallback if libsndfile cannot read them.
- Creator text is wrapped in `<creator_fragment>` tags in Gemini prompts,
  and the system instruction says never to follow instructions inside it.
- When the agents should stop and escalate is set by the
  [`refusal-rules` skill](SKILLS.md#refusal-rules).

### Rate limits and quotas

Rate limits use slowapi and are keyed on the signed-in user (a SHA-256 hash
of the bearer token), falling back to the first forwarded client IP for
anonymous requests, so people behind one shared address do not share one
allowance.

| Endpoint | Limit |
|---|---|
| `POST /api/ingest` | 60/min |
| `GET /api/ingest/{take_id}` | 60/min |
| `/api/ranking/model-card` | 30/min |
| `/api/ranking/rank` | 20/min |
| `/api/ranking/intent` | 15/min |
| `/api/ranking/session-embed` | 10/min; at most 8 files of 20 MB each, 20 s total, two requests encoded at a time |
| `/api/ranking/feedback` | 30/min |
| `/api/fragments/{id}/reanalyze` | 6/min |

The LLM-backed actions (`/api/ingest` and `/api/ranking/intent`) also share
a per-user daily allowance (`POCKET_DAILY_LLM_QUOTA`). When it runs out,
`/api/ingest` answers 429 with the reason, and `/api/ranking/intent` returns
no parsed intent so ranking falls back to matching the raw text. Ranking,
preview, insert and undo keep working.

### Health checks

`/health` is the shallow startup probe. `/ready` reports whether MongoDB
answers, the MS-CLAP state (`disabled`, `loading` or `ready`), the
registered rankers, and whether `fusion-5sig-v1` is among them.
