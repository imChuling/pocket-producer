# Round 6 · From save to a usable project

Checks ran on 2026-12-19 UTC. The [round five baseline](round-five.md)
was 00155-vul. We used the same 2 vCPU, 4 GiB Cloud Run service in
us-central1, with zero minimum instances and a maximum of two. Tagged
candidates received only direct test requests. Production traffic stayed
on 00144-qbb. No Vercel release was made.

## Changes and invariants

* The feature and ranking workers share one GCS download and one native
  mono decode per ingest. Each resamples from the native rate. Tests
  compare both outputs sample by sample with separate librosa loads at
  22,050 and 44,100 Hz for stereo WAV and WebM/Opus. This cache belongs
  to one analysis job. It never spans users or revisions.
* The build exercises real tempo, pitch, beat and chroma functions. The
  service warms them after the MS-CLAP towers on the background thread.
  The first API response does not wait for this work. Disable this last
  warmup with POCKET_WARM_FEATURES=0.
* After 1.25 s of waiting for measurements, Gemini can start on the
  recording itself. A warm extraction can still inform the prompt.
  Measurements finish before the final update. The measured tempo takes
  precedence, and failed tagging still gets the measured-feature fallback.
  A stale revision cannot replace newer edits.
* Only Gemini 3 Flash Preview audio tagging and compact Memory use
  minimal thinking. Producer, text tagging and full agent flows retain
  their existing settings. Tagging and Memory output can vary. No
  listener study or controlled quality comparison was performed.
* A remote MCP endpoint no longer starts another Node server on each API
  replica. Missing titles for notifications use a single user-scoped query.
  The API still scales to zero. Its cold start remains visible.
* In Chrome, an eligible slow GET may use the normal second attempt after
  1.8 s if a recent fast sibling list request succeeded. A tab can spend
  this extra attempt once per 15 s. Writes, caller-controlled requests,
  audio, ranking and 429 responses do not initiate a parallel retry.

## Live checks

The same two synthetic inputs as the last round were used in Chrome
through a local production build with a test identity adapter. The
browser sent a WAV file and a MediaRecorder WebM. The API used a real
temporary Firebase identity, GCS, Atlas, Vertex AI, Voyage and CPU
MS-CLAP. Saves below measure the HTTP 202 response. The tag milestone
includes the final database write and starts inside each analysis job.
Workflow times start at the test client, including login and recording.

### 00156-muy

* The deployment instance started at 15:39:45.203. MongoDB was ready
  after 8.09 s, MS-CLAP audio after 23.68 s and text after 28.38 s.
  The new analysis warmup finished after 46.71 s. Capture began after
  this warmup. There was a second, cold instance during capture.
* WAV and WebM saves took 1.12 and 1.19 s. The first prompt went out
  while feature extraction was pending. The second had measurements.
  Gemini generation took 2.92 and 1.86 s on the first attempt. The
  corresponding tag milestones were 7.14 and 3.50 s. Both clips retained
  measured data, beat frames, tags and 1,024-dimensional audio vectors.
* A fragments GET took 15.23 s during scale-out. Later reads were fast.
  The browser did not bypass this wait in the first version.
* The grouping used the full tool path. The later MCP lookup found one
  neighbour. The original quick lookup had no attempt counter, so the
  reason for leaving the compact path could not be proven. Both clips
  appeared in one project at 114.98 s. This was slower than round five.
* Three Fusion calls succeeded in 0.678, 0.560 and 0.415 s. Audio Cosine,
  Role Gap and Beat Fit also served their own results. Removing session
  embeddings produced the expected Rules fallback. The test checked
  Projects selection in the Audiotool panel. It deleted the test account,
  two recordings, two GCS objects and the project.

### Follow-up changes

The compact path now repeats an empty neighbour search up to three times
with 4.75 s total scheduled delay before using the original agent tools.
Each query uses the same user, index, filters and similarity threshold.
A nonempty result ends retries immediately. The browser now bypasses
the HTTP cache and uses a distinct URL for the second request so that
identical GETs cannot queue behind one another.

### 00157-fuv

* The first instance started at 15:46:37.401. Audio and text were
  ready at 28.53 and 34.29 s. The analysis warmup finished at 52.84 s.
* Cloud Run started a second instance at 15:47:29.437. The original
  notifications request landed on that instance and took 13.264 s at
  the local proxy. A fragments list from the first instance succeeded
  while notifications were pending. Chrome sent a second notifications
  request at test time 5.29 s and received the response at 5.65 s.
  This is about 2.1 s from the initial read. The backup went to the
  warm instance. The original request still ran on the server.
* The WAV save also landed on the scaling instance and took 16.37 s.
  The WebM save took 2.72 s. Neither write was duplicated. The client
  played the recording at 27.90 s. Gemini intent parsing took 3.89 s.
  Rules returned both results in 0.36 s while the first clip was
  still processing. The byte-range response matched the uploaded file.
* The cold instance began tagging while feature extraction was pending.
  The other instance had its measurements after 0.6 s. The two Gemini
  requests completed in 2.65 and 3.04 s on their first attempts.
* The cold and warm tag milestones were 37.30 and 6.28 s. The cold
  worker spent 36.9 s reaching measured features, overlapping MS-CLAP
  loading and generation. Both had measured features, BPM, key, beat
  frames, non-fallback Gemini suggestions and 1,024-dimensional vectors
  at the 58.16 s client poll.
* The compact path returned one neighbour on its first search. Lookup
  took 0.66 s, Memory 3.19 s and Producer 5.01 s. Total time through the
  decision was 8.86 s. Empty-search recovery was exercised locally,
  not triggered on this run. At 70.51 s the client observed a no-group
  decision with a rationale and two entries of hybrid evidence. The
  agent kept the reflective piano phrase and industrial pulse apart
  despite their similar tempo. The 94.28 s observation in round five
  included creating a project. These are different outcomes and starting
  conditions. The test cannot establish a general speedup or the accuracy
  of either musical judgment.
* Two session probes took 0.892 and 0.851 s. Three Fusion calls took
  0.633, 0.420 and 0.457 s without fallback. Each score matched the
  committed five weights and sigmoid within 0.00001. Missing key
  contributed zero. Audio Cosine, Role Gap and Beat Fit served their
  own results. The negative test removed session embeddings and verified
  the Rules fallback.

### Live Audiotool round trip on 00157-fuv

1. Followed the library link for the recorded synthetic pulse. The
   browser used an existing Audiotool session to open the independent
   Phantom Equator test draft. It had zero tracks at 120 BPM and no key.
2. Rules returned the single filtered recording in 0.355 s. Preview,
   accept and insert feedback succeeded. One insertion created an audio
   track and a linked project. The mirror showed one fragment and its
   session link. Opening the project selection in another tab confirmed
   that the project filter carried over to Audiotool.
3. Session encoding took 1.257 s. Fusion served both suggestions in
   0.657 and 0.667 s, reusing the session encoding on the second call.
4. Undo removed the new track, recorded the fourth feedback event and
   unlinked the project. The empty session visibly fell back to Rules.
   Closing and reopening the draft confirmed zero tracks. One additional
   synthetic sample remains in Audiotool storage. Undo only affects the
   timeline.
5. Cleanup reported two recordings, two GCS objects, twelve ranking
   requests, four feedback events and zero remaining projects for the
   second test account. The temporary Firebase login was removed.

## Regression evidence

* 599 default backend tests passed. Of the two optional model modules,
  MS-CLAP passed all six tests separately and MERT stayed disabled.
  The frontend passed 157 tests and the research suite passed 123.
  The paper checker passed 151 checks. Neither manuscript, the research
  code nor the model artifacts were edited.
* With [the slow-read fixture](README.md), the first library request
  was held for 12 s. The desktop and touch-viewport browsers displayed
  the list after 2.27 and 2.25 s. Both completed the musician workflow,
  including undo with a preserved copy. An earlier mobile run stalled
  while Chrome created its browser context. A fresh process completed it.
* The tests used synthetic audio and a simulated microphone. They do
  not cover physical mobile hardware, sustained traffic, latency
  percentiles, grouping quality or an independently deployed Vercel client.
