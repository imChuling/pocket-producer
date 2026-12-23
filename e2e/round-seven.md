# Round 7 · Recording recovery and automatic grouping

Checks ran on 2026-12-19 UTC. The baseline was [00157-fuv](round-six.md).
The new backend must be available before deploying this frontend. An older
server can ignore the take ID and cannot resolve a lost acknowledgment.

## Save protocol

* Stopping the microphone creates a random UUID. The browser tries to
  commit a File and its ID to IndexedDB before posting. On a failed save
  it offers retry, download and discard. Refreshing or reconnecting checks
  a user-scoped receipt without sending the recording again. If browser
  storage is unavailable, only the open tab has the unsaved audio.
  Browser data eviction and closing the page before the recorder finishes
  or before local commit can still lose a take.
* One MongoDB receipt per user and UUID binds the audio digest, object path
  and fragment ID. A duplicate save returns the same ID. Different bytes
  under that ID conflict. Another deliberate recording gets a new ID even
  if its audio is identical. Ordinary file uploads and text keep their
  previous behavior. A live writer has a 90 s lease. After expiry one retry
  can reclaim it. GCS creates only if absent. A replay encountering an
  existing object checks the stored digest metadata.
* The insertion winner schedules analysis. Deleting a fragment seals its
  receipt so an old tab cannot resurrect it. Account deletion includes
  receipts and pending object paths. A failed save with an unknown GCS
  outcome can leave an object pending until retry or account deletion.
  Quota, storage, MongoDB and the background worker do not share one
  transaction. A process crash between quota increment and marking the
  receipt can charge a retry again. A crash after insertion can require
  analysis recovery through the existing stalled-analysis controls.

## Musical decisions

Audio measurement now warms alongside MS-CLAP. The original audio goes to
Gemini without waiting for the previous 1.25 s cutoff. Measured BPM and key take
precedence, matching the audio edit path. Manual edits still win.
Measured fallback tags and ranking retain their previous behavior. The tested Flash preview audio and
compact agent calls use a seed of 17 and temperature 0.2. Tied neighbours
are ordered by ID. Producer retains its thinking settings and decides
project membership. New project creation and membership writes share one
Atlas transaction. This requires a transaction-capable MongoDB deployment.
The old per-process lock alone could not serialize separate instances.

Before the prompt correction, in a direct Vertex check, two calls heard the same four-second series of
decaying 220, 330, 440 and 330 Hz tones repeated twice at 120 BPM.
Both returned 120 BPM, Am, tension and anxiety, minimalist electronic and
no transcript. Two tags matched exactly. The third varied between
“staccato rhythm” and “staccato pattern”. The pitches alone do not
establish major or minor. The result measures consistency only.

A separate fixed balanced-mode fixture had a shared homecoming theme and
a contrasting angry bass idea. Memory classified the first as a candidate
for the same song and the other as unrelated on both runs. Producer chose
a new project with only the first neighbour both times. The paired turns
took 8.09 and 25.59 s. These two observations cannot establish accuracy,
latency percentiles or deterministic output.

## Local checks

The backend suite passed 617 tests with two optional skips. The cached
MS-CLAP suite passed all six including graph equivalence. Frontend tests
passed 160, research tests passed 123 and the paper checker passed 151.
The MERT weight-dependent check was outside this run. ESLint, TypeScript,
Ruff and the isolated Next.js production build passed.

Desktop Chrome recovered after the API saved a WebM and the browser lost
the 202 response. The mobile viewport recovered across an offline upload
and reload. The backup read showed the library in 2.22 and 2.28 s with the initial
read stalled for 12 s. Both tests continued through playback, ranking,
preview, insertion and undo with a musician-created copy preserved.
The [local fixture](README.md) uses simulated cloud dependencies.


## First live candidate 00158-wew

The candidate used the previous image digest plus the changed modules,
2 vCPU and 4 GiB, zero minimum instances, maximum two. The production
build of the frontend ran on loopback with an isolated identity adapter.
It sent requests to the tagged Cloud Run revision with a real temporary
Firebase identity. No public frontend or production route changed.

* A WAV upload returned 202 in 1.444 s. Chrome recorded a variation
  of the same two-pitch-class motif as WebM. The proxy received 202
  after 2.888 s and deliberately returned 504 to the browser. Capture
  recovered via GET in 0.790 s. A deliberate duplicate POST returned
  the same ID. Different audio with that ID received 409. The library
  contained two fragments and logs showed two CLAP encodes.
* From the deployment start event, CLAP audio, CLAP text and analysis
  warmed in 32.12, 41.67 and 45.16 s. An early session request received
  503 in 0.67 s. The live uploads overlapped warmup. WAV and WebM
  measurements arrived 25.8 and 19.4 s into background processing.
  The tag milestones were 26.23 and 19.76 s. Gemini itself took 2.90
  and 2.92 s. Both clips had 1,024-dimensional embeddings, beat frames
  and measured features. Gemini intent took 11.88 s.
* The vector index returned one neighbour on the second attempt.
  Lookup took 1.83 s, Memory 3.21 s and Producer 4.65 s. Both clips
  were in a project by the 47.16 s poll measured from harness start.
  The title, next action, rescue score, hybrid decision and project
  selection appeared. The client displayed notifications after 2.26 s
  using a backup read during real scale-out. The primary took 10.49 s.
  From the scale-out start event, audio, text and measurement warmups
  completed in 27.29, 36.26 and 40.03 s respectively.
* Three Fusion requests took 0.624, 0.424 and 0.449 s. Each matched
  the committed five-weight sigmoid within 0.00001, including a zero
  contribution for missing session key. Audio Cosine, Role Gap and Beat
  Fit served their own results. Missing audio triggered Rules.
* In the live 120 BPM Audiotool test draft, Rules returned both clips.
  Preview, insert, linked project, Fusion with the new region, Undo,
  unlink and empty-session Rules fallback all succeeded. Reopening the
  draft showed zero tracks. Only the generated source project remained
  before account cleanup. Two GCS objects, two fragments, one project,
  11 ranking requests, four feedback events and the login were removed.
  One synthetic sample remains in Audiotool's cloud library after undo.

### Failed musical check and correction

The WebM was tagged as a vocal riff and lyric fragment. The project
rationale referred to internalizing rain. No one sang. Thirteen short
windows of the decoded recording had dominant frequencies near 220, 330
or 440 Hz. Both agent references and tagging references included example
lyrics about internalizing rain. That overlap suggests prompt leakage.
It cannot establish the cause of an individual generation.

The corrected audio prompt uses the taxonomy, audio hints, structure table
and potential criteria without worked lyrics. Text tagging retains its
examples. Compact Memory retains the relationship rules without worked
scenarios. A voice field separates instrumental, wordless, intelligible
and unclear material. Only intelligible words can become transcripts.
Contradictory lyric labels on audio without words or creator text trigger
the measured fallback. Successful instrumental reanalysis clears a stale
machine transcript. The model can still make a mistaken voice judgment.

Two direct Vertex repeats with the original 52,460-byte WebM produced
staccato synth pulses, 120 BPM, no transcript and empty themes. The model
returned no key on one run and C on the other. The library now takes the
librosa estimate ahead of the model when available. A dominant pitch and
scale correlation remain estimates. The same fixed grouping fixture
yielded the original member selection twice, in 8.57 and 9.87 s.

## Corrected candidate 00159-gis

The second tagged build changed only tagging, processing and compact
grouping relative to the first candidate. It used the same base image.
Production still routed 100% to 00144-qbb at verification. The local
frontend and the Audiotool insert path were unchanged.

| From the instance start event | MS-CLAP audio | MS-CLAP text | Audio analysis |
| --- | ---: | ---: | ---: |
| Round 6 deployment | 28.53 s | 34.29 s | 52.84 s |
| First candidate deployment | 32.12 s | 41.67 s | 45.16 s |
| First candidate scale-out | 27.29 s | 36.26 s | 40.03 s |
| Corrected candidate deployment | 36.52 s | 48.04 s | 52.43 s |

The corrected deployment started at 18:02:57.948 UTC. The two uploads
arrived while the same instance was warming. The previous baseline
tested a WAV on a scaling replica and a WebM on a warm replica. The
lower analysis warmup times vary widely and CLAP readiness regressed
on both deployment probes. These single observations do not establish a
general cold-start improvement. An early embedding probe returned 503
in 0.715 s while the model loaded. The list backup displayed notifications
after 2.27 s while the original request took 13.43 s.

The repeat used the same generated WAV and the original browser WebM
directly through the tagged API. The downloaded 52,460 bytes matched
exactly. Saves took 1.65 and 3.43 s. Receipt retrieval, same-ID replay,
different-audio conflict and exactly two stored recordings were confirmed.
The table below separates model calls from elapsed background time.
Those stages overlap.

| Stage | WAV | WebM |
| --- | ---: | ---: |
| Gemini audio response | 2.73 s | 2.69 s |
| Measured features available | 34.7 s | 31.2 s |
| Tags persisted | 35.13 s | 31.62 s |

Both results were instrumental with no transcript or narrative theme.
The first lookup found a neighbour in 0.66 s. Memory took 2.69 s and
Producer 4.47 s. They created one project with both recordings based
on short electronic pulses and similar affect. The check verified the
next action, rescue score, hybrid evidence and Projects selection in
the Audiotool panel. Only the first candidate performed a real DAW
upload, insert and undo. Both used real cloud inference.

The musical check is partial. The model still called one interval a
minor second. The generated sequence is A3, E4, A4, E4, so that label
is wrong. Measured BPM was 123.0 and 117.5 against a 120 BPM source.
Dominant pitch estimates E and A do not prove a key or a compositional
intention. Human corrections remain protected. No listener study or
training-weight change was made.

Fusion served three requests without fallback in 1.250, 0.714 and
1.339 s. The harness recomputed all scores from the five deployed weights.
Audio Cosine, Role Gap, Beat Fit and the intentional empty-context fallback
passed. The temporary account's two audio objects, two fragments, one
project, eight ranking requests and login were removed.

## Usage check

At about 18:05 UTC the day's observed project CPU, memory, builds and
Gemini token counts gave an estimated USD 2.28 before free allowances.
A planning reserve of USD 0.40 covers delayed samples, idle scale-down,
audio input pricing differences and other small items. This is an
estimate, not a billing export or enforced spending cap. No further
inference or deployment was scheduled.
