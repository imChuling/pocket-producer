# Round eleven verification

The submitted technical report, ISMIR text, evaluation splits, learned
weights and DAW scoring code stayed unchanged. New and reanalyzed clips
can supply different tempo metadata to the existing rankers. No historical
library was rewritten.

## Inputs and measurement

The real music checks ran offline. The server received synthesized audio
only. From the repository root with the backend environment activated,
FSLD previews installed and the MUSDB18-HQ archive mounted, run

```sh
python e2e/measure_music.py
python e2e/real_music.py
python e2e/real_music.py --check
python e2e/expressive_timing.py
python e2e/paired_music.py "$TRAIN_ARCHIVE"
```

The [previous diagnostic](round-ten.md) defines the label filter, comparison
tolerance and 48 Freesound IDs. Relative error must be at most 4%, including
for half or double time. These clips were used during development.

| Family | Reference clips | Correct before → now | Wrong now | Withheld now |
|---|---:|---:|---:|---:|
| Voice, including beatbox | 7 | 4 → 4 | 0 | 3 |
| Guitar | 10 | 4 → 5 | 1 | 4 |
| Piano and keyboards | 6 | 1 → 1 | 0 | 5 |
| Drums | 9 | 7 → 7 | 1 | 1 |
| Total | 32 | 16 → 17 | 2 | 13 |

The additional correct estimate was 95.7 BPM on guitar 151007, labelled
95. Errors remain on guitar 39704 and breakbeat 426034. The low-confidence
path now checks whether the same subdivision frequencies persist in both
halves and in the full onset envelope. Consistent louder accents can support
a measured grid with two, three or four notes per beat. Otherwise competing
rates stay unresolved. Strong tempo drift also suppresses the fixed BPM.

Two extra 90 BPM nylon-string arpeggios were checked separately. ID 1375
gave 89.1 BPM. On 1374 the app withheld 184.6 and offered 92.3 as a
half-time possibility. The two piano sources (25489 and 270724) provided
attacks for a controlled timing experiment. Both steady renders gave 117.5
for a 120 BPM target. Both accelerations and both decelerations triggered
the varying-timing explanation with no published BPM. The timing was
constructed in memory. These examples do not validate arbitrary expressive
solo performances.

## Complementary parts

Memory uses existing beat frames only for possible vocal/backing pairs.
The opening up to ten seconds must have sufficient shared activity.
The comparison allows two frames of onset jitter and compares simultaneous
pitch-class overlap against the clips' average profiles. A static shared
chord cannot establish coordinated changes. Only the compact result goes
into the model context. Compatible parts can differ in interval sequence.
When a short uncertain pair would otherwise fail the shared-interval check,
the exception requires both coordinated changes and Memory's same-song
classification. Producer still decides. Artist edits and instructions,
the text-neighbour cutoff and the original Fusion policy remain in force.

For each of the first 32 sorted training songs, take the first ten seconds
of the most energetic 20-second vocal segment and compare with the mixture
minus vocals over the same timeline. Supply known stem roles. Within each
block compare every voice to every backing track. The first block was
used for exploration. The second checks other songs.

| Block | Same-song support | Cross-song support |
|---|---:|---:|
| 1–16 | 2/16 | 1/240 |
| 17–32 | 6/16 | 0/240 |

This diagnostic tests the supporting signal with aligned starts and known
roles. It does not measure end-to-end model accuracy or the musician's
grouping preferences. Many complementary parts lack alignment. A missing
or weak signal cannot disprove a musical relationship.

## Live integration on 19 December 2026 UTC

The isolated Next.js production build ran locally with a test identity adapter
and a proxy. It called the tagged Cloud Run revision `00163-key`, Firebase,
MongoDB, GCS, Gemini, MS-CLAP and the real Audiotool service. Public traffic
stayed on `00144-qbb` at 100%. This did not test the public frontend or
a new user signing in. All server uploads used synthesized audio.

### Capture

The new instance started at 19:52:34. The first WAV request arrived at
19:52:52 while MS-CLAP and analysis were still warming. The 1.207 s client
measurement excludes instance provisioning and the preceding readiness
probe. The previous round measured 3.01 s. Each number is one observation.

| Request | Client or proxy, s | Cloud Run HTTP, s |
|---|---:|---:|
| First WAV on the starting instance | 1.207 | 0.647 |
| WAV on retry, warm instance | 1.044 | 0.510 |
| First successful WebM, warm instance | 2.598 | 2.258 |
| Replay with same ID and payload | 0.608 | 0.335 |
| Same ID and different payload, HTTP 409 | 0.570 | 0.241 |

- The first WAV spent 124 ms checking quota, 17 ms decoding, 215 ms
  storing audio and 233 ms committing. A separate background task checks
  storage connectivity. The upload path uses the spooled stream directly.
  Four Rules requests during warmup returned in 0.427, 1.454, 0.319 and
  0.523 s. Before MS-CLAP was ready, session encoding returned HTTP 503.
- The first browser WebM attempt failed before the harness observed its
  expected simulated lost receipt. No corresponding request appeared in
  Cloud Run logs. A separate Rules probe encountered a TLS EOF during
  the retry. The first failure's cause is unknown. Cold WebM latency
  remains unmeasured. On the warm instance the decoder took 1.316 s.
- Local validation alone used the same 52,460-byte, 3.24 s browser WebM.
  Six fresh Python processes per version alternated in ABBA order. Median
  time inside inspect_upload_sync fell from 42.7 to 31.4 ms. The check
  included the first decoder imports and excluded HTTP and persistence.
- The proxy suppressed the successful WebM response with a deliberate
  504. Capture recovered the receipt and played the take. Replay returned
  the original ID. The library held exactly two recordings. Both had Gemini
  suggestions, beat frames and 1024-dimensional embeddings. The WAV showed
  uncertain tempo (39.8 vs 119.3). The WebM showed 123 BPM and no key.

### Grouping

The two short takes reached the 20 s grouping deadline. No project or
negative decision was fabricated. An offline replay used measured features,
scripted model replies and both input orders. All 12 combinations of order,
relationship and proposed action returned without a project. A reverse
request triggered no extra turn.

Two further isolated runs used a synthesized formant melody and deliberately
aligned chord changes lasting 9.9 s. The first run tagged the melody as a
synth lead and never activated vocal comparison. In the second run a test
user added the tag "synthetic lead vocal" before uploading the accompaniment.
The service recorded one eligible pair, one measured pair and one aligned
pair. The accompaniment tags varied across runs. In both runs Memory
classified the pair as unrelated and Producer proposed a project. The
disagreement guard left the recordings separate. The cue reached the
live agents, but a successful automatic vocal/backing group remains
unverified. No manual assignment was counted as an automatic success.

### Session

Gemini parsed intent in 1.164 s. Rules took 0.459 s. Three Fusion requests
took 0.654, 0.536 and 0.425 s. Their scores agreed with recomputation
from the frozen five weights to within 0.00001. The key contribution
was zero. Audio cosine, role gap and beat fit succeeded independently.
Removing session audio triggered the expected Rules fallback.

In Audiotool the 120 BPM test draft Phantom Equator started empty.
Preview and stop worked. Inserting the selected WebM created one track.
Fusion returned through the UI, and Projects linked back to the selected
audio. Undo removed the track and link. Empty-session Fusion visibly
fell back to Rules. Reopening confirmed zero tracks. All four feedback
events were acknowledged. The four temporary identities and their test
data, including seven GCS audio files, were removed. Audiotool retains
the uploaded synthetic sample after undo.

## Local follow-up and regression

Cloud Monitoring reported 63,124 Gemini Flash output tokens in a single
minute during this run. The project metric cannot attribute that spike to
an individual call. An ADK test found that the two compact grouping
requests had no output token limits. A client timeout can end the wait
while generation continues. The local revision caps Memory at 1,536
output tokens and Producer at 2,048. The tests inspect actual outgoing
ADK request configuration with a stubbed Gemini transport. A response
ending in MAX_TOKENS cannot create a project even when its JSON parses.
The ADK iterator is closed in its original task. Producer retains its
original thinking settings. These changes in compact.py came after the
live run and have **only been tested locally**.

- Backend 740 passed and two opt-in modules skipped. The separate staged
  MS-CLAP suite passed six tests. MERT was not run.
- Frontend 165 passed, with ESLint, TypeScript and the isolated build.
  Mobile slow-read recovery and desktop lost-receipt tests passed locally
  with Nexus WASM, including undo that preserves a musician's copied region.
- Research 123 passed. Paper ledger 151 passed. Key controls recovered
  24 major/minor keys and withheld 12 open fifths. Nine click rates were
  high confidence. The 180 BPM clicks were ambiguous. Silence, noise
  and a drone stayed low confidence. Swing was medium confidence.
- Backend and E2E Ruff checks and git diff whitespace checks passed.

## Cost uncertainty

At 20:03 UTC the project's daily estimate before credits was USD 3.00105,
slightly over the USD 3 target, up from 2.74088 before this deployment.
The estimate includes Cloud Run CPU 0.74054, memory 0.16140, regional
Cloud Build 0.20853 and Gemini 1.89058. It includes unrelated project
usage and uses text input rates for aggregate model input. Audio rates,
late telemetry, idle time, storage and other services can increase it.
All chargeable tests stopped. No further build or scale test was started.

This is not a billing export. The project had approximately 72,129
vCPU-seconds, 141,530 GiB-seconds and 34.76 regional default build minutes
observed for the month. Those totals are below the corresponding published
free allowances if eligible and available across the billing account.
Other projects' usage and remaining credits were not established.
See [Cloud Run pricing](https://cloud.google.com/run/pricing),
[Cloud Build pricing](https://cloud.google.com/build/pricing) and
[Gemini pricing](https://cloud.google.com/model-garden/pricing).
