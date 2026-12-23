# Round ten verification

This is an engineering diagnostic for Pocket Producer. The submitted report,
ISMIR evaluation, split, ranker implementations and learned weights are unchanged.

## Local recordings

Run from the repository root with the backend virtual environment and the
local FSLD annotations, metadata manifest and licensed previews. The default
run takes 32 previews. The additional 16 were selected after adjusting the
confidence checks. Adding the archive selects the loudest contiguous 12 s
of each isolated vocal and drum track for the first four sorted training
songs. No audio goes to a provider. Use the baked 2023 graphs to include
the optional MS-CLAP diagnostic.

```sh
export HF_HUB_OFFLINE=1
python e2e/real_music.py --musdb "$TRAIN_ARCHIVE" --graphs "$AUDIO_PT" "$TEXT_PT"
python e2e/real_music.py --check --graphs "$AUDIO_PT" "$TEXT_PT"
```

Each Freesound preview is identified by ID in the script. The local manifest
supplies attribution, pack and license. The script excludes held-out packs.
The examples include beatboxing and processed voices, direct guitar recordings,
acoustic and electric keys, sequenced and live percussion. This selection is
small and includes related clips from the same packs. The additional set is
a check on other clips, with no claim of pack independence.

A reference requires a positive tempo label with defined tempo. More than
half of retained annotations must be within 4% of the median of defined
values. Some files have one annotation. Predictions use the same tolerance
and count half and double time as errors. Of 48 previews, 32 met the
criterion. MUSDB18-HQ added eight stems without tempo references.
The previous and current paths used the same decoded inputs.

| Subset | References | Correct before → after | Wrong before → after | Withheld before → after |
|---|---:|---:|---:|---:|
| Initial clips | 23 | 13 → 13 | 7 → 1 | 3 → 9 |
| Additional clips | 9 | 3 → 3 | 3 → 1 | 3 → 5 |
| Total | 32 | 16 → 16 | 10 → 2 | 6 → 14 |

Confidence now checks periodic accents in the onset envelope when note
spacing is irregular. A rapid grid requires more cycles to rule out weak
subdivisions. The original tempo tracker remains visible in the detail view.
Among displayed estimates, 16/18 matched the references, up from 16/26.
Coverage fell from 26/32 to 18/32. Errors remain on guitar 39704 (136 vs
69 BPM) and drum loop 426034 (103.4 vs 128). These counts describe selective
prediction. Correct predictions over the entire reference set remain at 16/32.

| Family | Correct / wrong / withheld BPM | MS-CLAP four-prompt matches |
|---|---:|---:|
| Voice | 4 / 0 / 3 | 15/16 |
| Guitar | 4 / 1 / 5 | 10/12 |
| Piano and keyboards | 1 / 0 / 5 | 12/12 |
| Drums and percussion | 7 / 1 / 1 | 16/16 |

The four-prompt cosine comparison diagnoses the frozen towers locally. Family
labels come from selection metadata or track names. This comparison does
not measure Gemini tagging. Of four key estimates, two agreed with unopposed
key and mode labels and two had conflicting annotations. No reliable claim
about real-world key, interval or section accuracy follows. Synthetic major,
minor and open-fifth patterns separately exercise those safeguards.

## Operational checks

- Automatic hybrid grouping uses an atomic owner-scoped MongoDB update on
  the higher fragment ID for a single pair of unassigned audio neighbours.
  A matching snapshot in either order shares a 120 s suppression window,
  including a failed inference. The next eligible request after expiry can
  retry. Changed analyses, creator edits, profile, mode or threshold change
  the key. Empty retrieval stops after bounded retries. Explicit regrouping
  and projects with richer context retain the full workflow.
- Saved takes verify MIME type, size, user, take ID and byte digest before
  replaying the receipt. Fresh saves still validate decoded duration before
  quota and upload. Capture and Rules have dedicated workers. Exposure logging
  still finishes before the response. Background FFmpeg startup and temporary
  graph staging are enabled on the candidate. Staging trades temporary
  memory for fewer cold image reads during TorchScript loading.


## Candidate 00162-cuh

On 2026-12-19 a local production frontend with an isolated sign-in adapter
used a temporary Firebase account and the tagged Cloud Run backend. One
instance started for this rollout. The public frontend stayed unchanged.
Production stayed at 100% on 00144-qbb. The candidate used the previous
image by digest with the changed Python files overlaid and a one-instance
limit. There was no second deployment or cross-instance load test.

| Path, seconds | Prior cold run | This cold run |
|---|---:|---:|
| WAV file upload via local proxy | 1.43 | 3.01 |
| Browser WebM save via local proxy | 7.05 | 3.32 |
| WebM save, Cloud Run HTTP log | 3.78 | 2.93 |
| Same WebM replay, Cloud Run HTTP log | 3.37 | 0.35 |
| Rules after intent, client | 8.33 | 0.52 |
| Background tags persisted WAV / WebM | 33.94 / 23.41 | 23.24 / 16.40 |
| Gemini tagging WAV / WebM | 2.48 / 6.44 | 6.37 / 1.96 |
| Intent request, client | 1.74 | 1.74 |

Each column represents one rollout. Request timing relative to model
warmup differed. The first WAV upload used the ordinary file path and got
slower. Its Cloud Run time rose from 0.98 to 2.60 s. Attribution to a
specific dependency requires more measurements. WebM receipt handling
spent 0.258 s claiming, 1.467 s decoding, 0.440 s on quota and storage
and 0.531 s committing. We suppressed the successful 202 response in the
proxy. The browser recovered by receipt, replay returned the original ID,
changed bytes got 409, and the library contained exactly two clips.
A byte-range read and Capture playback succeeded.

Eight extra one-candidate Rules requests during startup took 0.484,
0.478, 0.297, 0.535, 0.407, 0.490, 0.270 and 0.269 s at the client.
All served Rules. Text graph staging took 7.374 s followed by 0.838 s
for loading. Rules responses continued during staging. CLAP audio, text
and librosa warmup took 23.42, 32.88 and 36.24 s respectively. The
early embedding request returned 503 in 0.56 s. Both later session
embeddings succeeded, including beat features and 1024-dimensional vectors.

- Gemini supplied tags for both synthetic clips and parsed a warm bass
  request at 120 BPM. Measured signed intervals matched the intended
  sequences. The first clip showed Am and uncertain tempo. The second
  showed 123 BPM with medium confidence and no key. Neither acquired a
  fabricated verse or chorus.
- Two vector lookups returned one neighbour each. The first compact call
  took 0.79 s for lookup, 3.65 s for Memory and 1.88 s for Producer.
  It returned no_group. The reverse request stopped at the database
  check. Exactly one vote was recorded. No automatic project was created.
- Three Fusion calls took 0.683, 0.444 and 0.423 s. Recomputing scores
  with the frozen five weights matched within 0.00001. The key signal
  was zero. Audio cosine, role gap and beat fit returned without fallback.
  Removing session audio caused the expected Rules fallback.
- The real Audiotool draft Phantom Equator had 120 BPM and zero tracks.
  We selected the generated WebM from Library, previewed it, inserted
  one track, retrieved Fusion recommendations and followed the Projects
  link back to the session selector. Undo removed the region and link.
  The empty session displayed the Rules fallback. Closing and reopening
  confirmed zero tracks. Preview, accept, insert and undo were acknowledged.
  The sample remains in Audiotool storage. The temporary test account,
  two GCS recordings, two library entries, 19 ranking requests and four
  feedback events were removed.

## Local follow-up

The same microphone pattern produced slightly different WebM durations
in rounds nine and ten. One tempo estimate moved from low to medium.
Although live Gemini voted no_group, forced proposals revealed four
failing cases with mixed confidence. Locally the guard now checks whether
either short preview has uncertain tempo. Both must be unedited and
wordless, both must have at least four measured steps, and the longest
common signed interval run must be shorter than two for the veto to
apply outside loose mode. This may reject complementary instrumental parts.

A local replay used the 53,426-byte WebM, generated WAV and real
measurement code with simulated model replies in ADK. Both input orders,
three relationship labels and two proposed decisions passed all 12
combinations, including a reverse request after each. Each combination
used two model turns. Only actual no_group outcomes were logged. The
mixed-confidence change is **local only**. The live test covered the
earlier guard that required both previews to have uncertain tempo.


## Regression and usage

- Backend 725 passed with two opt-in modules skipped. The separate
  MS-CLAP run with staging enabled passed six tests. MERT was not run.
- Frontend 164 passed with ESLint and TypeScript checks. The isolated
  production build succeeded. The mobile slow-read and desktop lost-receipt
  runs passed with local storage and Nexus WASM. The initial desktop
  browser stalled at page creation and was stopped before the clean rerun.
- Research 123 passed. Paper ledger 151 passed. Ruff and git diff checks
  passed. Synthetic tests returned all 24 major/minor keys and withheld
  all 12 open-fifth keys.
- At 19:35 UTC the project monitoring estimate was USD 2.709 for the UTC
  day, up from 2.675 before deployment. CPU and memory accounted for
  0.842, Cloud Build 0.198 and Gemini 1.668. Allowing a further 20 minutes
  of one 2-vCPU/4-GiB instance adds about 0.053. These are estimates.
  Monitoring delay, audio input pricing, other services, credits and billing
  adjustments can change the actual total. No further paid calls scheduled.
