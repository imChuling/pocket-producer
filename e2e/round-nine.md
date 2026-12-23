# Round 9 · Rhythm evidence and bounded Gemini calls

2026-12-19 UTC. This builds on [round eight](round-eight.md). The submitted
report, ISMIR source, evaluation protocol, Fusion weights, key mask and
two-second ranker timeout are unchanged. Existing recordings are not
automatically reprocessed. A new or reanalyzed recording can now have an
unknown tempo, which can affect its ranking under the existing missing-value
convention.

## Reproduce the rhythm check

Run `backend/.venv/bin/python e2e/measure_music.py` from the repository root.
The script checks 36 melodic fixtures and recreates the problematic four-second
A minor WAV, including 16-bit quantization. Its seven observed attacks are
about half a second apart. Librosa found just two beats. The tracker returned
39.8 BPM while attack spacing suggested 119.3 attacks per minute. Both numbers
are retained under audio_features.rhythm. The top-level BPM stays unset.

Confidence describes support for the tracker grid. It is a heuristic, not a
probability. A stable attack train needs at least five attacks and 85% of gaps
near the median. If the measured attack rate disagrees with the tracker by
more than 8%, the result is ambiguous. Otherwise, medium support requires
at least four tracker beats and nearby attacks for at least 70% of them.
High support requires a regular pulse, at least eight beats and 85% coverage.
Low and ambiguous readings do not supply a tempo. A click, a subdivision and
a musical beat need not coincide. Dense percussion, swing, tempo changes
and syncopation still need musician evaluation.

| Clicks per minute | Published tracker estimates in BPM |
| --- | --- |
| 60, 75, 90, 100, 110 | 60.1, 76.0, 89.1, 99.4, 107.7 |
| 120, 140, 150, 160 | 117.5, 143.6, 152.0, 161.5 |
| 180 | Withheld. Tracker 89.1, attack rate 179.9 |

These are clean clicks. All nine published estimates were within 5% of
the generator. Silence, noise and a drone were withheld. The noise alone
had a tracker estimate of 161.5 BPM. A synthetic 120 BPM swing fixture
returned 117.5 BPM with medium support. This does not establish accuracy
on real performances.

## Waiting, recovery and grouping

* Audio tagging gets one call, including a deadline for client acquisition.
  Short takes and takes lacking a duration get 12 seconds. Longer takes over
  30 seconds get 30 seconds. Text gets 20 seconds. SDK retries are disabled
  for these calls. Measured fallback tags remain available. A timeout can
  lose a generated title or transcript. A local timeout does not guarantee
  cancellation or reversal of billing at the provider.
* Search shares concurrent requests for the same normalized text per process.
  The Gemini transport timeout is 3.5 seconds. The endpoint gives quota and
  parsing 4.5 seconds together after authentication. An explicit, unqualified
  BPM can survive provider failure. Otherwise raw search remains available.
  The browser aborts obsolete requests and uses a six-second timer after the
  typing pause. A late reading applies to the next search and leaves an
  ongoing preview alone.
* Memory can compare successive signed intervals across transpositions and
  similar attack rates. Missing tempo means unknown. On short instrumental
  recordings the compact summary omits generated moods and titles while
  retaining user edits, measured evidence and tags. Other context such as
  Fusion evidence can still contain titles. Neither a matching pulse nor a
  Fusion score forces a group. The compact Memory turn has ten seconds and
  the two model turns share twenty seconds, excluding retrieval. A timeout
  records no decision. Complex edits and existing projects still use the full
  agent workflow. These limits are not a deadline for the entire pipeline.

## Local verification

710 backend tests passed and two optional modules were skipped. The cached
MS-CLAP suite subsequently passed six checks. MERT was not run. The frontend
passed 164 tests, ESLint, TypeScript and a production build. Research passed
123 tests and the paper consistency checker passed 151 checks. The desktop
browser recovered a dropped receipt. The mobile run recovered a draft after
a reload and bypassed a delayed library read in 2.26 seconds. Both tested
preview, insertion and undo with offline Nexus, including keeping a copy.

## Cloud candidate 00161-fif

A local production build with an isolated identity adapter forwarded
requests to a tagged Cloud Run revision. Two temporary Firebase accounts,
Atlas, GCS, Voyage, Vertex Gemini, MS-CLAP and Audiotool were live. The
public frontend was unchanged. All production traffic remained on 00144-qbb.
The candidate was configured for one instance. Logs showed two instance
starts during deployment, a rollout and an autoscaling event. No load test
or further deployment was run. These are individual observations.

The first run uploaded a synthesized A minor WAV through Chrome, then
captured a synthesized microphone through MediaRecorder. The second
account uploaded the same WAV and the exact browser WebM via the API.
A byte comparison verified the downloaded 52,460-byte WebM. In both runs,
the WAV was marked ambiguous (39.8 BPM versus 119.3 attacks/minute).
The WebM was low confidence (123 BPM, 121.1 attacks/minute) because of
insufficient beat support. Both published tempos were null. Am and unknown
key, both signed pitch sequences, both motif hints and both sets of tags
agreed across runs. The UI showed the uncertain tempo explanations.

| Measurement in seconds | Cold | Warm |
| --- | ---: | ---: |
| Ingest WAV / WebM | 1.43 / 7.05 | 1.40 / 2.29 |
| Gemini audio call WAV / WebM | 2.48 / 6.44 | 2.13 / 2.62 |
| Background tags persisted WAV / WebM | 33.94 / 23.41 | 3.13 / 3.85 |
| Gemini intent endpoint, distinct prompts | 1.74 | 1.28 |
| First Rules request, end to end | 8.33 | 0.31 |
| Three Fusion API calls | 0.720, 0.574, 0.425 | 0.691, 0.422, 0.471 |

Cold readiness took 12.04 s at the client. An early embedding probe
returned 503 in 0.645 s during loading. The two-second ranking guard
covers the ranker computation, not all network, authentication, queueing
or logging time. The slow Rules request returned without fallback. Its
precise bottleneck was not isolated. WebM server acknowledgment was
dropped intentionally. Receipt lookup took 0.486 s. A replay returned the
original ID and 409 was returned for a different payload under the same ID.

Six Fusion results agreed with recomputation from five deployed weights,
with zero key signal. Audio Cosine, Role Gap, Beat Fit and the empty-context
fallback ran in each account. In Chrome, Rules appeared before the intent
chips. Preview, stop, insert, session embedding, Fusion, project mirroring
and the return link worked in the dedicated 120 BPM draft. The Fusion
request with actual session audio took 0.643 s at the API. Undo unlinked
the project. Rules fallback was visible and reopening confirmed zero
tracks. One synthetic Audiotool sample persists. Both logins, four audio
objects, four fragments and the generated project were removed from the
test accounts.

## Grouping discrepancy and local correction

The cloud grouping consistency check **failed**. The cold run produced
two no_group decisions, one in each direction. One explanation was in
French despite no language cue. On the warm replay, the compact Producer
proposed a project at 18:58:28 UTC. The proposal did not pass validation.
The exact rejected field was not logged. A second, full agent workflow
started calling tools at 18:58:31 and completed around 18:59:48. It created
a project. The first proposal preceded the test insert. The full workflow
overlapped insert and undo, so its input state may have changed.

The subsequent local patch in backend/agents/compact.py stops invalid,
conflicting or failed compact model calls from launching a second chain.
It logs a reason without recording rejected proposals as model votes.
Complex cases can still select the full workflow before inference. For two
unedited, wordless recordings under 15 seconds with low or ambiguous tempo,
if both have at least four measured intervals, a proposed project needs at
least two consecutive shared signed intervals. This is a conservative
validation rule for automatic grouping only. It can miss complementary
parts. Loose mode, creator edits and explicit words retain the wider policy.
No match forces grouping. The fallback explanation language is English.

A local replay decoded the same WAV and WebM through the real measurement
path and exercised both orders, three Memory relationships and both
Producer proposals with simulated model responses in ADK. All twelve
cases stayed separate. Each used two turns and only valid no_group votes
were logged. The final correction has **not** been redeployed or verified
with live Gemini. See backend/tests/test_compact_grouping.py for the
corresponding regressions, including positive and creator-edit cases.

## Usage

At 19:03 UTC the day-to-date project monitoring estimate was USD 2.64,
including allocated CPU (~0.65), memory (~0.14), regional builds (~0.19)
and Gemini (~1.66). The estimate before deployment was USD 2.45. The
remaining USD 0.36 is less than the earlier USD 0.40 contingency. The
contingency is not an incurred charge. The estimate uses the text rate
for aggregate input tokens. Audio pricing, delayed metrics, idle shutdown,
other services, credits and actual settlement can change the total.
No further paid tests were scheduled.
