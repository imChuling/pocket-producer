# Round 8 · Cold audio analysis and measured pitch

2026-12-19 UTC. The starting point was [round seven](round-seven.md).
Its synthetic A3, E4, A4, E4 WebM had been labelled as a minor second.
The stored 52,460-byte browser recording was decoded locally. The new
preview measured +7, +5, −5, −7, +7, +5 semitones and just A and E.
These notes cannot establish a major or minor key.

## What changed

* The two-vCPU deployment now gives Torch one intra-op thread and limits
  OMP, MKL and Numba pools. The audio graph starts first. Librosa waits
  up to four seconds for Torch import, then warms alongside graph loading.
  Captures share the initial preflight with a bounded wait of 45 s.
  Failure releases waiting workers. Session model readiness still reports
  the state of the encoders independently of the feature preflight.
* A single native mono decode feeds a short NumPy pitch analysis, the
  44.1 kHz MS-CLAP path and the 22.05 kHz measurement path. Neither the
  pitch preview nor resampling imports librosa. The decoder uses SoundFile
  or FFmpeg via audioread, and soxr HQ with length correction. The WAV and
  WebM stereo tests compare the resulting samples to librosa at both rates.
* A 96 ms Hann window advances by 40 ms over at most 24 s. The strongest
  peak must carry enough energy and stay close to a semitone for at least
  three frames. The method rejects low coverage. It reports the first
  24 signed intervals of the longest continuous pitch run, ignoring gaps.
  Repetition refers to a pitch pattern. It cannot establish the identity
  or placement of a song section.
* Full-clip librosa CQT chroma scores all 24 major/minor hypotheses. A key
  needs scale and triad support, separation of the two thirds, and a
  margin over alternatives. A clear shared start and end pitch supplies
  a weak tonic cue. An isolated line covering the full take with fewer
  than four pitch classes can veto the estimate. A partial preview alone
  cannot veto a long recording. Estimates are heuristic.
* The original audio and measured preview go to Gemini. An eight-second
  preview timeout permits tagging without pitch evidence. Free-form
  labels, title and suggestion are checked before text embedding.
  Structured key and BPM come from measurements. Short clips have
  conservative structure hints. Generated claims about a bridge or a
  complete demo are withheld because the preview lacks arrangement
  context. The musician can still override hints. Original lyrics,
  manual edits and ranking weights are preserved. The compact agents
  receive the evidence and uncertainty instructions. Natural-language
  filters do not guarantee correct musical reasoning in every language.

## Local results

The local scheduling check alternated three fresh processes per arm.
Each loaded cached audio and text graphs and processed two copies of the
same synthetic WebM concurrently. The baseline used the previous startup
routine, previous decoder and two Torch threads. Both arms used the
current measurement code. Times start after API import. File caches
were warm and local CPU resources differ from Cloud Run.

| Local median | Prior scheduling | Current |
| --- | ---: | ---: |
| Audio encoder | 1.93 s | 1.06 s |
| Text encoder | 2.33 s | 1.49 s |
| Feature preflight | 3.73 s | 3.04 s |
| All background work | 3.73 s | 3.32 s |

The six lightweight previews finished in 0.18–0.22 s. Run the following
diagnostic from the repository root to check the pitch and key estimates
on generated notes, without cloud access.

```sh
backend/.venv/bin/python e2e/measure_music.py
```

The diagnostic covered three patterns in all 12 transpositions, with
synthetic harmonics, mild detuning, variable durations and quiet noise.
All 36 full interval sequences matched. All 12 major and 12 minor patterns
returned the intended key. All 12 repeating open-fifth patterns had
undetermined keys and detected repeats. These are controlled fixtures,
not a representative music corpus. A loud overtone, vibrato, polyphony
or syncopated accompaniment may produce wrong notes or an abstention.
There was no listener evaluation.

Regression runs passed 673 backend tests with two optional skips, 161
frontend tests, 123 research tests, six separate cached MS-CLAP checks
and 151 paper-number checks. MERT weights were not exercised. Ruff,
ESLint, TypeScript, Next.js production build and both local browser
workflows passed. The mobile run recovered a draft after network failure
and reload and showed the library in 2.26 s during a 12 s injected delay.
The desktop run recovered a dropped save acknowledgment. Both exercised
preview, insertion, undo and feedback with offline Nexus.

## Tagged cloud run

The local production build used a temporary identity adapter and a local
forwarder to Cloud Run candidate 00160-neh. Firebase sign-in on the test
harness, GCS, Atlas, text embeddings, Vertex Gemini, MS-CLAP and Audiotool
were live. Chrome recorded generated audio through MediaRecorder.
Production remained on 00144-qbb at 100%. No change was published to
the public frontend. Times below are single observations, not percentiles.

| From Cloud Run instance start | Last round 7 deployment | Round 8 deployment |
| --- | ---: | ---: |
| MS-CLAP audio | 36.52 s | 33.88 s |
| MS-CLAP text | 48.04 s | 44.76 s |
| Librosa feature preflight | 52.43 s | 47.50 s |

The deployment started at 18:26:43.715 UTC. The audio and text graphs
were ready at 18:27:17.598 and 18:27:28.472. Feature warmup finished at
18:27:31.217. Both recordings arrived during this interval. The WAV and
test protocol differed from round seven. Earlier deployments had faster
encoder times. A single deployment cannot isolate scheduling from cloud
variance or predict scale-out latency.

| Elapsed time in seconds | Cold WAV | Cold WebM | Warm WAV | Warm WebM |
| --- | ---: | ---: | ---: | ---: |
| Ingest response | 1.90 | 3.28 | 1.06 | 2.52 |
| Pitch evidence from background start | 0.30 | 0.64 | 0.14 | 0.21 |
| Gemini audio call | 3.05 | 3.80 | 35.21 | 1.90 |
| Tags persisted from background start | 30.39 | 23.66 | 36.36 | 2.96 |

Stages overlap. In particular the pipeline joins the feature worker
after tagging, so its log timestamp cannot measure standalone DSP time.
The slow warm WAV spent 35.21 seconds waiting on Gemini. No latency
guarantee follows from the fast WebM. A probe during graph loading
returned 503 in 0.621 s. A first warm notifications request showed 500
in Chrome and recovered to 200. The only 5xx in this revision's Cloud Run
request log was the loading probe. The cause of the browser 500 is unknown.

Both runs dropped the first successful WebM acknowledgment. Receipt
lookup took 0.467 s in each run. Replays returned 202 for the same bytes
and 409 for different audio under the same ID. Each account held exactly
two fragments with 1,024-dimensional audio vectors. Playback and range
reads worked.

## What the measurements established

* The four-second WAV had A3, C4, E4, A3, D4, B3, E4, A3.
  Both runs returned +3, +4, −7, +5, −3, +5, −7 and A minor.
* The WebM had A3, E4, A4, E4 repeating. Both runs returned
  +7, +5, −5, −7, +7, +5 and no key. The UI displayed both traces.
  Both clips received melodic_motif without invented lyrics or a
  verse/chorus label. Neither test validates full-song segmentation.
* The WAV had 120 attacks per minute. Librosa reported 39.8 BPM in both
  runs, reproduced locally in measure_music.py. The WebM returned
  123.0 BPM. Attack rate alone cannot resolve metrical level. The wrong
  separation for these fixtures can mislead grouping. A synthesized tone
  was described as a clean electric guitar. A title suggested an ascent
  despite a mixed contour. Generated prose remains fallible.
* Cold search took four attempts and 7.01 s. Memory and Producer took
  2.40 and 6.43 s and created a shared project with hybrid evidence,
  next action and rescue score. Warm search, Memory and Producer took
  0.65, 1.85 and 4.24 s. They declined grouping, citing tempo and mood.
  The WebMs varied in length (3.24 and 3.30 s). Grouping consistency is
  unresolved.
* Cold intent parsing timed out. The endpoint returned the raw fallback
  after 10.78 s and the strict run failed its parsed-intent assertion.
  Rules still returned results. The repeat recorded this check separately
  and returned structured intent in 0.269 s, possibly cached.
* Six direct Fusion requests across the two runs used the deployed five
  weights without fallback (0.405–0.666 s). Recomputed scores agreed
  within 0.00001 and the key signal stayed zero. Audio Cosine, Role Gap,
  Beat Fit and intentional fallback with missing audio also passed.

The real DAW check started from the warm Library. In the dedicated
120 BPM draft, Rules returned a playable suggestion. Preview, stop and
insert added one audio track. With that audio, Fusion served the ranking
in 0.655 s at the API. The linked project displayed the fragment and
its return link selected the project audio in Session. Undo removed the
track, unlinked the project and emitted feedback. The empty session
displayed the Rules fallback. Closing and reopening confirmed zero tracks.
One generated sample remains in Audiotool storage by design. Both test
logins, four Pocket Producer fragments and four GCS files were removed.

## Usage

The project metrics from midnight UTC through approximately 18:33 UTC
gave an estimated USD 2.41 before free allowances for allocated CPU and
memory, regional builds and Gemini tokens. A USD 0.40 planning allowance
for metric lag, idle shutdown, audio token rates and other charges brings
the estimate with reserve to USD 2.81. There was no settled billing export
or hard spending cap. No further inference or deployments were scheduled.
