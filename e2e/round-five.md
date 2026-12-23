# Round 5 · CPU startup and automatic grouping

Tests ran on 2026-12-19 UTC in us-central1. Production stayed on
`00144-qbb`. The tests used zero-traffic tagged revisions with two vCPUs,
4 GiB, no GPU and zero minimum instances. Each build reused the preceding
tested image by digest and overlaid the changed application files. Vercel
was unchanged. See [round 4](cloud-check.md) for the baseline.

## What changed

* The image build exports the MS-CLAP 2023 towers from the same checkpoint.
  The audio graph takes one mono seven-second, 44.1 kHz input. The adapter
  preserves PCM16 rounding, resampling, repetition, first-window selection
  and normalization. The text graph includes the upstream tokenizer. It
  uses the same end token and an explicit causal padding mask.
* Graphs stay in the service image. The build reloads each graph and
  compares against eager inference at `atol=1e-6, rtol=1e-5`. The
  original checkpoint revision remains in the stored representations.
  Only trusted image paths are used. Graph load failure falls back to
  the original encoder. The CPU stack is pinned. Revalidate both exports
  when upgrading PyTorch because the current JIT interfaces are deprecated.
* While the text tower loads, audio requests can proceed on their own
  lock. The API exposes `clap` and `clap_text` separately. Rules remains
  usable during warmup. Candidate deployment now verifies both towers,
  MongoDB and the Fusion registration.
* For fresh recordings without project links, notes or comments, the
  compact hybrid path provides Memory with the text neighbours, relationship
  rules and precomputed signals. Producer sees Memory's evidence, the
  threshold-based alternative and the edit profile. It chooses whether to
  group, and can draft the title, rationale and next action in the same
  turn. The two ADK agents have no write tools in these turns. Application
  code rechecks ownership and the selected fragments before invoking the
  existing creation and scoring tools. No LLM grouping call is needed when
  there is no other ready fragment.
* Existing project context, explicit notes, manual regrouping, oversized
  prompts and unusable compact responses retain access to the full agent
  workflow. The two-turn bound applies only to a successful compact
  decision. `POCKET_COMPACT_GROUPING=0` restores the full workflow.
  Fusion weights, the seven Rules cues, the independent Beat Fit ranker
  and the two-second ranker execution limit are unchanged.

## Online workflow

A locally built production frontend on the registered loopback origin
used a short-lived test identity adapter. The cloud API authenticated a
real, isolated Firebase identity. A Chrome file upload and MediaRecorder
with a synthetic microphone supplied one WAV and one WebM. GCS, Atlas,
Gemini, text embeddings and CPU MS-CLAP were live. No production user's
library or source recordings were used.

The first fifth-round candidate, `00154-ros`, exported audio and retained
the original text loader. Its API listened at 7.72 s, audio was warm at
20.32 s and text at 93.27 s after the rollout instance started. A second
instance started under concurrent browser traffic. One Projects request
took 13.08 s during that scale-out. Later list reads took 0.47–0.53 s.

Both clips were ready with 1,024-dimensional vectors by 88.02 s after
test start. The first had no ready peer. For the second, Memory including
MCP lookup took 19.81 s and Producer took 3.55 s. At 111.69 s both had
joined the same project. The project contained a title, next action and
rescue score. The hybrid outcome recorded the alternative Fusion rule.
The previous round first observed grouping at 159.94 s. Inputs and start
offsets differed between runs. No percentile or grouping-quality estimate
can be inferred from these observations.

### Live Audiotool round trip on 00154-ros

1. Opened the two-fragment project from Projects and followed its session
   link. The live draft Phantom Equator opened at 120 BPM with zero tracks
   and no key. The browser reused its existing Audiotool authorization.
2. Requested Rules, previewed the 3.2 s recording and inserted it. The
   timeline reported one track and the project mirror was visible.
3. Nexus supplied one WAV sample. Session encoding took 1.19 s and Fusion
   ranking took 0.88 s. Repeating the suggestion took 0.79 s for ranking
   with no additional session encoding.
4. Undo removed the insertion and the mirror link. Another Fusion request
   on the empty session visibly fell back to Rules. Reopening the draft
   showed zero tracks. The original project still held both recordings.
   All six feedback requests succeeded. Only the new synthetic sample
   remains in Audiotool storage. Undo leaves cloud samples intact.
5. Independently recomputed the API scores with the five committed
   weights and the sigmoid. Without a key the fourth signal was zero
   on both results. The two extra beat measurements remained logging
   fields. The deployed checkpoint revision matched the local export.
6. Removed the two temporary objects and deleted the test identity after
   the browser round trip.

### Final candidate 00155-vul

This revision includes both exported graphs. For the common grouping case it
uses the API's existing Atlas connection for the neighbour search. The first
two instances logged these times relative to their own Cloud Run start.

| Trigger | API listening | Audio ready | Text ready | Role probe ready |
| --- | ---: | ---: | ---: | ---: |
| Rollout | 9.20 s | 25.36 s | 33.97 s | 35.13 s |
| Scale-out | 7.95 s | 25.18 s | 33.68 s | 35.02 s |

The test began with both encoders ready, using a new identity. Chrome sent a
WAV and recorded a WebM. The API acknowledged the saves in 1.02 and 4.25 s.
Playback and a byte-range read succeeded. Gemini returned a structured intent
in 3.09 s. Rules served both candidates before analysis finished.

* Both 1,024-dimensional audio vectors were visible 46.86 s after test start.
  Both recordings exceeded the 25 s feature wait before tagging. The model
  proceeded without those measurements and the feature jobs continued.
  The tagging milestones were 45.5 and 65.2 s into the respective pipelines.
  The first poll with two ready fragments was at 70.73 s.
* The first ready fragment had no peer. For the second, lookup and context
  preparation took 0.66 s, Memory 13.99 s and Producer 4.57 s. The total
  was 19.22 s before the write. At 94.28 s the client observed both fragments
  in one project with the agent decision, Fusion evidence, rationale, title,
  next action and rescue score. The client's polling interval was four seconds
  plus request time. The runs started at different stages of model warmup.
  The 94.28 s and 159.94 s totals include the rest of the workflow.
* Two session encodes returned beat evidence and one vector each in 1.07
  and 1.00 s. Fusion took 0.658, 0.558 and 0.547 s. The test recomputed
  each score within 0.00001 and checked that missing key contributed zero.
  Audio Cosine, Role Gap and Beat Fit served their own results. Removing
  session embeddings triggered the expected Rules fallback.
* Chrome opened the generated project and carried the selection into the
  Audiotool panel. List and detail reads took 0.46 and 0.45 s. A concurrent
  notifications read during scale-out took 12.35 s. No further Audiotool
  upload or timeline write was made on this revision. The live insertion
  and undo above used the same frontend on 00154-ros.
* The account cleanup reported two fragments, two audio objects, one
  project and eight ranking requests removed. The temporary Firebase
  login was deleted. The last request began at 12:58:14 UTC.

### Idle start on 00155-vul

Cloud Run logged both previous instances shutting down at 13:10:14 and
13:13:16 UTC. A read-only probe started at 13:14:14.280 UTC. The new
AUTOSCALING instance started at 13:14:14.529. It listened after 8.21 s,
warmed audio after 23.37 s, text after 32.20 s and the role probe after
33.48 s. Logs confirmed both exported graphs loaded.

| Client observation after idle | Round 4 (00153-zax) | Round 5 (00155-vul) |
| --- | ---: | ---: |
| First HTTP 200 with MongoDB ready | 12.03 s | 11.71 s |
| Audio ready and Fusion registered | 98.06 s | 31.77 s |
| Both encoders ready | 98.06 s, combined state | 37.04 s |

The probe used only `/ready`. Polls were five seconds apart plus network
and processing time. One intermediate response took 4.49 s. The two
timestamps for round four refer to one combined signal after both towers
had run. The newer response distinguishes them. Neither probe timed an
upload or a ranking request. See the browser and API runs above for those.

## Regression checks

The default backend run passed 588 tests and skipped two optional model
modules. A separate offline run passed all six real MS-CLAP tests. The
unrelated MERT module stayed disabled. The frontend passed 154 tests,
and the research suite passed 123. The paper consistency script passed
151 checks. The local [desktop and mobile viewport workflows](README.md)
also passed with a synthetic microphone, including preservation of a copied
region on undo. No physical mobile device or musician preference was tested.

The submitted manuscripts, research code and deployed Fusion weights were
unchanged. These timing observations do not extend the paper's evaluation.
