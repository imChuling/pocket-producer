# Pocket Producer · R25 RC1

Local freeze tag `r25-rc.1`. The tagged tree contains the application, offline research code, tests, public model artifacts, frontend lockfile and Nexus patch. The release folder keeps the exact commit ID, environment inventory, SHA-256 lists and private checkpoint and feature archives separately. No migration, production deployment or remote inference is part of the freeze.

## What ships

| Area | Boundary |
| --- | --- |
| Capture → Library | Recover pending recordings, reconcile lost receipts, play while analysis continues, retry slow reads. |
| Library → Projects | In the local experiment, listen before confirming an edit. A failed search keeps the previous version and its listening state. The model may decline to adjust timing. |
| Sketch mix | Play up to ten seconds. Change balance, pitch, start, phrase following and loop. Save mix persists the settings. Revert changes restores the last successful save in this view. Uncommitted changes and waveform markers are temporary. A failed save leaves the draft available for retry. |
| Audiotool | Optional session retrieval, preview, insert and undo. Undo affects timeline placement. An uploaded sample can remain in the external service. |
| Learning | Device-local, opt-in comparisons. A playback alone is neutral. No automatic retraining of the production ranker. No musician study is claimed. |

The [reported configuration](../README.md) retains agent grouping and deployed Fusion weights. Keep `POCKET_GROUPING_MODE`, `POCKET_PART_MATCH_WEIGHTS` and `POCKET_SKETCH_WEIGHTS` unset there. [R25](../e2e/round-twenty-five.md) is a separate model-first audition experiment. R25 preserved more simulated pickups and moved fewer incorrect entries. Ordinary offset recovery stayed at 9 of 41. Some joint corrections and isolated pitch tests regressed. Confirm by ear. No automatic replacement of a recording.

## Restore and verify

Use a new empty directory. Keep the local archives private. The feature archive contains derived research inputs and source metadata with separate usage terms. No login, cloud credential, listener vote database, licensed audio collection, installed dependency tree or model hub cache is bundled. Use the same local dependencies and licensed datasets as the original run. See [data credits](../DATA_CREDITS.md).

```sh
set -eu
# Start in the release folder.
RC="$PWD"
shasum -a 256 -c SHA256SUMS
WORK=$(mktemp -d)
cd "$WORK"
tar -xzf "$RC/source.tar.gz"
tar -xzf "$RC/checkpoints.private.tar.gz"
tar -xzf "$RC/features.private.tar.gz"
for name in source checkpoints features; do
  shasum -a 256 -c "$RC/evidence/$name.sha256"
done
```

The source archive extracts directly at the root. For an existing local installation, set `APP` to the absolute path of the original checkout and `TEST_DEPS` to the isolated Python directory containing Playwright and mongomock. If those tools are installed in the interpreter, leave `TEST_DEPS` empty. Chrome, Node, FFmpeg, libsndfile and the local MS-CLAP and tokenizer caches are required. Use pnpm with the frozen lockfile and workspace patch for a fresh install. The local restore can reuse the matching installed modules. The Python package inventory in the release folder records the tested environment, including optional research packages.

```sh
export PY="$APP/backend/.venv/bin/python"
export PYTHONPATH="${TEST_DEPS:-}"
ln -s "$APP/frontend/node_modules" frontend/node_modules
ln -s "$APP/research/data/fsld/previews" research/data/fsld/previews
export OUT=$(mktemp -d)
bash e2e/rc-verify.sh core
bash e2e/rc-verify.sh train
bash e2e/rc-verify.sh models
bash e2e/rc-verify.sh browser
```

The four external COCOLA tests require the [separate checkout and checkpoint](../research/README.md) at `../../cocola` relative to the restored repository. If restoring into a temporary directory, choose a nested work directory and place the existing checkout or a symlink two levels above it. The core check uses the source available locally. On a restored public tree private TeX checks skip. Run the complete paper check in the original checkout with the submission files present. The training check regenerates R25 from R24 and compares bytes. Numeric libraries and CPU architecture can affect exact reproducibility. The browser suite runs twelve serial isolated production-mode builds and Chrome scenarios on loopback. It uses simulated identity, database, storage, Gemini and Audiotool services, local Nexus WASM and a synthetic microphone. Browser runs replace the online font loader. They do not establish live latency, device performance or authentication.

For the additional four-input audio and listening-room test, provide the verified MUSDB18-HQ archive as `MUSDB_ZIP` and access to the original local listening packet. To regenerate the packet, follow [round sixteen](../e2e/round-sixteen.md) with `features/fsld16` as the fs directory, `features/songs.json` and `.local-models/sketch-v1-calibrated.json`.

```sh
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
export PYTHONPATH="$PWD/backend:$PWD/e2e:${TEST_DEPS:-}"
export POCKET_PART_MATCH_WEIGHTS="$PWD/.local-models/part-match-v1.json"
export POCKET_SKETCH_WEIGHTS="$PWD/.local-models/sketch-25-intent.json"
"$PY" e2e/sketch_flow.py "$APP/.local-models/round16-listen" "$MUSDB_ZIP"
```

## Recovery

Use [the local mode instructions](../e2e/round-twenty-five.md) for interactive experimentation. To compare R24, point only the sketch variable to `.local-models/sketch-24-phrase.json` and restart the isolated backend. To restore the reported default behavior, unset all three switches and restart. Do not rewrite saved projects or replace the production Fusion file. To recover the code independently of the working tree, extract the verified source archive or use `git worktree add --detach ../pp-r25-review r25-rc.1` from the original repository with an unused destination.

Start any future work on a new branch or copy. Keep fixes to this candidate distinguishable from the frozen revision.
