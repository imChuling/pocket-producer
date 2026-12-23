# Pocket Producer

[![ISMIR 2026 LBD](https://img.shields.io/badge/ISMIR%202026-Late--Breaking%20Demo-a0b5eb?style=flat&labelColor=1a1a2e)](https://ismir2026program.ismir.net/lbd_609.html)
[![Code: Apache 2.0](https://img.shields.io/badge/Code-Apache%202.0-cfdaf5?style=flat&labelColor=1a1a2e)](LICENSE)
[![Try it](https://img.shields.io/badge/Try%20it-pocketproducer.vercel.app-ffa773?style=flat&labelColor=1a1a2e)](https://pocketproducer.vercel.app)

Pocket Producer brings voice memos, instrumental takes and lyrics into one Library. It analyzes each fragment in the background and groups related ideas into projects. Listen to two takes together, move an entrance and keep the natural pace of each performance.

> **[Video](https://youtu.be/MaJJVM_RI6Q)** · **[Live app](https://pocketproducer.vercel.app)** · **[Paper](https://ismir2026program.ismir.net/lbd_609.html)** (ISMIR 2026 Late-Breaking Demo)

## Working with fragments

1. Record, type or upload an idea. Edit its tags or add a note.
2. In the Library, each new fragment is compared with earlier ideas. Memory and Producer can start a project, add a fragment to one or leave the idea available for later. In hybrid mode the learned Fusion score is one piece of evidence.
3. In Projects, choose two ready recordings, even when a project also contains lyrics and other takes. Save the mix or export a preview of up to ten seconds. Source recordings stay unchanged.
4. Optionally open an Audiotool session for session-aware ranking, preview, insert and undo.

[Release and restore](docs/freeze.md) · [Current local workflow and limits](docs/library-first.md) · [Archived R25 experiment](docs/release-r25.md). The video, published measurements and live app describe earlier configurations. New project controls are local until deployed.

---

## System overview

![System overview: capture, describe and group; rank for the session; offline training](docs/system-overview.png)

<sub>AI disclosure: the icons in this figure were generated with GPT-6.2 Astra.</sub>

| Part | Role |
|---|---|
| **(a) Library** | Analyzes each fragment and groups related ideas into projects |
| **(b) Session** | Ranks your library every time you ask for suggestions in Audiotool |
| **(c) Training** | Runs offline on the Freesound Loop Dataset; produces the five fusion weights the app loads |

---

## Pipeline

### 1. Capture

Four ways to add a fragment:

| Method | Limit |
|---|---|
| Record in the browser | 1 minute |
| Upload audio (MP3, WAV, M4A, WebM, OGG, FLAC) | 10 MB |
| Type a lyric or idea | saved as text |
| Import samples from Audiotool | 8 per import |

### 2. Describe

Each fragment is analyzed once in the background:

| Tool | Role |
|---|---|
| **librosa** | Tempo, key, loudness; beat-level chroma and onset frames (first 10 s) |
| **MS-CLAP** | Audio embedding (first 7 s) |
| **Gemini** | Title, tags (emotion, theme, style, song section), vocal transcript |
| **Voyage-3** | Text embedding (lyrics > transcript > generated tags) |

All generated fields can be edited. Edits carry into later analyses.

### 3. Group

Two agents (Google ADK) decide where a new fragment belongs:

- **Memory agent** -- searches existing fragments by text similarity and reads their projects.
- **Producer agent** -- picks one of three outcomes: join an existing project, start a new one, or stay standalone. Writes the project title and a suggested next step.

The agents also see an audio compatibility score and the decision a fixed threshold would produce. They make the final call; the app records agreement.

### 4. Rank for the session

With an Audiotool project open, the app reads its tempo, tracks and samples. You can also type intent ("darker, more cinematic"). Three of the nine available rankers:

| Ranker | Signals | Weights |
|---|---|---|
| **rules-v1** (default) | tempo, key, missing role, intent, tag overlap, recency | hand-set |
| **fusion-5sig-v1** | MS-CLAP cosine to session, tempo, key, tag overlap | trained offline |
| **beat-fit-v1** | chroma + onset patterns, beat by beat on the project grid | none |

### 5. Preview, insert, undo

Each suggestion shows the evidence behind its score.

- **Preview** plays the fragment.
- **Insert** places it in the timeline.
- **Undo** removes exactly the inserted material.
- **Skip** hides it for the current intent.

### 6. Human in the loop

![Human in the loop](docs/human-in-the-loop.png)

<sub>AI disclosure: the icons in this figure were generated with GPT-6.2 Astra.</sub>

Edit tags, adjust grouping strictness (strict / balanced / loose), add notes, refresh analysis. Session actions are logged. An offline prototype can refit fusion weights from those logs, gated by a behavioral guardrail.

---

## Tech stack

| Layer | Technology | Role |
|---|---|---|
| Frontend | Next.js, React, TypeScript on Vercel | Library UI, recorder, session panel |
| DAW | Audiotool Nexus SDK | Reads the project, inserts and undoes regions |
| Auth | Firebase, Audiotool OAuth | User and DAW session sign-in |
| Backend | FastAPI (Python 3.11) on Cloud Run | Analysis, grouping, ranking, feedback |
| Storage | MongoDB Atlas, Cloud Storage | Fragments, projects, logs, vector search; audio |
| Audio | librosa, MS-CLAP | Tempo, key, chroma, onsets; audio embeddings |
| Language | Gemini 3 Flash (Google ADK), Voyage-3 | Tagging, grouping agents; text embeddings |

---

## Run locally

### Prerequisites

- Python 3.11+
- Node.js 18+ and [pnpm](https://pnpm.io)
- Google Cloud project with Vertex AI (for Gemini)
- MongoDB Atlas cluster
- Cloud Storage bucket
- Firebase project (auth)
- Audiotool OAuth client (DAW integration)

### Backend

```bash
cd backend
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

Install the audio stack (needed for audio-based rankers):

```bash
pip install --index-url https://download.pytorch.org/whl/cpu \
  "torch==2.13.0" "torchaudio==2.11.0" "torchcodec==0.15.0"
pip install "msclap>=1.3,<2"
```

Configure and start:

```bash
cp .env.example .env          # fill in MongoDB, GCS, Firebase, Voyage, GCP project
gcloud auth application-default login   # local Vertex AI access
POCKET_ENABLE_CLAP=1 uvicorn api.main:app --reload --port 8080
```

### Frontend

```bash
cd frontend
pnpm install                   # pnpm required: applies patches/ to @audiotool/nexus
cp .env.example .env.local     # set API URL, Firebase config, Audiotool client ID
pnpm run dev                   # http://127.0.0.1:3000
```

> Use `127.0.0.1`, not `localhost`. Audiotool rejects localhost redirect URIs.

### Tests

```bash
cd backend && ruff check . && pytest -q
cd frontend && pnpm run lint && pnpm run typecheck && pnpm run test
```

Details in [VERIFICATION.md](VERIFICATION.md).

### Deploy

| Part | Command |
|---|---|
| Backend | `backend/deploy/deploy.sh` (Cloud Run) |
| Frontend | `vercel --prod` |

---

## Reproduce the paper

Full steps in [research/README.md](research/README.md). Summary below.

### Quick check (no download)

```bash
python research/check_paper_numbers.py
```

Compares every number in the paper against committed artifact JSONs in `artifacts/`.

### Full reproduction

**1. Set up**

```bash
git clone https://github.com/imChuling/pocket-producer && cd pocket-producer
python -m venv .venv && source .venv/bin/activate
pip install -r backend/requirements.txt
```

**2. Download data**

Get [FSL10K](https://zenodo.org/records/3967852) (8.8 GB). Place `FSL10K.zip` and `annotations.zip` in `research/data/fsld/`.

**3. Install audio models**

```bash
pip install -e "backend[research]"   # torch, msclap, laion-clap
```

**4. Generate embeddings** (~20 min MS-CLAP, ~45 min LAION-CLAP on laptop CPU; resumable)

```bash
python research/build_fsld_manifest.py

python research/embed_fsld_subset.py --zip research/data/fsld/FSL10K.zip \
  --adapter msclap-2023 --out research/data/fsld/items.jsonl

python research/embed_fsld_subset.py --zip research/data/fsld/FSL10K.zip \
  --adapter laion-clap-music --out research/data/fsld/items_laion-clap-music.jsonl

python research/extract_fsld_features.py \
  --items research/data/fsld/items_laion-clap-music.jsonl
```

Filter to pack-only corpus:

```bash
python research/filter_pack_only.py \
  --items research/data/fsld/items_laion-clap-music.jsonl \
  --output research/data/fsld/items_laion-clap-music_packonly.jsonl

python research/filter_pack_only.py \
  --items research/data/fsld/items_laion-clap-music_packonly.jsonl \
  --train-only artifacts/heldout-split-packonly/split.json \
  --output research/data/fsld/items_laion-clap-music_packonly_train.jsonl

python research/filter_pack_only.py \
  --items research/data/fsld/items.jsonl \
  --output research/data/fsld/items_msclap_packonly.jsonl

python research/filter_pack_only.py \
  --items research/data/fsld/items_msclap_packonly.jsonl \
  --train-only artifacts/heldout-split-packonly/split.json \
  --output research/data/fsld/items_msclap_packonly_train.jsonl
```

**5. Run experiments** (~20 min on laptop CPU)

```bash
python research/reproduce.py
```

Reruns every experiment and diffs against committed artifacts. Use `--only fusion` for a single step, `--out my-run` to keep outputs.

### Reproducibility note

The original embedding run was not seeded (MS-CLAP picks a random 7 s window in longer clips). Regenerated embeddings differ slightly (third decimal), same conclusions. Exact sha256 hashes in [`research/data/fsld/README.md`](research/data/fsld/README.md).

---

## Evaluation

No dataset labels sketches that belong in an unfinished song. The model trains on a proxy: loops from the same Freesound pack count as compatible.

**Held-out results** (fusion minus cosine, mean of 5 seeds, 95% bootstrap CI):

| Negatives | LAION-CLAP | MS-CLAP |
|---|---:|---:|
| hard_similar | +2.1 pp [-1.0, +5.3] | +9.9 pp [+4.4, +15.4] |
| overall | +0.6 pp [-0.4, +1.6] | +2.6 pp [+1.0, +4.2] |

The gap between columns reflects sensitivity to embedding, training recipe and negative mining. The rules ranker stays the default because the learned advantage is not stable across configurations.

Label-free tests on MUSDB18-HQ stems check timing shifts and stem removal. Full details in [research/README.md](research/README.md); dataset licenses in [DATA_CREDITS.md](DATA_CREDITS.md).

---

## Limitations

- No musician has validated the rankings. Grouping and edit conditioning are unevaluated.
- Label-free tests change one property at a time, on studio stems with a steady beat.
- Only the opening seconds of each fragment are embedded and beat-analyzed.
- Text vectors for instrumental fragments lean on Gemini's generated wording.
- The feedback log sees only the ranking panel, not direct DAW edits.

The main lesson: sounding alike and fitting together are different things, and a proxy metric can reward the wrong one. Every score is shown with its evidence.

---

## Repository layout

| Path | Contents |
|---|---|
| `backend/api/` | FastAPI app: capture, analysis, ranking, projects, feedback |
| `backend/agents/` | Memory and producer agents (Google ADK) |
| `backend/skills/` | Rule files for agents and tagger ([SKILLS.md](SKILLS.md)) |
| `backend/ranking/` | Rankers, signals, CLAP adapters, beat analysis |
| `frontend/src/app/audiotool/` | Session panel, insert, undo |
| `research/` | Evaluation scripts, protocols, results |
| `artifacts/` | Versioned results and deployed fusion weights |

### Key source files

| File | Purpose |
|---|---|
| [`beat_sync.py`](backend/ranking/beat_sync.py) | Places session and candidate on one beat grid |
| [`beat_fit_ranker.py`](backend/ranking/beat_fit_ranker.py) | Beat measurements to ranking with evidence |
| [`fusion_ranker.py`](backend/ranking/fusion_ranker.py) | Five-signal fusion, loaded weights |
| [`fusion_grouping.py`](backend/api/pipeline/fusion_grouping.py) | Fusion score shown to grouping agents |
| [`insert-fragment.ts`](frontend/src/lib/audiotool/insert-fragment.ts) | Reversible insert: place, undo, keep copies |

MS-CLAP, librosa and the Nexus SDK are existing tools. The contribution is tying them to the open session, the evidence display, the grouping pipeline and the reversible insert. More in [ARCHITECTURE.md](ARCHITECTURE.md), [MODEL_CARD.md](MODEL_CARD.md), [VERIFICATION.md](VERIFICATION.md).

---

## License

Code: Apache 2.0 ([LICENSE](LICENSE)). Paper: CC BY-NC 4.0. Cite with [CITATION.cff](CITATION.cff).
