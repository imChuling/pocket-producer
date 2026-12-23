# Musician workflow in Chrome

See [Library and Projects](../docs/library-first.md) for the current 14-case suite.
The two hybrid cases upload one lyric and four recordings through the local ingestion API,
then use Chrome to check project membership, listening, mix persistence and WAV timing.
Agent replies are scripted. Audio analysis, project writes and WAV export run locally.
The historical round notes below refer to their respective code versions.

[Round nine](round-nine.md) describes the rhythm checks, intent deadlines
and comparison of repeated grouping decisions.

Run from the repository root with the backend environment, the frontend
dependencies, Chrome, Node, FFmpeg and uv installed. The two extra Python
packages live in a temporary directory and do not change the app's dependencies.

```sh
test_deps="$(mktemp -d)"
uv pip install --python backend/.venv/bin/python --target "$test_deps" playwright mongomock
PYTHONPATH="$test_deps" backend/.venv/bin/python e2e/musician_flow.py
PYTHONPATH="$test_deps" backend/.venv/bin/python e2e/musician_flow.py --mobile
PYTHONPATH="$test_deps" backend/.venv/bin/python e2e/musician_flow.py --slow-read
PYTHONPATH="$test_deps" backend/.venv/bin/python e2e/musician_flow.py --lost-receipt
```

Both runs build a temporary Next.js app, launch FastAPI on loopback and
use Chrome's MediaRecorder with a synthetic microphone. The test exercises
upload validation, librosa analysis, fallback tagging, library playback,
seeking, Rules ranking, preview, insert, project links, undo and feedback.
It checks the Nexus document before upload acknowledgment and after undo,
including the position of a musician's copy.

The desktop run opens the linked project in another tab. The mobile run uses
a 390 × 844 touch viewport. It drops the first upload, reloads the page
and recovers the take from IndexedDB before retrying. It also checks skip,
recovery of skipped fragments and a refused sample upload before retrying.

On desktop, --lost-receipt delivers the upload to FastAPI and drops the
202 response. Chrome must recover from the receipt, play the recording and
finish the session. Both tests check for exactly one stored object, receipt
and fragment. See [round seven](round-seven.md) for the live checks.

With `--slow-read`, the local backend holds the first fragments list for 12 s.
Chrome must display the library using one backup read within 7.5 s and
continue through the same musician workflow. Combine it with `--mobile`
to check the touch layout. See [round six](round-six.md) for the distinction
between this controlled delay and real Cloud Run scale-out.

The fixture replaces Firebase identity, cloud object storage, MongoDB,
Gemini and text embeddings. It uses an offline Nexus WASM document with a
simulated project list and upload acknowledgment. No real OAuth consent,
sample publication, cloud inference, automatic grouping, hardware microphone
or physical phone is required. The test does not measure listener preference
or production latency.

## Checking pitch and key

Run `backend/.venv/bin/python e2e/measure_music.py` offline. The
[round eight results](round-eight.md) separate the controlled melodic
patterns from real-time cloud latency and Gemini output.

## Measuring an idle service

See the [round four baseline](cloud-check.md) and [round five results](round-five.md)
for the tested revisions, real Audiotool session and grouping timings.

Run the read-only probe against the intended origin. It can wake a billed
instance. It sends no identity, recordings or ranking requests.

```sh
backend/.venv/bin/python e2e/readiness.py "$SERVICE_ORIGIN"
```

The first line gives the UTC start time. Each JSON record has elapsed and
per-request wall times in seconds. A typical progression is MongoDB ready,
then audio (`clap`), then text (`clap_text`) with Fusion registered. For
older revisions without a text status, the probe stops at audio. A failed first DB
ping is retried. The script stops after a bounded visit. Its five-second
polling interval limits the precision of first-observed readiness.

For a cold measurement, confirm a new instance in the revision's startup
logs. A new browser tab alone cannot establish this. Distinguish deployment
rollout from an autoscaling start after idle. A successful probe checks
registration and warmup. Verify inference separately with synthetic audio,
the served model ID and the fallback flag.

`backend/deploy/deploy.sh --candidate` builds and tags a revision without
moving user traffic. It prints the probe URL and checks the tagged revision
for MongoDB, CLAP and Fusion together. Cloud Run can keep traffic pinned
after a no-traffic deploy. Inspect traffic before a later release. The
script fails if the new revision and probe target disagree.
