# Pocket Producer

[![ISMIR 2026 LBD](https://img.shields.io/badge/ISMIR%202026-Late--Breaking%20Demo-a0b5eb?style=flat&labelColor=1a1a2e)](https://ismir2026program.ismir.net/lbd_609.html)
[![Code: Apache 2.0](https://img.shields.io/badge/Code-Apache%202.0-cfdaf5?style=flat&labelColor=1a1a2e)](LICENSE)
[![Try it](https://img.shields.io/badge/Try%20it-pocketproducer.vercel.app-ffa773?style=flat&labelColor=1a1a2e)](https://pocketproducer.vercel.app)

A vocal memo you recorded today might belong with a piano take from last month. **Pocket Producer analyzes each fragment in your Library, finds connections across recordings and lyrics, and groups related ideas into Projects.** You can listen to a pair, adjust where one part enters and decide what to keep.

[Watch the demo](https://youtu.be/MaJJVM_RI6Q) · [Try the hosted app](https://pocketproducer.vercel.app) · [Read the ISMIR 2026 Late-Breaking Demo paper](https://ismir2026program.ismir.net/lbd_609.html)

The demo and paper focus on retrieval inside Audiotool. This checkout also supports working directly in the Library and Projects. The hosted app and the [v1.0.0 snapshot](docs/freeze.md) may differ from this checkout.

## Working with fragments

1. **Capture** a recording, upload a take or type a lyric. The app saves the idea first and analyzes it in the background. You can edit its title, tags and notes.
2. **Explore the Library.** Memory retrieves related fragments and their projects. Producer can add the idea to a project, start one or leave it ungrouped. Use **Check ungrouped fragments** to revisit ideas as the Library grows.
3. **Listen in Projects.** Pick any two playable takes in a project. Try **Together** to hear the overlap or **In turns** to hear one phrase answer another. Adjusting the entrance alone preserves each take’s internal timing. Save one mix per project or export a stereo WAV. The original recordings stay intact.
4. **Continue in Audiotool** if you want to work against an open session. Review the evidence behind a suggestion, preview it, insert it or skip it. Undo removes the timeline placement. Uploaded samples can remain in Audiotool.

**Left Capture while recording?** Return to Capture in the same browser and account. If a draft appears, choose **Download take** to keep a copy or **Retry save** to send it to the Library. See [Recover a recording](docs/library-first.md#recover-a-recording) for storage limits and lost connections.

## System overview

![Capture and grouping in the Library, optional session ranking and offline training](docs/system-overview.png)

<sub>The icons in this figure were generated with GPT-6.2 Astra.</sub>

| Stage | What the system uses |
|---|---|
| Audio analysis | librosa for tempo, key, chroma and onsets. MS-CLAP for audio embeddings when enabled. |
| Search and grouping | Gemini for descriptions and the two Google ADK agents. Voyage for text embeddings. In the hybrid configuration, the agents also see a [Fusion score](backend/api/pipeline/fusion_grouping.py). |
| Session ranking | Rules by default. [Fusion](backend/ranking/fusion_ranker.py) combines mean and maximum MS-CLAP similarity, tempo, key and tag overlap. [Beat Fit](backend/ranking/beat_fit_ranker.py) compares chroma and onsets on a shared beat grid. |
| Feedback | Edits can inform later prompts. The panel logs session actions. Refitting Fusion is an offline experiment, and deployment is a separate step. |

<details>
<summary>How edits, session choices and offline training differ</summary>

![Library edits, session decisions and offline refitting](docs/human-in-the-loop.png)

<sub>The icons in this figure were generated with GPT-6.2 Astra.</sub>

</details>

## Verify a clean checkout

Run this from the repository root with Python 3.11. It checks committed research artifacts without downloads or credentials. Checks that read the manuscript skip when its source is absent.

```bash
python3.11 research/check_paper_numbers.py
```

For the local test suites, install FFmpeg, libsndfile, Node.js 24 and pnpm 11.3.0. Use pnpm so the [Audiotool Nexus patch](docs/nexus-patch.md) is applied. The commands below use a POSIX shell and require package downloads on first install.

```bash
python3.11 -m venv backend/.venv
. backend/.venv/bin/activate
python -m pip install -r backend/requirements.txt
python -m pip install pytest httpx python-dotenv matplotlib ruff==0.16.10
(cd backend && ruff check . && python -m pytest -q tests)
(cd research && ruff check .)
python -m pytest -q research/tests
(cd frontend && pnpm install --frozen-lockfile && pnpm run check)
```

See [Verification](VERIFICATION.md) for the production build with placeholder settings, optional model tests and browser checks. [CI](.github/workflows/ci.yml) runs the public checks on pushes and pull requests to `main`.

## Run locally

The connected app uses external services that may incur charges. Use your own development resources and keep credentials outside Git. The checks above work without a cloud account.

1. Copy the templates with `cp -n backend/.env.example backend/.env` and `cp -n frontend/.env.example frontend/.env.local`. Set up [MongoDB Atlas and its vector index](ARCHITECTURE.md#vector-search-index), Firebase Auth, Cloud Storage, Vertex AI and a Voyage API key. Configure Application Default Credentials with `gcloud auth application-default login`. Set `CORS_ORIGINS=http://127.0.0.1:3000` in `backend/.env` and `NEXT_PUBLIC_API_URL=http://127.0.0.1:8080` in `frontend/.env.local`. Allow this development host in Firebase Auth.
2. For audio embeddings, install the CPU audio dependencies described in the [Dockerfile](backend/Dockerfile). The backend template enables MS-CLAP. Set `POCKET_ENABLE_CLAP=0` to run without it. The default grouping path uses the agents alone. Set `POCKET_GROUPING_MODE=hybrid` to supply Fusion evidence when available.
3. From the repository root, start the API with the virtual environment active. In another terminal, run the frontend command from the same root.

```bash
(cd backend && python -m uvicorn api.main:app --env-file .env --reload --port 8080)
```

```bash
(cd frontend && pnpm run dev)
```

Open [127.0.0.1:3000](http://127.0.0.1:3000). For optional Audiotool integration, configure an OAuth client with the matching `127.0.0.1` redirect URI.

## Reproduce the paper

The [research guide](research/README.md) covers the corpus, splits, embedding generation, training, evaluation and protocol corrections. The original MS-CLAP run sampled windows from longer clips without a fixed seed, so regenerated embeddings can differ. See the [dataset hashes](research/data/fsld/README.md) and [data credits](DATA_CREDITS.md).

## Evaluation

Can a ranker recover a loop from the same Freesound pack as the query? Pack membership provides a weak training label. It cannot tell us whether a musician wants two takes in the same song.

The [corrected held-out comparison](research/README.md#held-out-uncertainty-table-1) is exploratory. Each cell gives the difference in pairwise accuracy between Fusion and cosine similarity, averaged over five seeds, with a 95% bootstrap interval.

| Negatives | LAION-CLAP | MS-CLAP |
|---|---:|---:|
| hard_similar | +2.1 pp [-1.0, +5.3] | +9.9 pp [+4.4, +15.4] |
| overall | +0.6 pp [-0.4, +1.6] | +2.6 pp [+1.0, +4.2] |

Of 121 held-out packs, 54 contributed the 323 queries in this comparison. Restricting queries to uploaders absent from training leaves 135 queries from 25 packs. The [MS-CLAP gain on hard_similar](artifacts/uploader-overlap-check/msclap.json) falls to +3.9 pp [−1.9, +10.3]. This interval includes zero. The two columns also differ in training setup and mined negatives. The default session ranker is `rules-v1`.

In [five controlled tests on MUSDB18-HQ](research/results-behavioral-v1.md), the deployed Fusion ranker passed only the tape-speed test. Across 402 pairs, Fusion preferred the original stem over a copy delayed by four beats 49% of the time. Beat-aligned chroma preferred the original 74% of the time, compared with 45% for clip-averaged chroma. These figures measure sensitivity to a controlled delay.

## Limitations

- No musician study has established the quality of these rankings or the accuracy of automatic grouping in personal libraries.
- Audio embeddings and beat features describe the opening of a take. Text search for instrumental takes depends on the generated description.
- The panel records its own actions and cannot observe later edits made directly in a DAW.
- [Project Fit and local listening experiments](docs/library-first.md#research-boundary) require additional inputs. The submitted results do not evaluate them.

## Repository guide

| Start here | Contents |
|---|---|
| [Library and Projects](docs/library-first.md) | Recover a recording, revisit ungrouped ideas and listen to a pair |
| [Architecture](ARCHITECTURE.md) · [Model card](MODEL_CARD.md) | Data flow, rankers, grouping and evaluation limits |
| [Recording recovery](ARCHITECTURE.md#microphone-recordings) · [Regression checks](VERIFICATION.md#recording-recovery) | Trace a take from the microphone to a saved fragment and reproduce interrupted saves |
| [Capture and processing](backend/api/pipeline/) · [Agents](backend/agents/) · [Skills](SKILLS.md) | Background analysis, search and grouping |
| [Frontend](frontend/src/app/) · [Pair player](frontend/src/components/fragment-card/pair-player.tsx) | Next.js pages, listening and mix controls |
| [Rankers](backend/ranking/) · [Audiotool insertion](frontend/src/lib/audiotool/insert-fragment.ts) | Session scoring, insert and undo |
| [Research](research/README.md) · [Artifacts](artifacts/) · [R25 archive](docs/release-r25.md) | Reproduction instructions, versioned measurements and earlier experiments |

## License and citation

The [Apache 2.0 license](LICENSE) covers the code. The paper is licensed under CC BY-NC 4.0. See [CITATION.cff](CITATION.cff) for the preferred citation and [data credits](DATA_CREDITS.md) for third-party terms.
