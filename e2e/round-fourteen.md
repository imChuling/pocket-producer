# Round fourteen · cross-role audition before the DAW

This is an opt-in branch of the product, kept separate from the submitted report and ISMIR evaluation. No ranking weights, thresholds in the previous grouping modes, published numbers or traffic assignments were updated.

## Run locally

Use an isolated database and bucket. Set `POCKET_GROUPING_MODE=model_first` and `POCKET_ENABLE_CLAP=1` before backend startup. The frontend reads the mode from the server. Use the deployed Fusion artifact and locally available MS-CLAP model or graphs. Returning to the previous configuration leaves existing user data in place. Experiments should not share a live library with workers running the original grouping policy.

1. Capture two distinct recordings with varying attacks and pitched content. Use at least six seconds per part. Audio decoding, pitch evidence, beat frames and MS-CLAP begin independently of Gemini. An unfinished audio vector may appear after the recording becomes playable. Try the search again once analysis finishes.
2. In Library choose **Find what fits**. The search uses the latest 100 other eligible recordings of this owner. It rechecks weak or missing role evidence using a ready, local prompt probe. Edited tags have priority. Without edits, legacy generated tags are excluded from pair scoring. Onset correlation is measured within ±1.25 s. Harmony lift compares synchronous pitch-class agreement with the unordered mean at that lag. BPR Fusion contributes a third equal rank. The first two slots prefer contrast in vocal evidence, and remaining slots rank the unused candidates again. An absent voice label does not establish accompaniment. Raw measurements have different units and are not probabilities.
3. **Play together** starts the originals on one Web Audio clock at their original speeds, up to the shorter duration or ten seconds. **Keep separate** closes suggestions without training or persisting a rejection. **Create project** rechecks the shortlist, ownership, readiness and existing membership. The shared MongoDB transaction writes membership, then score refresh runs independently. A stale or repeated confirmation returns 409. The saved project plays from its two member IDs even if the shortlist changes. Solo and balance controls affect preview only.
4. Optionally open **Try project audio in Audiotool**. Rules remains the default. **Cross-role fit** uses the actual shared grid and existing session audio with the session Fusion calculation. The panel excludes the IDs just inserted in this open session for this model. Lack of usable beat or audio evidence triggers a visible Rules fallback. No inferred lag is used for insertion.
5. Text-only intake may ask Gemini for a title and descriptive fields. Creative intent can expand text tokens. Neither path sets measured tempo or key in this mode. The text-only Voyage ranker, agent grouping, scan and reset are disabled in the experiment. Production retains its existing modes.

## Reproduction

Use the backend research environment, local weights, FFmpeg, mongomock, requests, Playwright with Chrome and installed frontend dependencies. The browser harness runs in a temporary Next production build. All test uploads are synthesized. The archive test only reads local training audio.

```sh
HF_HUB_OFFLINE=1 python e2e/model_first_flow.py
HF_HUB_OFFLINE=1 python e2e/model_first_flow.py --browser
HF_HUB_OFFLINE=1 python e2e/model_first_flow.py --browser --mobile
python e2e/musician_flow.py --lost-receipt
python e2e/musician_flow.py --mobile --slow-read
HF_HUB_OFFLINE=1 python e2e/mixed_library.py /path/to/musdb18hq.zip
```

Local tests replace Firebase, MongoDB and object storage. The simulated transaction calls its body once. It cannot verify Atlas isolation, conflicts or production recovery. The regular musician flow uses the offline Nexus document. The separate live draft test is manual and requires a dedicated empty draft. Undo leaves an uploaded sample in Audiotool.

## Checks on 19 December 2026 UTC

- Backend 809 passed, two optional modules skipped. Six real cached MS-CLAP tests passed separately. MERT was not run. Frontend lint, types, 168 tests and isolated production builds passed. Research and complementary-retrieval tests passed 127 checks. The paper ledger passed 151 checks.
- Real local encoder and API, synthetic WebM and WAV. Each accepted take survived a replay with the same ID and rejected changed bytes with 409. Both stored 1,024-dimensional audio vectors and beat frames. The synthetic notes received melody and bass hints. After explicit role edits, either direction found the other part. The test also verified cross-owner exclusion, self-pair rejection, confirmation replay protection, project reads, and guards against scan and reset.
- The separate desktop and mobile Chrome runs uploaded both files **without editing tags**, auditioned the pair, interrupted playback, created one project, tried both solos and center, refreshed and played again. The intake tagger and Voyage mocks recorded zero calls on those audio paths. The standard desktop lost-receipt and mobile offline/slow-read flows passed through recording, preview, insert, duplicate, undo and feedback.
- A local build with the real Audiotool client opened a dedicated empty 120 BPM draft. From the two-fragment project, Rules offered both parts. Preview, insert of one synthetic lead, cross-role retrieval of the piano, undo, empty-session fallback and reopen at zero tracks succeeded. Preview, acceptance, insertion and undo all had verified exposures. One source project remained after the mirror cleared. The reported cross-role server scoring time was 4 ms on a warm local request, excluding audio transfer and encoding. This single observation cannot establish production latency. The later independent project-player and storage refactor were rechecked locally with no further upload.


## Mixed-library diagnostic

Six consecutive blocks of 16 MUSDB18-HQ **training** songs. The same 96 songs informed earlier work. For each song select the most energetic 20 seconds of vocals on a one-second grid. Use the vocals and mixture minus vocals, cut into consecutive 10-second halves. Each of the first 32 clips in a block queries all 32 clips of either half, excluding its own song-role ID. The later-half run also excludes its own-role continuation. This leaves 31 candidates before role filtering. Each direction has 96 queries. The target is the opposite stem of the same song. No alignment labels, song IDs or target positions are passed as scoring features. Ties resolve by string ID. The ID order is deterministic and the diagnostic did not randomize it. The paired directions and negative pools share songs.

| Input and policy | Aligned top 1 | Aligned top 3 | Adjacent half top 1 | Adjacent half top 3 |
|---|---:|---:|---:|---:|
| No roles | 13 | 40 | 8 | 29 |
| Probe, initial two-label priority | 22 | 45 | 15 | 38 |
| Probe, revised shortlist | 66 | 91 | 54 | 74 |
| Given roles, revised shortlist | 67 | 109 | 55 | 85 |

Counts out of 192 in each column. The two-label control prioritizes explicit complementary roles and ranks globally. The revision changes both eligibility for a priority slot and the comparison pool. All conditions reuse the frozen BPR weights. The diagnostic cannot attribute the gains to Fusion, training, or a particular cue. With supplied roles, the role filter generally removes 15 same-role candidates. The effective pool is smaller. As a reference, a uniform draw of three from 31 has a 9.7% hit rate versus 18.75% from 16.

| Block, 32 queries each | Initial aligned | Revised aligned | Initial adjacent | Revised adjacent |
|---|---:|---:|---:|---:|
| 1 | 9 | 13 | 4 | 13 |
| 2 | 10 | 20 | 4 | 10 |
| 3 | 6 | 18 | 10 | 12 |
| 4 | 4 | 8 | 6 | 7 |
| 5 | 9 | 18 | 7 | 18 |
| 6 | 7 | 14 | 7 | 14 |

The local probe labelled 190/192 vocal windows as vocal and none of the 192 backing windows as vocal. Among backing windows 105 had no confident label. These observations motivated changing the shortlist **on these same songs**. All six blocks moved in the same direction, but this is exploratory. In the absent condition the original partner was removed. Each revised condition still returned suggestions on 192/192 searches. This is a retrieval system with no calibrated rejection threshold. Other songs could be usable. The experiment supplies no judgments about their musical value.

The [earlier known-role study](complementary-retrieval.md) used 16 opposite-role candidates, a one-second offset, fractional ties, and different rank combinations. Its percentages cannot be substituted for these or for an automatic-matching score.

## Cost boundary

The read-only monitoring snapshots at the start and end were identical for aggregate CPU, memory, builds, Gemini and service traffic. The prior [round eleven estimate](round-eleven.md) already reached USD 3.03061 before credits using aggregate text rates. Neither the prior estimate nor the unchanged counters establish the invoice. No paid inference, Cloud Run wake-up, build or deployment was requested in round fourteen. Production stayed on 00144-qbb with 100% traffic and the previous tagged candidate stayed on 00163-key. Neither contains this experiment.
