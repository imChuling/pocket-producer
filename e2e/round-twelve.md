# Round twelve verification

19 December 2026 UTC. The changes are local. The public frontend and Cloud
Run revision were left alone. The submitted report and ISMIR text, learned
weights, split files, Fusion scoring, Beat Fit timeline and feedback policy
are unchanged. New or reanalyzed recordings can receive different tempo
metadata and tags. Existing libraries were left intact.

## What ran

| Component | Environment and result |
|---|---|
| Browser | Local production build in Chrome with a temporary identity and isolated storage |
| Recording | Real MediaRecorder on a synthetic input in the desktop and mobile tests |
| First upload | Real browser WebM replayed to local FastAPI during model startup |
| Music analysis | Local librosa, real MS-CLAP audio and text graphs, frozen Fusion weights |
| Gemini and Memory | ADK with scripted responses and a separate no-model fallback run |
| Audiotool | Live OAuth session, upload, project document, insertion and undo |
| Cloud Run and paid inference | Read-only monitoring and traffic checks only |

On a fresh local server the browser recording arrived while MS-CLAP was
loading. Saving the 52,460-byte, 3.24 s WebM took 103 ms over loopback,
including 10 ms of validation. The server returned 202, returned the same
ID on replay and rejected a changed payload with 409. One recording remained.
The 1,024-dimensional vector was present. MS-CLAP audio was ready in 1.72 s
and text in 3.46 s. Audio analysis finished in 4.3 s. Gemini was disabled
in this run, so the 123 BPM recording used measured fallback tags.

Playback in Capture worked. The 120 BPM Audiotool test draft Phantom Equator
started empty. Rules returned the selected clip. Preview and stop worked.
Inserting the synthetic WebM created one track. The UI and server both
reported fusion-5sig-v1 after the next recommendation. Projects showed one
fragment and passed it back to the session selector. Undo removed the region
and project link. The empty session displayed Rules fallback. Reopening
confirmed zero tracks. Preview, accept, insert and undo had verified exposure.
The local server and temporary frontend were stopped. Audiotool retains the
uploaded synthetic sample after undo.

The separate desktop lost-receipt and mobile slow-read runs in
[the workflow harness](README.md) passed, including preserving a musician's
duplicate on undo. These use a local Nexus document and simulated uploads.

## First WebM

An optional startup worker launches one FFmpeg process waiting on a pipe.
One request claims it. No two files ever share the process. The normal
one-shot command handles a concurrent request or a missed warmup. The
protocol restriction, sample count, five-minute limit, byte cap and decode
timeout remain in force. An unused reader is closed on shutdown.

Fresh local Python processes alternated old and new validation in ABBA
order. Both revisions started their decoder warmup in a background thread.
The timer covers inspect_upload_sync, including any wait for the reader.
Each cell has six measurements on identical bytes.

| Time after starting warmup | Previous median | Current median | Current range |
|---|---:|---:|---:|
| Immediate | 54.35 ms | 49.79 ms | 26.20–210.93 ms |
| 250 ms | 46.25 ms | 14.28 ms | 13.48–16.30 ms |

A separate six-run repeat on the current code measured 18.39 and 15.17 ms
respectively. Immediate arrivals remain noisy. These measurements exclude
cloud provisioning, network and storage. No Cloud Run speedup can be
inferred. Run the local diagnostic with a browser WebM using

```sh
backend/.venv/bin/python e2e/first_webm.py "$WEBM_FILE"
```

## Grouping and generation

Memory and Producer now share a rule for wordless themes. A generic
melody tag can retain an explicit wordless vocal classification. A mixed
role, uncertain voice or a speech transcript does not establish a lead.
For role-compatible pairs with coordinated changes, a second cue measures
a varied sequence of aligned accents. The detector allows intervening fills,
requires at least seven matching attacks over at least three seconds and
checks the fraction matched in each part. It rejects an even click.

The server computes eligible indices for Producer from Memory's relationships,
strictness and the short-phrase guard. When no member is eligible, only
no_group is valid. A missing or contradictory response still cannot create
a project or count as a valid negative vote. Producer can decline an
eligible match. No automatic project follows from timing alone.

The [round eleven](round-eleven.md) MUSDB18-HQ training diagnostic was
repeated with the original 32 songs and known roles. Coordinated changes
appeared in 8/32 same-song and 1/480 cross-song pairs. The stricter phrase
cue appeared in 1/32 and 0/480 respectively. The two 16-song blocks had
zero and one phrase hits. This sparse evidence cannot establish grouping
accuracy. The synthetic vocal and backing test measured 8.27 seconds of
matched accents. All 24 combinations of upload order, Memory label, mode
and Producer proposal followed policy, including six permitted proposals.
All 12 mixed-confidence replay cases also behaved as expected. These were
scripted Gemini replies. No live Gemini agreement rate was measured.

| Generation | Maximum output tokens |
|---|---:|
| Compact Memory / Producer | 1,536 / 2,048 |
| Full Memory / Producer | 4,096 each per turn |
| Short audio or text / longer audio with known duration over 30 s | 2,048 / 4,096 |
| Creator note or title | 1,024 |
| Narrative or next action | 1,536 |
| Search intent | 512 |

Each request uses one SDK attempt and a transport timeout. Full ADK
grouping shares a 24-turn limit across nested agent runners per invocation.
Compact grouping retains two single-call turns and its 20 s deadline.
An oversized automatic prompt now stops before inference. Incomplete
model output is rejected. Usage logs distinguish input, output and
thinking counts when the provider supplies them. These limits reduce
exposure. They do not impose a billing-account spending cap.

## Natural piano timing

Four concert recordings from [MAESTRO v2](https://magenta.tensorflow.org/datasets/maestro)
with [(n)ASAP](https://github.com/CPJKU/asap-dataset) performance alignments
were read from the [Matchmaker collection](https://github.com/pymatchmaker/matchmaker-benchmark-data/tree/eval/asap).
Credits go to Hawthorne et al. (ICLR 2019), Foscarin et al. (ISMIR 2020)
and [Peter et al. (TISMIR 2023)](https://doi.org/10.5334/tismir.149).
The assets are licensed under [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/).
The analysis was local, for noncommercial research only. No concert audio
or alignment files were copied into the repository or uploaded for inference.

Use the four basenames in [concert_timing.py](concert_timing.py), with the
corresponding .mp3 and .match files together in one directory. The fixed
interval comparison uses integer score locations, with quarter units of
that grid for the very slow Beethoven Adagio. Simultaneous notes use the
median onset. Nonoverlapping 12 s windows require at least eight valid
gaps between adjacent locations. The ratio of the 90th to 10th percentile
of those gaps provides a diagnostic proxy for timing variation.

| Spread | Windows | Fixed BPM before | Fixed BPM now |
|---|---:|---:|---:|
| At least 1.40 | 26 | 1 | 0 |
| Over 1.20 and under 1.40 | 15 | 9 | 7 |
| At most 1.20 | 17 | 12 | 12 |

On the 26 most variable windows, five received the partial grid explanation,
three the varying timing explanation, and 18 remained low confidence with
no specific reason. The former fixed estimate of 86.1 BPM in Rachmaninoff
at 24–36 s followed only the latter part of the passage. A regression on
a Beethoven passage exposed a second case where untracked subdivisions
were regular. The new check preserves that supported rate. These are
development examples. Spread can reflect local articulation and alignment
errors. It is not a musician's annotation of rubato, meter or correct BPM.

The same 48 Freesound examples retained 17 correct, two incorrect and
13 withheld among 32 references. The previous nylon guitar and constructed
piano controls also retained their outcomes. No additional natural free-time
guitar or voice annotations were obtained.

```sh
backend/.venv/bin/python e2e/concert_timing.py "$CONCERT_FOLDER"
backend/.venv/bin/python e2e/paired_music.py "$TRAIN_ARCHIVE"
backend/.venv/bin/python e2e/real_music.py
backend/.venv/bin/python e2e/real_music.py --check
backend/.venv/bin/python e2e/expressive_timing.py
```

## Regression and budget

- Backend 767 passed, two opt-in modules skipped. Six real MS-CLAP checks
  passed separately. MERT was not run.
- Frontend 166 passed with ESLint, TypeScript and an isolated production
  build. Research 123 passed and the paper ledger passed 151 checks.
- UTC project monitoring estimated USD 3.02539 at the start of this round
  and 3.03061 at 20:30 before credits. The change was in CPU and memory
  allocation. Gemini counts and Cloud Build minutes were unchanged.
  The estimate uses aggregate model input at text rates and excludes some
  services and credits. It cannot establish the final invoice.
- No paid deployment, new inference or forced cloud cold start was attempted.
  Production stayed at 100% on 00144-qbb. Tagged 00163-key still contains
  the previous candidate. The current changes remain local.
