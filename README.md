# Pocket Producer

[![ISMIR 2026 LBD](https://img.shields.io/badge/ISMIR%202026-Late--Breaking%20Demo-a0b5eb?style=flat&labelColor=1a1a2e)](https://ismir2026program.ismir.net/lbd_609.html)
[![Code: Apache 2.0](https://img.shields.io/badge/Code-Apache%202.0-cfdaf5?style=flat&labelColor=1a1a2e)](LICENSE)
[![Try it](https://img.shields.io/badge/Try%20it-pocketproducer.vercel.app-ffa773?style=flat&labelColor=1a1a2e)](https://pocketproducer.vercel.app)

Musicians record far more ideas than they finish. Pocket Producer keeps those
sketches, describes them, groups them into projects, and brings them back
while you are arranging. With an Audiotool project open, it ranks your own
fragments against the session, shows the evidence behind each suggestion,
and lets you preview a fragment, insert it into the timeline, and undo the
insert.

- **Video:** preview, insert and undo in Audiotool,
  [youtu.be/i8HUDhZYcdE](https://youtu.be/i8HUDhZYcdE). It was recorded before
  Beat Fit and the current Undo were added.
- **Paper:** *Pocket Producer: Session-Conditioned Retrieval as User-Controlled
  Proposal*, ISMIR 2026 Late-Breaking Demo
  ([program page](https://ismir2026program.ismir.net/lbd_609.html),
  [CITATION.cff](CITATION.cff)).
- **Live app:** [pocketproducer.vercel.app](https://pocketproducer.vercel.app).
  It needs an Audiotool account. The backend sleeps when idle, so the first
  request after a quiet spell can take a minute or two.
- **Reproduction guide:** [docs/portfolio/REPRODUCE.md](docs/portfolio/REPRODUCE.md)

## Abstract

Which fragments could grow into a piece of music with the ones already in a
musician's open project? This target has no direct labels at cold start, and
audio similarity is only one observable signal for it. Pocket Producer, a
retrieval prototype evaluated offline, treats this missing-label problem as a
ranking and an interaction-design challenge. It fingerprints the open session
and ranks candidates with a rules default and a selectable fusion of five
interpretable signals trained on pack co-membership as cold-start weak
supervision. On the Freesound Loop Dataset, the learned fusion's apparent
advantage varies with label construction, negative regime, and
representation/training configuration. Pack co-membership is only a stand-in
for the real target, and the conclusions shift with how the proxy is built and
evaluated. We therefore surface retrieval as *proposals* the musician can
inspect, preview, insert, and undo, not as automated decisions.

## System overview

![System overview: capture, describe and group; rank for the session; offline training](docs/system-overview.png)

*Icons generated with GPT-6.2 Astra.*

The library side (a) captures, analyzes and groups each fragment once. The
session side (b) ranks the library each time you ask for suggestions in
Audiotool. Training (c) runs offline and produces only the five fusion weights
the app loads.

### Tech stack

| Layer | Technology | Role |
|---|---|---|
| Frontend | Next.js, React, TypeScript on Vercel | Library UI, recorder, session panel |
| DAW | Audiotool Nexus SDK (in the browser) | Reads the open project, inserts and undoes regions |
| Auth | Firebase Authentication, Audiotool OAuth | Signs in the user and the DAW session |
| Backend | FastAPI (Python 3.11) on Google Cloud Run | Analysis, grouping, ranking, feedback |
| Storage | MongoDB Atlas, Google Cloud Storage | Fragments, projects, logs and vector search; audio files |
| Audio analysis | librosa, MS-CLAP | Tempo, key, chroma, onsets; audio embeddings |
| Language | Gemini 3 Flash via Google ADK, Voyage-3 | Tagging, intent parsing, grouping agents; text embeddings |

## Pipeline

### 1. Capture

A fragment is one of four things: a browser recording (up to one minute), an
uploaded audio file (MP3, WAV, M4A, WebM, OGG or FLAC, up to 10 MB), a typed
lyric or idea saved as a text fragment, or the samples of an Audiotool project
mixed into one file. Audio is stored in Google Cloud Storage. Notes and
comments can be added to a fragment later.

### 2. Describe

Each fragment is analyzed once, in the background:

- **librosa** measures tempo, key and loudness, and stores beat-synchronous
  chroma and onset frames for the first 10 seconds (used by Beat Fit).
- **MS-CLAP** embeds the first 7 seconds of audio.
- **Gemini** proposes a title, tags for emotion, theme, style and song
  section, and a transcript of any vocals.
- **Voyage-3** embeds the fragment's text: the lyrics if there are any, else
  the vocal transcript, else the generated tags and description.

Every generated field can be edited. Tag and title edits, and suggestions you
complete or skip, are summarized into later Gemini prompts. The model weights
stay fixed.

### 3. Group

Two agents built with Google ADK decide where a new fragment belongs. The
**memory agent** finds related fragments through Voyage-3 vector search and
reads the projects they are in. The **producer agent** then chooses one of
three outcomes: join an existing project, start a new project, or leave the
fragment standalone. It also writes the project title and a suggested next
step.

The deployed mode is *hybrid*: the agents also see the fusion audio score
between the new fragment and its closest neighbors, plus what a fixed
threshold on that score would decide. The agents make the final call and the
app records whether they agreed with the threshold. Audio similarity is not
used on its own because it groups by instrument: for 586 of 594 MUSDB18-HQ
stems, the nearest MS-CLAP neighbor is the same instrument from another song
([results](research/results-assignment-v1.md)). Details are in
[ARCHITECTURE.md](ARCHITECTURE.md#who-decides-grouping).

### 4. Rank for the session

Through the Nexus SDK the app reads the open project's tempo, track types,
region positions and up to eight of its samples. You can also type a line of
intent, such as "darker, more cinematic". A Gemini parser turns it into tags
and roles, and into a key only if you state one, since Audiotool projects
carry no key.

Nine rankers are available; three matter most:

| Ranker | Signals | Weights |
|---|---|---|
| `rules-v1` (default) | tempo, key, missing role, intent, tag overlap, tag novelty, recency | hand-set |
| `fusion-5sig-v1` | mean and max MS-CLAP cosine to the session samples, tempo, key, tag overlap | trained with source-weighted BPR |
| `beat-fit-v1` | chroma per beat and onset patterns on the beats where both clips sound, after placing both on the project's beat grid | no fitted weights |

The other six (`recency-v1`, `mean-session-v1`, `text-only-v1`,
`audio-cosine-v1`, `role-gap-v1`, `harmonic-fit-v1`) are simpler baselines.
Session audio is sent to the server only for rankers that compare audio.
Up to 200 fragments from the current library page are ranked per request.

### 5. Preview, insert, undo

Each suggestion lists the evidence behind its score. **Preview** plays the
fragment. **Insert** places it at the start of the timeline in one recorded
Nexus transaction. **Undo** removes exactly what that insert created; if you
copied the region elsewhere first, the copy keeps its track and sample.
**Skip** hides the fragment for the current intent.

### 6. Human in the loop

![Human in the loop: edits shape later prompts; session actions are logged; refitting is an offline prototype](docs/human-in-the-loop.png)

*Icons generated with GPT-6.2 Astra.*

The session log records which list was shown and what was previewed,
inserted, skipped and undone. An offline prototype refits the fusion weights
from inserts that were kept against explicit skips. A guardrail rejects any
refit that fails a behavioral test the deployed weights pass. The refit is
run by hand and is not part of the deployed app.

## Evaluation

No dataset says which of a musician's sketches belongs in their unfinished
song, so the learned ranker is trained and tested on a proxy: loops from the
same Freesound pack count as compatible. The corpus is 1,797 loops from 605
packs, with a frozen split of 484 training and 121 held-out packs (seed
20260810). The metric is pairwise accuracy, and every number below comes from
a versioned JSON under [`artifacts/`](artifacts/).

**Held-out packs** (fusion minus cosine in the same embedding, mean of 5
seeds, 95% bootstrap intervals):

| Negatives | LAION-CLAP, plain BPR | MS-CLAP, source-weighted BPR |
|---|---:|---:|
| hard_similar | +2.1 pp [−1.0, +5.3] | +9.9 pp [+4.4, +15.4] |
| overall | +0.6 pp [−0.4, +1.6] | +2.6 pp [+1.0, +4.2] |

The two columns differ in embedding, training recipe and mined negatives, so
the gap measures sensitivity to configuration. The split groups by pack, and
58 of the 121 held-out packs share an uploader with the training side. On the
25 query packs with no shared uploader (135 hard_similar queries), the
MS-CLAP gain is
+3.9 pp [−1.9, +10.3] and the LAION-CLAP gain +0.3 pp [−4.4, +4.6]
([check](artifacts/uploader-overlap-check/), post hoc). On the development
set, fusion and cosine are level (0.925 and 0.929 overall). An earlier corpus
that also grouped loops by uploader gave fusion a +4.0 pp lead, which
disappeared once the labels were true pack membership.

**Label-free tests.** Because the proxy labels are weak, I also changed one
musical property at a time and checked which scorers respond, on MUSDB18-HQ
stems and their own backing tracks. Delaying a stem by four beats (402 pairs),
beat-aligned chroma still prefers the original 74% of the time
[69, 78], while chroma averaged over the clip (45%), mean MS-CLAP cosine (44%)
and the five-signal fusion (49%) do not
([behavioral results](research/results-behavioral-v1.md)). Given one stem and
50 backing tracks missing that stem type, beat-aligned chroma plus onset
pattern puts the true backing first for 54.0% of 594 stems [49.6, 58.4],
against 14.1% for MS-CLAP cosine and 20.7% for the fusion
([assignment results](research/results-assignment-v1.md)).

Follow-up checks, including negative results, are in
[research/README.md](research/README.md). Dataset licenses are in
[DATA_CREDITS.md](DATA_CREDITS.md).

## Limitations and reflection

- **No musician has checked the rankings.** No listening study has been run,
  so none of the scores is validated against what musicians would choose.
  Grouping and edit conditioning are also unevaluated.
- **The label-free tests are narrow.** Each changes one property; shifting a
  stem also changes which audio falls inside the analysis window. They use
  studio stems with a steady beat, and the onset comparison was chosen after
  the first results on the same recordings.
- **Short analysis windows.** Only the opening seconds of a fragment are
  embedded and beat-analyzed, so later material does not count. Beat Fit
  ignores region loop and offset settings and cannot score fragments uploaded
  before it existed.
- **Text vectors lean on generated text.** An instrumental fragment's
  Voyage-3 vector is mostly Gemini's wording, and tag edits do not re-embed it.
- **The feedback log sees only the panel.** Edits made directly in the DAW,
  such as deleting a region later, are not recorded.

The main lesson was that sounding alike and fitting together are different
relationships, and an offline metric built on a proxy can reward the first.
That is why the rules ranker stays the default and every score is shown with
its evidence.

## Where to read the code

- [`backend/ranking/beat_sync.py`](backend/ranking/beat_sync.py)
  (`session_beats`, `candidate_measurements`): placing the session and a
  candidate on one beat grid.
- [`backend/ranking/beat_fit_ranker.py`](backend/ranking/beat_fit_ranker.py)
  (`BeatFitRanker.rank`): turning those measurements into a ranking and its
  evidence.
- [`backend/ranking/fusion_ranker.py`](backend/ranking/fusion_ranker.py):
  the five-signal fusion and its loaded weights.
- [`backend/api/pipeline/fusion_grouping.py`](backend/api/pipeline/fusion_grouping.py):
  how the fusion score is shown to the grouping agents.
- [`frontend/src/lib/audiotool/insert-fragment.ts`](frontend/src/lib/audiotool/insert-fragment.ts)
  (`insertFragment`, `undoInsert`): inserting a sample in one transaction and
  keeping later copies when the insert is undone.

MS-CLAP, librosa and the Nexus SDK are existing tools. What was built here is
how they are tied to the open session, how the evidence is shown, the grouping
pipeline, and the reversible insert.

More detail: [ARCHITECTURE.md](ARCHITECTURE.md), [MODEL_CARD.md](MODEL_CARD.md),
[VERIFICATION.md](VERIFICATION.md). The patch to the Nexus SDK in
`frontend/patches/` is explained in [docs/nexus-patch.md](docs/nexus-patch.md).

## Run it locally

```bash
# Backend (Python 3.11+)
cd backend
python -m venv .venv && ./.venv/bin/pip install -r requirements.txt pytest ruff
cp .env.example .env                       # fill in credentials
./.venv/bin/pytest -q && ./.venv/bin/ruff check .
POCKET_ENABLE_CLAP=1 ./.venv/bin/uvicorn api.main:app --reload --port 8080
```

`POCKET_ENABLE_CLAP=1` needs the CLAP stack, installed the way the
Dockerfile does it:

```bash
./.venv/bin/pip install --index-url https://download.pytorch.org/whl/cpu "torch==2.13.0" "torchaudio==2.11.0" "torchcodec==0.15.0"
./.venv/bin/pip install "msclap>=1.3,<2"
```

```bash
# Frontend
cd frontend
pnpm install                 # pnpm is required: it applies patches/ to @audiotool/nexus
cp .env.example .env.local   # API URL, Firebase web config, Audiotool client id
pnpm run check               # eslint + tsc + vitest
pnpm run dev                 # http://127.0.0.1:3000 (Audiotool rejects localhost redirect URIs)
```

Deployment goes through `backend/deploy/deploy.sh` (Cloud Run) and
`vercel --prod` (frontend).

## Reproducing the paper

`python research/check_paper_numbers.py` cross-checks the committed
artifacts with no download. Rebuilding the artifacts takes two stages:

1. Download the Freesound Loop Dataset from
   [Zenodo 3967852](https://zenodo.org/records/3967852) and build the
   embedding files with the commands in
   [research/README.md](research/README.md). Nothing derived from that audio
   is redistributed here.
2. Re-run the result chain:

   ```bash
   python -m venv .venv && source .venv/bin/activate
   python -m pip install -r backend/requirements.txt
   python research/reproduce.py        # about 20 minutes on a laptop CPU
   ```

   From the original embedding files every artifact matches to 1e-6.
   Regenerated embeddings differ slightly because the embedding models pick
   their analysis window at random.

## Repository layout

| Path | Contents |
|---|---|
| `backend/api/` | FastAPI app: capture, analysis pipeline, ranking, projects, feedback |
| `backend/agents/` | Memory and producer agents for grouping (Google ADK) |
| `backend/skills/` | Rule files the agents and the tagger load |
| `backend/ranking/` | Rankers, signals, CLAP adapters, beat analysis |
| `frontend/src/app/audiotool/`, `frontend/src/lib/audiotool/` | Session reading, ranking panel, insert and undo |
| `research/` | Evaluation scripts, protocols, results, reproduction |
| `artifacts/` | Versioned results and the deployed fusion weights |

## License

Code is Apache 2.0 ([LICENSE](LICENSE)). The paper is CC BY-NC 4.0. Cite
with [CITATION.cff](CITATION.cff).
