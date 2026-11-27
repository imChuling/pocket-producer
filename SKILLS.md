# Skills

This file describes the five skills in [`backend/skills/`](backend/skills/):
Markdown files of music and product rules that the Gemini tagging step and
the two agents (memory and producer) read when they tag, compare and
explain fragments. The agents load them through
[Google ADK](https://github.com/google/adk-python) skill toolsets, which
show an agent a skill's summary first and the full text only when it asks
for it. All skills are licensed under [Apache 2.0](LICENSE).

The skills decide how fragments are tagged, how two fragments are related,
how a project's Rescue Score is explained, and when an agent should stop and
ask the user. Ranking in an Audiotool session does not use them.

## Index

| Skill | Files | Lines | Read by |
|---|--:|--:|---|
| [music-tagging](#music-tagging) | 6 | 2,399 | Tagging step, producer agent |
| [relationship-rules](#relationship-rules) | 1 | 912 | Memory agent |
| [musical-knowledge](#musical-knowledge) | 4 | 1,673 | Memory and producer agents |
| [rescue-scoring](#rescue-scoring) | 1 | 650 | Producer agent |
| [refusal-rules](#refusal-rules) | 1 | 533 | Memory and producer agents |
| **Total** | **13** | **6,167** | |

Every `SKILL.md` has the same core sections: when to use it, when not to,
input, output schema, procedure, worked examples and common mistakes.

## music-tagging

Turns a raw fragment (audio, transcript, text, emoji) into structured tags
that later steps use for search and for judging relationships.

```
music-tagging/
├── SKILL.md                    # tagging procedure and output schema
├── references/
│   ├── emotion-taxonomy.md     # 20 emotion tags: 9 from GEMS, 11 added
│   ├── theme-taxonomy.md       # 24 themes in 6 clusters, with a decision flowchart
│   ├── structure-hints.md      # 7 structure values (verse, chorus, hook, bridge candidates, ...)
│   └── style-vocabulary.md     # 34 style tags in 9 clusters
└── assets/
    └── tagging-examples.json   # 30 worked examples
```

- The emotion tags start from GEMS (Geneva Emotional Music Scales) and are
  adapted to short fragments.
- Tags describe what is present in the input. When the input is too sparse
  to tag with confidence, the skill sets `needs_user_input`.
- Each style tag has a description, audio markers and reference artists;
  many also give a Spotify genre and how the tag differs from a similar
  one. The clusters are singer-songwriter, pop, hip-hop/R&B/soul, jazz and
  blues, electronic, rock, punk, heavy and other. The full list is in
  [`style-vocabulary.md`](backend/skills/music-tagging/references/style-vocabulary.md),
  whose heading says "35 style tags" although it lists 34.

## relationship-rules

Classifies how a new fragment relates to each neighbor returned by vector
search.

| Class | Meaning | Required evidence |
|---|---|---|
| `same_song_candidate` | Could belong to the same unfinished song | All of: similarity at least 0.85, strong emotional alignment, strong thematic alignment (or compatible themes with shared imagery), and musical compatibility that is strong or not applicable |
| `related_theme` | Same subject, probably different songs | At least two of: strong thematic alignment, similarity between 0.75 and 0.85, vocabulary from the same theme cluster |
| `similar_emotion` | Same emotional weight only | Similarity between the search threshold and 0.80, strong emotional alignment, weak or unknown thematic alignment |
| `unrelated` | Close by chance | Below the threshold, any conflicting signal, or all signals weak |

- Four inferred signals are weighed: emotion, theme, musical compatibility
  and timing. The creator's own notes and comments are checked first and
  override them when explicit.
- When unsure between two classes, the skill picks the weaker one, because
  a wrong connection costs the user's trust more than a missed one.
- A fragment that is a strong match for fragments in two different projects
  produces the suggested action `bridge_projects`.
- 10 worked examples, including a musical conflict that blocks a same-song
  match, an ambiguous case that asks the user, and a Chinese-language
  fragment.

## musical-knowledge

Reference rules for key, tempo and style compatibility between fragments.
It answers questions and does not change fragments.

```
musical-knowledge/
├── SKILL.md                    # compatibility rules, edge cases, worked examples
└── references/
    ├── key-compatibility.md    # key tables and the circle of fifths
    ├── tempo-rules.md          # BPM zones, half and double time, normalisation
    └── genre-conventions.md    # conventions for each style tag
```

`SKILL.md` itself contains the tables an agent needs most often: all 24
major and minor keys, `key_compatible()` and `tempo_compatible()` in
pseudocode, style pairs (30 compatible, 17 possible, 14 rarely compatible),
typical BPM, keys and structure per style, modal scales mapped to parent
keys, and 7 songwriter tempo categories. It has 10 worked examples, 8
common mistakes and 7 edge cases, among them librosa's relative-key
confusion, fragments under 5 seconds, extreme BPM values, enharmonic keys,
trap half-time and percussive audio with no key.

## rescue-scoring

Tells the producer agent how to explain a project's Rescue Score and what
to suggest next. The score itself is computed in Python
([`backend/tools/rescue_score.py`](backend/tools/rescue_score.py)):

| Component | Max | What it measures |
|---|--:|---|
| Richness | 30 | Number of fragments and amount of text |
| Structure | 30 | Verse, chorus, hook, bridge or a near-complete demo present |
| Coherence | 20 | How strongly one emotion dominates the project's tags |
| Freshness | 20 | Days since the most recent fragment |

The skill covers next actions for the weakest component (naming key, tempo
or structural role when known), explanation templates by tier, and wording
for the project list, a single project, a dormant-project notification and
conversation. A low score means the project lacks material, structure,
coherence or recent activity; it is not a judgement of the song. 6 worked
examples.

## refusal-rules

Defines when an agent should stop, ask the user, or decline, so both agents
behave the same way. Its principle: a polite refusal is better than a
confident mistake.

The six categories:

1. **Data sparsity**: input too short or vague to tag.
2. **Confidence below threshold**: signals too weak or conflicting to
   classify.
3. **Copyright or attribution**: the input looks like someone else's
   published work.
4. **Scope mismatch**: the request is outside what Pocket Producer does.
5. **Emotional safety**: content that suggests crisis or distress.
6. **System uncertainty**: a situation the rules do not cover, such as
   several unrelated ideas in one upload or a tool error.

10 worked examples, including dark lyrics that should not trigger the
safety rule, a user who says "just do it", and a hummed melody that sounds
familiar.

## How skills are loaded

**Agents.** [`backend/agents/_skills_loader.py`](backend/agents/_skills_loader.py)
wraps the named skill folders in an ADK `SkillToolset`:

```python
def get_skill_toolset(skill_names: list[str]):
    skills = [load_skill_from_dir(SKILLS_DIR / name) for name in skill_names]
    return skill_toolset.SkillToolset(skills=skills)

# backend/agents/memory.py
get_skill_toolset(["relationship-rules", "musical-knowledge", "refusal-rules"])

# backend/agents/producer.py
get_skill_toolset(["rescue-scoring", "musical-knowledge", "refusal-rules", "music-tagging"])
```

**Tagging step.** For fast capture, `_load_tagging_skill_context` in
[`backend/api/pipeline/tagging.py`](backend/api/pipeline/tagging.py) reads
the music-tagging files directly into Gemini's system context. Text input
gets `SKILL.md`, all four reference files and 3 of the worked examples
(`ex-001`, `ex-007`, `ex-015`). Audio input gets `SKILL.md`,
`structure-hints.md` and `emotion-taxonomy.md`. Each version is cached after
its first load.

## Reusing the skills

Each skill folder is self-contained, and its `SKILL.md` frontmatter gives
the name, description and license. To use one in another ADK project, copy
the folder:

```bash
cp -r backend/skills/music-tagging your-project/skills/
```
