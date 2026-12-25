# Library-first release candidate

The tested code revision is `05f1a595b1ab`. It includes the project membership safeguards and confirmations before deleting fragments, comments and earlier lyric versions. See [Library and Projects](library-first.md) for the workflow and [R25](release-r25.md) for the earlier research configuration.

**Remove from project** keeps the fragment and its original recording in the Library. The app has no control to add the fragment back to that project. Check the confirmation for effects on the saved mix and project history. **Delete fragment** permanently deletes the Library item and requests deletion of its recording. The trash button is visible on touchscreens and requires confirmation.

Memory and Producer still decide grouping in the default workflow. Hybrid mode uses Fusion as supporting evidence. Project Fit and its cross-section calibration remain optional local experiments. This candidate does not change the ranking models or published research results.

## Restore and check

1. In a clone containing the tested code, use `git worktree add --detach ../pocket-producer-check 05f1a595b1ab`. The older local tag `library-first-v1.0.0` at `7ea536e` predates these safeguards.
2. Follow the [clean checkout instructions](../README.md#verify-a-clean-checkout) and [production build check](../VERIFICATION.md#frontend-production-build). The public tests use local substitutes. A connected app requires your own service configuration.
3. For extended acceptance tests, install the [additional dependencies](release-r25.md) and follow the [offline verification steps](library-first.md#offline-verification). The optional COCOLA tests require a sibling checkout and checkpoint. Paper text checks require a separately held copy of the manuscript.

## Source distribution

To include this updated guide, run the following from the repository root at the candidate checkout. The first command verifies that only this guide may differ from the tested revision.

```sh
git diff --exit-code 05f1a595b1ab HEAD -- . ':(exclude)docs/freeze.md' &&
  git archive --format=tar.gz --prefix=pocket-producer/ -o ../source.tar.gz HEAD
```

Inspect the file list before sharing. Keep personal recordings, owner exports, local checkpoints, licensed research inputs, credentials, manuscript sources, private logs and full-history bundles outside the distribution.

Local verification does not establish which version is running on the hosted application.
