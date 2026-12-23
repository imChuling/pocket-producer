# Library-first release

The local tag `library-first-v1.0.0` freezes the existing capture, library, project and optional Audiotool workflows. See [Library and Projects](library-first.md) for behavior and [R25](release-r25.md) for the earlier research configuration.

The default grouping decision stays with Memory and Producer. Hybrid mode uses Fusion as supporting evidence. Project Fit and its cross-section calibration are optional local experiments. No new model is activated by this release. Session ranking, source audio, timing and UI behavior are unchanged by the packaging work.

## Restore and check

1. For the original freeze, use the tag if available or commit `7ea536e` in the original repository. A source archive can be extracted without Git. Current documentation includes later setup corrections.
2. Follow the [clean checkout instructions](../README.md#verify-a-clean-checkout) and [production build check](../VERIFICATION.md#frontend-production-build). The public tests use local substitutes. A connected app requires your own service configuration.
3. For extended acceptance tests, install the [additional dependencies](release-r25.md) and follow the [offline verification steps](library-first.md#offline-verification). The optional COCOLA tests require a sibling checkout and checkpoint. Paper text checks require a separately held copy of the manuscript.

## Source distribution

From a clone containing the original freeze, export tracked files with `git archive --format=tar.gz --prefix=pocket-producer/ -o ../source.tar.gz 7ea536e`. Use `HEAD` instead to include subsequent documentation fixes. Inspect the file list before sharing. Keep personal recordings, owner exports, local checkpoints, licensed research inputs, credentials, manuscript sources, private logs and full-history bundles outside the distribution.

The tag records local verification. It makes no change to a hosted application or to published results.
