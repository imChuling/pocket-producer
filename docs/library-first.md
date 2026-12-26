# Library and Projects

A fragment is a recording or a piece of text. A project is a collection of fragments that could become a song. The Library keeps fragments that have no match. The application does not require a DAW session to form or hear a project.

## Recover a recording

In this checkout, switching to another page in the app stops the microphone.
If the browser returns audio, Capture tries to keep it locally. Return to
**Capture** with the same account in the same browser. An interrupted take
goes to the Library only when you choose **Retry save**.

| What you see | What to do |
|---|---|
| **Save unconfirmed** and a message that the take is stored in this browser | Choose **Download take** for a separate file or **Retry save** to save the original take. If the server already has it, Capture can confirm the save without another upload. |
| **Keep this tab open** | Download the take now. A copy held only in memory disappears on refresh or when you close the tab. |
| The recording is in your Library but its analysis stalled | Retry analysis on the fragment. Uploading the file again can create a second fragment. |

**Discard** removes the local draft after confirmation. It cannot undo a save
that already reached the server. Clearing site data also removes local drafts.
Closing the browser or reloading during recording can prevent the final audio
from reaching Capture.

## What runs

### From Capture to the Library

Capture saves the fragment before background analysis. Audio features depend on
successful decoding and audio embeddings require a configured encoder. A text
embedding is required for grouping. See the [save and analysis stages](../ARCHITECTURE.md#capture-and-ingest).

### From the Library to a Project

Memory retrieves related ideas. Producer can create a project, join one or
leave a fragment ungrouped. The [Cloud Run configuration](../backend/deploy/cloudrun.env.yaml)
uses hybrid mode, which also supplies Fusion evidence. With no grouping
setting the agents work without that score.

A note can trigger [regrouping](../ARCHITECTURE.md#regrouping-and-reanalysis).
Existing members stay in projects with a saved mix, completed actions or
skipped actions. New ideas can still join.

**Check ungrouped fragments** reuses stored analysis. It scans eligible
documents in pages of 100, checks ownership and membership before each
decision and skips work already in progress. It counts missing embeddings
separately. On a connected installation, this action can call external services.

### Listen to a pair

Use **Listen together** in an ordinary project with at least two playable
recordings. Lyrics and other takes stay in the project.

| Mode | What you hear |
|---|---|
| **Together** | Preview or export up to ten seconds. Moving an entrance by a fixed amount preserves the spacing of events within the take. |
| **In turns** | Up to ten seconds per take with a 350 ms pause. This mode ignores pitch and timing adjustments. |

Saving a different pair replaces the project's one saved mix. A revision
check guards against concurrent writes. The original audio stays intact.
These controls cannot verify performer intent, rubato or harmonic agreement.

Audiotool is optional. Session mirrors use their own playback path. Undo
removes a timeline placement. The uploaded sample can remain in Audiotool.

## Research boundary

Optional local auditions use `POCKET_GROUPING_MODE=hybrid` with `POCKET_ENABLE_CLAP=1` and the private `POCKET_SKETCH_WEIGHTS` and `POCKET_PART_MATCH_WEIGHTS` paths. They are separate from agent grouping. The archived `model_first` switch bypasses automatic grouping for research reproduction. Do not select it for the normal workflow.

Where a harmony comparison is available, listen to Original first. Suggested can shift pitch and move the start. No local tempo curve is applied to new hybrid mixes. Choices are opt-in, device-local and reversible. A listen alone is neutral. No result here establishes a gain in musical taste prediction or real-world matching accuracy. The original report, ISMIR results and deployed weights remain separate from these controls.

## Offline verification

For microphone recovery alone, follow the [focused checks](../VERIFICATION.md#recording-recovery).
They use a synthetic microphone and need no research corpus.

For the full suite, use the dependencies and local inputs in [the R25 reproduction notes](release-r25.md). Run from the repository root with a fresh log directory and the Python environment containing the test dependencies. Ensure `mongomock` and Playwright are available. The Chrome suite also needs the locally cached MS-CLAP model, sample previews and feature directories. Do not point tests at a live backend.

```sh
export OUT="$(mktemp -d)"
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 NEXT_TELEMETRY_DISABLED=1
bash e2e/rc-verify.sh core
bash e2e/rc-verify.sh models
bash e2e/rc-verify.sh browser
```

The 14 browser cases cover capture and recovery, automatic grouping and rescanning, instrument comparisons, playback, saved mixes, optional session insert and undo. The two hybrid tests use a local API and scripted agent decisions with real local audio features and Fusion scoring. They check eight successive note intervals in an exported synthetic take against the original within 3 ms after a 340 ms entrance shift. This tolerance applies only to this fixture. Identity, storage, the database and external services are simulated. The checks do not measure cloud latency or real-world grouping quality.
