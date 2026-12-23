# Round thirteen verification

19 December 2026 UTC. The new backend is local. No new Cloud Run revision,
production traffic switch or live Gemini call was made. A temporary local
production build of the frontend used the real Audiotool service. All
recording diagnostics used local files. Only the short synthetic browser
recording went to Audiotool.

## What changed for the musician

A singer and an accompaniment can have different melodies. The audio
tagger now reports the audible part separately from whether words are
intelligible. Only consistent voice, part and tag evidence can establish a
lead or backing role. Conflicting, mixed and uncertain classifications
leave the role open. A musician's tag edits take precedence. Reanalysis
clears stale role evidence on fallback. Previously saved recordings use
their tags without a migration. Backing vocals, vocal chops and negations
such as “no lead vocals” no longer count as lead evidence.

For complementary parts the application compares the existing opening
frames on their original clock. The additional cue requires varied attacks
in both parts, positive alignment in both halves at the same offset within
two analysis hops and changing pitch classes with more overlap than the
unordered baseline. It tests the openings only. It cannot identify a
repeated melody, infer a tempo or prove that the takes belong together.

Memory and Producer receive the same explanation. The cue can support a
specific musical theme for short takes with uncertain beats and different
intervals. A second independent link is requested in the relationship
rules. Memory can still reject the pair. Strict mode requires a same-song
candidate, and Producer can decline any eligible connection. Neither the
cue nor Fusion creates a project. The text-neighbour query, learned weights,
ranking algorithms, data splits, Beat Fit and feedback policy are unchanged.
Neither submitted document was edited.

## Real paired audio

Run from the project root with a local MUSDB18-HQ archive.

```sh
backend/.venv/bin/python e2e/paired_music.py "$TRAIN_ARCHIVE" --blocks 6
```

The diagnostic uses the first 96 sorted training songs. For each song it
finds the most energetic 20 s vocal passage and analyzes its first 10 s
and the corresponding mixture minus vocals. It encodes and decodes the
same frames used by the app. Each block pairs 16 vocal stems with all 16
backings and checks both argument orders. No audio or names were sent to
a model. The original 32 songs informed development. The next 64 songs
were checked after fixing the thresholds. None are new paper test results.

| Evidence | Original 32, before → after | Additional 64, before → after | All 1,440 cross-song pairs, before → after |
|---|---:|---:|---:|
| Coordinated changes | 8 → 10 | 11 → 12 | 4 → 4 |
| Matched accent run or alignment in both halves | 1 → 7 | 3 → 6 | 1 → 1 |

The new cue by itself appeared on 12 aligned pairs and no cross-song
pairs. It overlaps the previous accent cue. The combined stronger cue
still missed 83 of 96 aligned pairs and retained one cross-song hit.
These are **cue counts with known roles**. MUSDB vocals can include
harmonies. Song membership does not establish a musician's grouping
preference. The diagnostic bypasses role inference and text retrieval,
so the counts cannot estimate live Gemini precision or recall.

For the first 64 songs a separate stress test placed one matching part
among five different songs at varying positions. It used generic tags,
assigned roles, controlled low beat confidence, dissimilar intervals and
synthetic text similarity values. The real ADK runners received scripted
responses, including a deliberately permissive related-theme label for
all six candidates. Both directions admitted the same 10 pairs out of 64.
The 128 runs exercised the owner-scoped frame lookup, handoff, eligible
indices and write boundary with a local database and simulated writes.
The synthetic two-part matrix passed 24 cases and the mixed beat confidence
matrix passed 12. These checks exercise policy and order symmetry.

## Gemini requests

The compact Memory instruction went from 27,736 to 11,808 characters with
the same local configuration. It keeps the classification criteria and
removes a competing output format and project-tool instructions. Memory
must cover every index, including rejections. Exclusions sent to Producer
identify the reason for each veto. Both dynamic messages are checked
against 32,000 characters. An evidence sentence over 480 characters stops
the handoff. An unfinished audio JSON response cannot supply a role.

| Compact turn | Before | After |
|---|---:|---:|
| Memory | 1,536 | 1,536 |
| Producer with eligible candidates | 2,048 | 2,048 |
| Producer with none eligible | 2,048 | 768 |

These are maximum output tokens. With no eligible member the only fields
requested are the negative decision and a short explanation. A malformed
answer, unexpected members or a generation limit leaves no decision.
A valid proposal still needs a title, rationale, concrete action and time
estimate. No retry or extra inference was added. Reductions in instruction
characters or maximum output do not measure billed tokens or model quality.

## First WebM on a new process

The container factory launches one disposable FFmpeg pipe reader during
route imports. SoundFile initializes on that worker after the launch.
Direct ASGI startup can start the worker during the database handshake.
A late worker skips spawning a reader if an upload already claimed the
first slot. Concurrent requests still use isolated decoders. Shutdown
joins the startup worker and closes an unused process. Byte, duration,
protocol and decode timeout limits are unchanged.

The local comparison used the same 52,460-byte, 3.24 s WebM on both sides.
Fresh Python processes ran the previous and current API packages in ABBA
order, with both copies staged in the same temporary filesystem. Each
cell pools 20 and 30 runs. All 200 runs returned the same size and duration.
The clock starts just before loading the application factory. Validation
starts immediately after lifespan entry. The database wait is simulated.
The diagnostic omits actual network calls, CLAP loading, container
provisioning, browser upload, storage and commit time.

| Simulated DB wait | Metric in ms | Previous median / P95 | Current median / P95 |
|---|---|---:|---:|
| 0 ms | First validation | 19.22 / 22.22 | 10.79 / 25.68 |
| 100 ms | First validation | 19.62 / 30.42 | 11.13 / 22.98 |
| 0 ms | App startup through first validation | 445.71 / 595.48 | 474.63 / 592.19 |
| 100 ms | App startup through first validation | 584.19 / 705.42 | 582.47 / 706.59 |

The median validation cost fell in both cases. The zero-wait validation
tail worsened. The startup-inclusive results show no consistent gain.
A production cold-start improvement is unverified. Repeat the current
measurements with a browser recording using

```sh
backend/.venv/bin/python e2e/first_webm.py "$WEBM_FILE" --handshake-ms 0 --count 50
backend/.venv/bin/python e2e/first_webm.py "$WEBM_FILE" --handshake-ms 100 --count 50
```

## Workflow verification

The desktop lost-receipt and mobile slow-read browser runs passed. They
used MediaRecorder with a synthetic source, a local API, simulated storage
and the offline Nexus document. Undo preserved a musician's duplicate.

A separate local server started through the new factory and used cached
real MS-CLAP graphs. The synthetic WebM arrived during model warmup.
Saving took 134 ms on loopback including 19 ms of validation. The first
request returned 202, replay returned the same ID and different bytes
with the same ID returned 409. The library had one recording with a
1,024-dimensional vector. The audio tower was ready in 1.74 s and the
text tower in 3.15 s. Audio analysis took about 4.5 s. Authentication,
storage and database services for Pocket Producer were local substitutes.
Gemini and cloud text embedding were disabled. The clip used measured
fallback tags and displayed 123 BPM.

The browser used a real Audiotool session. Capture playback worked. The
120 BPM Phantom Equator test draft started empty. Rules served the selected
clip. Preview and stop worked. Inserting the clip created one audio track.
The next request served fusion-5sig-v1. Projects showed one fragment and
passed it back to the session selector. Undo cleared the audio region and
local project link. The empty session fell back to Rules. Reopening the
draft confirmed zero tracks. Preview, accept, insert and undo had verified
exposure. Audiotool retains the uploaded synthetic sample after undo.

## Regression and budget

- Backend 800 passed and two opt-in modules skipped. The six cached
  MS-CLAP checks passed separately. MERT was not run.
- Frontend 166 passed with lint, type checks and an isolated production build.
- Research 123 passed. The paper ledger passed all 151 checks.
- UTC monitoring at the beginning and end returned identical aggregate
  CPU, RAM, build and Gemini usage. The [round eleven](round-eleven.md)
  estimate was already USD 3.03061 before credits, pricing aggregate input
  at text rates. This excludes some services and cannot establish the
  account's final bill. No paid deployment, inference or cloud warmup was
  requested. Production remained on 00144-qbb at 100% and the tagged
  candidate remained 00163-key. Neither contains these changes.
