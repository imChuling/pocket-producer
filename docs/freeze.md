# Library-first release

The local tag `library-first-v1.0.0` freezes the existing capture, library, project and optional Audiotool workflows. See [Library and Projects](library-first.md) for behavior and [R25](release-r25.md) for the earlier research configuration.

The default grouping decision stays with Memory and Producer. Hybrid mode uses Fusion as supporting evidence. Project Fit and its cross-section calibration are optional local experiments. No new model is activated by this release. Session ranking, source audio, timing and UI behavior are unchanged by the packaging work.

## Restore and check

1. Check out the tag in a clean directory or extract its source archive. Use the committed frontend lockfile and the Nexus patch. Set up the backend and research dependencies as described in [Verification](../VERIFICATION.md).
2. Use the example environment files as templates. Supply credentials through an authorized local environment only for normal use. The offline tests use local substitutes and do not need a live account.
3. Run `bash e2e/rc-verify.sh core` and `cd frontend && npm run build -- --webpack`. For model and browser tests, follow the input and environment instructions in [Library and Projects](library-first.md). The optional COCOLA tests need the sibling checkout and checkpoint. Paper text checks require a separately held copy of the manuscript.
4. Keep personal recordings, owner exports, local model checkpoints, licensed research inputs, credentials, manuscript sources, private logs and full-history bundles outside distributable archives. Export source only with `git archive --format=tar.gz --prefix=pocket-producer/ -o ../source.tar.gz library-first-v1.0.0`.

The tag records local verification. It makes no change to a hosted application or to published results.
