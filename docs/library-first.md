# Library and Projects

A fragment is a recording or a piece of text. A project is a collection of fragments that could become a song. The Library keeps fragments that have no match. The application does not require a DAW session to form or hear a project.

## What runs

- Capture saves the fragment before background processing. For recordings, measured features and audio embeddings depend on successful decoding and the configured encoder. Text uses the text pipeline. A stored text embedding is required for the grouping pass. Failed or incomplete analysis can be retried.
- The hybrid configuration in `backend/deploy/cloudrun.env.yaml` uses Memory and Producer for grouping. They see neighbors and supporting Fusion evidence. A decision can create a project, join one or leave a fragment alone. Without the grouping environment setting the default is the agent path without hybrid scores. A note can still trigger explicit regrouping.
- **Check ungrouped fragments** reuses stored analysis. It scans eligible documents in pages of 100, checks ownership and membership again before each decision and skips work already in progress. It counts missing embeddings separately. This action can call external services on a connected installation. It is not a reset.
- **Listen together** works on ordinary projects with two or more playable recordings. Lyrics and other takes stay in the project. A project stores one mix. Changing the pair and saving replaces that mix. Concurrent writes use a revision check. Audiotool session mirrors have their own playback path.
- **Together** previews and exports up to ten seconds. **In turns** plays up to ten seconds from each take with a 350 ms pause. This mode ignores pitch and timing adjustments. A fixed start offset preserves the spacing of events inside a take. The original audio stays intact. This does not infer performer intent, estimate the correct rubato or guarantee harmonic agreement.
- Audiotool remains an optional path. Undo removes the placement from the timeline. An uploaded sample can remain in the service.

## Research boundary

Optional local auditions use `POCKET_GROUPING_MODE=hybrid` with `POCKET_ENABLE_CLAP=1` and the private `POCKET_SKETCH_WEIGHTS` and `POCKET_PART_MATCH_WEIGHTS` paths. They are separate from agent grouping. The archived `model_first` switch bypasses automatic grouping for research reproduction. Do not select it for the normal workflow.

Where a harmony comparison is available, listen to Original first. Suggested can shift pitch and move the start. No local tempo curve is applied to new hybrid mixes. Choices are opt-in, device-local and reversible. A listen alone is neutral. No result here establishes a gain in musical taste prediction or real-world matching accuracy. The original report, ISMIR results and deployed weights remain separate from these controls.

## Offline verification

Use the dependencies and local inputs in [the R25 reproduction notes](release-r25.md). Run from the repository root with a fresh log directory and the Python environment containing the test dependencies. Ensure `mongomock` and Playwright are available. The Chrome suite also needs the locally cached MS-CLAP model, sample previews and feature directories. Do not point tests at a live backend.

```sh
export OUT="$(mktemp -d)"
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 NEXT_TELEMETRY_DISABLED=1
bash e2e/rc-verify.sh core
bash e2e/rc-verify.sh models
bash e2e/rc-verify.sh browser
```

The 14 browser cases cover capture and recovery, automatic grouping and rescanning, instrument comparisons, playback, saved mixes, optional session insert and undo. The two hybrid tests use a local API and scripted agent decisions with real local audio features and Fusion scoring. They check eight successive note intervals in an exported synthetic take against the original within 3 ms after a 340 ms entrance shift. This tolerance applies only to this fixture. Identity, storage, the database and external services are simulated. The checks do not measure cloud latency or real-world grouping quality.
