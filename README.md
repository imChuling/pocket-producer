# Pocket Producer

[![ISMIR 2026 LBD](https://img.shields.io/badge/ISMIR%202026-Late--Breaking%20Demo-a0b5eb?style=flat&labelColor=1a1a2e)](https://ismir2026program.ismir.net/lbd_609.html)
[![Code: Apache 2.0](https://img.shields.io/badge/Code-Apache%202.0-cfdaf5?style=flat&labelColor=1a1a2e)](LICENSE)
[![Try it](https://img.shields.io/badge/Try%20it-pocketproducer.vercel.app-ffa773?style=flat&labelColor=1a1a2e)](https://pocketproducer.vercel.app)

Musicians pile up voice memos, riffs and half-written lyrics that never become songs. Pocket Producer collects those fragments, figures out which ones could work together, and brings them back when you are arranging in [Audiotool](https://www.audiotool.com).

**What it does, in short:**

1. You upload audio, type lyrics, record in the browser, or import from Audiotool.
2. The app analyzes each fragment (tempo, key, audio embedding, AI-generated tags).
3. Two AI agents group fragments that could become the same song.
4. While you work on a track in Audiotool, the app ranks your library against the open session and lets you preview, insert and undo each suggestion.

Every ranking comes with the evidence behind it. Every generated tag can be edited. The musician stays in control.

- **Video:** [youtu.be/MaJJVM_RI6Q](https://youtu.be/MaJJVM_RI6Q)
- **Paper:** *Pocket Producer: Session-Conditioned Retrieval as User-Controlled Proposal*, ISMIR 2026 Late-Breaking Demo ([program page](https://ismir2026program.ismir.net/lbd_609.html), [CITATION.cff](CITATION.cff))
- **Live app:** [pocketproducer.vercel.app](https://pocketproducer.vercel.app) (needs an [Audiotool](https://www.audiotool.com) account; the backend sleeps when idle, so the first request may take a minute or two)

## System overview

![System overview: capture, describe and group; rank for the session; offline training](docs/system-overview.png)

*AI disclosure: the icons in this figure were generated with GPT-6.2 Astra.*

**(a) Library side** -- captures each fragment once, analyzes it and groups it into a project.
**(b) Session side** -- ranks your library every time you ask for suggestions while working in Audiotool.
**(c) Training** -- runs offline on the Freesound Loop Dataset and produces only the five fusion weights the app loads.

## How it works

### 1. Capture

Four ways to add a fragment:

- Record in the browser (up to 1 minute)
- Upload an audio file (MP3, WAV, M4A, WebM, OGG, FLAC; up to 10 MB)
- Type a lyric or idea (saved as a text fragment)
- Import samples from an open Audiotool project (up to 8 per import)

### 2. Describe

Each fragment is analyzed once in the background:

| Tool | What it does |
|---|---|
| **librosa** | Measures tempo, key, loudness; stores beat-level chroma and onset frames (first 10 s) |
| **MS-CLAP** | Embeds the first 7 s of audio into a vector |
| **Gemini** | Proposes a title, tags (emotion, theme, style, song section) and a vocal transcript |
| **Voyage-3** | Embeds the text (lyrics, transcript, or generated tags) into a vector |

Every generated field can be edited. Your edits are carried into later analyses.

### 3. Group

Two agents (built with Google ADK) decide where a new fragment belongs:

- The **memory agent** searches existing fragments by text similarity and reads the projects they are in.
- The **producer agent** chooses: join an existing project, start a new one, or leave it standalone. It writes the project title and a suggested next step.

In production the agents also see the audio compatibility score and what a fixed threshold would decide. They make the final call; the app records whether they agreed with the threshold.

### 4. Rank for the session

When you have an Audiotool project open, the app reads its tempo, tracks and samples. You can also type a line of intent ("darker, more cinematic"). Nine rankers are available; three matter most:

| Ranker | What it looks at | Weights |
|---|---|---|
| **rules-v1** (default) | tempo, key, missing role, intent, tag overlap, tag novelty, recency | hand-set |
| **fusion-5sig-v1** | MS-CLAP cosine to session samples, tempo, key, tag overlap | trained offline |
| **beat-fit-v1** | chroma and onset patterns beat by beat, after placing both clips on the project's beat grid | none (direct comparison) |

### 5. Preview, insert, undo

Each suggestion shows the evidence behind its score. **Preview** plays the fragment. **Insert** places it in the timeline. **Undo** removes exactly what the insert created. **Skip** hides it for the current intent.

### 6. Human in the loop

![Human in the loop: edits shape later prompts; session actions are logged; refitting is an offline prototype](docs/human-in-the-loop.png)

*AI disclosure: the icons in this figure were generated with GPT-6.2 Astra.*

You can edit tags, adjust grouping strictness (strict / balanced / loose), add notes, and refresh the analysis. Session actions (preview, insert, skip, undo) are logged. An offline prototype can refit the fusion weights from those logs, with a guardrail that rejects any weight change that breaks a behavioral test.

## Tech stack

| Layer | Technology | Role |
|---|---|---|
| Frontend | Next.js, React, TypeScript on Vercel | Library UI, recorder, session panel |
| DAW integration | Audiotool Nexus SDK (in the browser) | Reads the open project, inserts and undoes regions |
| Auth | Firebase Authentication, Audiotool OAuth | Signs in the user and the DAW session |
| Backend | FastAPI (Python 3.11) on Google Cloud Run | Analysis, grouping, ranking, feedback |
| Storage | MongoDB Atlas, Google Cloud Storage | Fragments, projects, logs, vector search; audio files |
| Audio analysis | librosa, MS-CLAP | Tempo, key, chroma, onsets; audio embeddings |
| Language models | Gemini 3 Flash via Google ADK, Voyage-3 | Tagging, intent parsing, grouping agents; text embeddings |

## Run it locally

### Prerequisites

- Python 3.11+
- Node.js 18+ and [pnpm](https://pnpm.io)
- A Google Cloud project with Vertex AI enabled (for Gemini)
- A MongoDB Atlas cluster
- A Google Cloud Storage bucket
- A Firebase project (for authentication)
- An Audiotool OAuth client (for DAW integration)

### Backend

```bash
cd backend
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

Install the audio model stack (needed for audio-based rankers):

```bash
pip install --index-url https://download.pytorch.org/whl/cpu \
  "torch==2.13.0" "torchaudio==2.11.0" "torchcodec==0.15.0"
pip install "msclap>=1.3,<2"
```

Set up credentials:

```bash
cp .env.example .env
# Edit .env -- fill in your MongoDB connection string, GCS bucket,
# Firebase project ID, Voyage API key, and GCP project.
# For Vertex AI access locally, run: gcloud auth application-default login
```

Start the server:

```bash
POCKET_ENABLE_CLAP=1 uvicorn api.main:app --reload --port 8080
```

### Frontend

```bash
cd frontend
pnpm install          # pnpm is required: it applies patches/ to @audiotool/nexus
cp .env.example .env.local
# Edit .env.local -- set the API URL, Firebase config and Audiotool client ID
pnpm run dev          # opens at http://127.0.0.1:3000
```

Note: Audiotool rejects `localhost` redirect URIs, so use `127.0.0.1`.

### Tests

```bash
# Backend
cd backend && ruff check . && pytest -q

# Frontend
cd frontend && pnpm run lint && pnpm run typecheck && pnpm run test
```

See [VERIFICATION.md](VERIFICATION.md) for details.

### Deployment

- Backend: `backend/deploy/deploy.sh` (Google Cloud Run)
- Frontend: `vercel --prod`

## Reproducing the paper results

The paper's evaluation trains a ranking model on the [Freesound Loop Dataset](https://zenodo.org/records/3967852) and tests it on held-out packs. Full reproduction steps are in [research/README.md](research/README.md). Here is a summary:

### Quick check (no download needed)

```bash
python research/check_paper_numbers.py
```

This compares every number in the paper against the committed artifact JSONs in `artifacts/`.

### Full reproduction

1. **Clone and set up:**

```bash
git clone https://github.com/imChuling/pocket-producer && cd pocket-producer
python -m venv .venv && source .venv/bin/activate
pip install -r backend/requirements.txt
```

2. **Download FSL10K** from [Zenodo 3967852](https://zenodo.org/records/3967852) (8.8 GB). Place `FSL10K.zip` and `annotations.zip` in `research/data/fsld/`.

3. **Install the audio models** (only needed for embedding generation):

```bash
pip install -e "backend[research]"   # installs torch, msclap, laion-clap
```

4. **Generate embeddings:**

```bash
python research/build_fsld_manifest.py

python research/embed_fsld_subset.py --zip research/data/fsld/FSL10K.zip \
  --adapter msclap-2023 --out research/data/fsld/items.jsonl

python research/embed_fsld_subset.py --zip research/data/fsld/FSL10K.zip \
  --adapter laion-clap-music --out research/data/fsld/items_laion-clap-music.jsonl

python research/extract_fsld_features.py \
  --items research/data/fsld/items_laion-clap-music.jsonl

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

Embedding takes about 20 min (MS-CLAP) and 45 min (LAION-CLAP) on a laptop CPU. The script is resumable.

5. **Run all paper experiments:**

```bash
python research/reproduce.py
```

This reruns every experiment and compares results against the committed artifacts. Expected time: about 20 minutes on a laptop CPU. Run a single step with `--only fusion` or keep the outputs with `--out my-run`.

### Note on reproducibility

The embedding step was not seeded when the paper's files were made (MS-CLAP picks a random 7 s window in longer clips). The committed embedding files have sha256 hashes listed in [`research/data/fsld/README.md`](research/data/fsld/README.md). Regenerated embeddings will differ slightly (third decimal), with the same conclusions.

## Evaluation summary

No dataset tells you which sketches belong in an unfinished song, so the model is trained and tested on a proxy: loops from the same Freesound pack count as compatible.

**Held-out results** (fusion minus cosine, mean of 5 seeds, 95% bootstrap intervals):

| Negatives | LAION-CLAP | MS-CLAP |
|---|---:|---:|
| hard_similar | +2.1 pp [−1.0, +5.3] | +9.9 pp [+4.4, +15.4] |
| overall | +0.6 pp [−0.4, +1.6] | +2.6 pp [+1.0, +4.2] |

The gap between the two columns shows how sensitive the result is to embedding, training recipe and negative mining. The rules ranker stays the default because the learned advantage is not stable across configurations.

Separate label-free tests on MUSDB18-HQ stems check whether scorers respond to timing shifts and stem removal. See the full evaluation in [research/README.md](research/README.md) and dataset licenses in [DATA_CREDITS.md](DATA_CREDITS.md).

## Limitations

- No musician has validated the rankings. Grouping and edit conditioning are also unevaluated.
- Label-free tests change one property at a time, on studio stems with a steady beat.
- Only the opening seconds of each fragment are embedded and beat-analyzed.
- Text vectors for instrumental fragments lean on Gemini's generated wording.
- The feedback log only sees actions in the ranking panel, not direct DAW edits.

The main lesson: sounding alike and fitting together are different things, and a proxy metric can reward the wrong one. That is why every score is shown with its evidence.

## Repository layout

| Path | What is there |
|---|---|
| `backend/api/` | FastAPI app: capture, analysis pipeline, ranking, projects, feedback |
| `backend/agents/` | Memory and producer agents for grouping (Google ADK) |
| `backend/skills/` | Rule files the agents and the tagger load ([SKILLS.md](SKILLS.md)) |
| `backend/ranking/` | Rankers, signals, CLAP adapters, beat analysis |
| `frontend/src/app/audiotool/` | Session reading, ranking panel, insert and undo |
| `research/` | Evaluation scripts, protocols, results, reproduction guide |
| `artifacts/` | Versioned result JSONs and the deployed fusion weights |

## Key source files

| File | What it does |
|---|---|
| [`backend/ranking/beat_sync.py`](backend/ranking/beat_sync.py) | Places the session and a candidate on one beat grid |
| [`backend/ranking/beat_fit_ranker.py`](backend/ranking/beat_fit_ranker.py) | Turns beat measurements into a ranking with evidence |
| [`backend/ranking/fusion_ranker.py`](backend/ranking/fusion_ranker.py) | Five-signal fusion and its loaded weights |
| [`backend/api/pipeline/fusion_grouping.py`](backend/api/pipeline/fusion_grouping.py) | Shows the fusion score to the grouping agents |
| [`frontend/src/lib/audiotool/insert-fragment.ts`](frontend/src/lib/audiotool/insert-fragment.ts) | Reversible insert: insert a sample, undo it, keep later copies |

MS-CLAP, librosa and the Nexus SDK are existing tools. What was built here is how they are tied to the open session, how the evidence is shown, the grouping pipeline, and the reversible insert. More detail in [ARCHITECTURE.md](ARCHITECTURE.md), [MODEL_CARD.md](MODEL_CARD.md) and [VERIFICATION.md](VERIFICATION.md).

## License

Code is Apache 2.0 ([LICENSE](LICENSE)). The paper is CC BY-NC 4.0. Cite with [CITATION.cff](CITATION.cff).
