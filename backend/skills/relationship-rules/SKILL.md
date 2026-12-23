---
name: relationship-rules
description: |
  Classify fragment pairs into same_song_candidate / related_theme /
  similar_emotion / unrelated using 4-signal fusion. Call after vector
  search returns neighbors at or above its threshold (`threshold_applied`,
  0.55 by default, adjustable per user) with computed_signals attached.
  Use the pre-computed scores in computed_signals as primary evidence;
  fall back to raw tag inspection only when scores are all 0.0 (missing
  data). NOT for single-fragment tagging or project scoring.
license: Apache-2.0
---

# Relationship Rules

Classify the relationship between a new fragment and each candidate neighbor
returned by Vector Search. Convert raw cosine similarity into meaningful,
multi-signal relationship labels that the Producer Agent uses to decide
project grouping.

This skill is **judgmental, not generative**. You do not invent connections.
You evaluate signals and assign labels with explicit reasoning.

Scope: this skill applies to the agent grouping path, the default
(`POCKET_GROUPING_MODE=llm`), and to `hybrid`, where the same path runs and
each neighbor also carries a fusion score to weigh. With `POCKET_GROUPING_MODE=fusion`, grouping
for fragments that have an audio vector is decided in code by the fusion
score against a threshold calibrated on pack data
(`research/results-grouping-threshold-v1.md`), and this skill is used only
for fragments that path hands back: text-only fragments, fragments without
an audio vector yet, and fragments whose creator note names where they
belong.

## When to use this skill

Use this skill whenever:

1. A new fragment is being processed and Vector Search has returned 1-N
   candidate neighbors at or above the search threshold (`threshold_applied`
   in the search result: 0.55 cosine by default, or the user's own setting).
2. The Producer Agent asks you to evaluate whether two specific fragments
   could belong to the same project.
3. A user manually links two fragments and you need to verify the link makes
   sense (so the Producer can suggest revisions if it doesn't).

## When NOT to use this skill

- No candidates were returned by Vector Search (nothing to classify)
- The fragment has not been tagged yet (run `music-tagging` first; you
  need emotion/theme/structure tags to evaluate signals)
- The question is about musical compatibility only (use `musical-knowledge`
  directly)
- The question is about whether to refuse (use `refusal-rules`)
- Do NOT call just because two fragments belong to the same user: ALL
  fragments belong to the same user; that is not a signal
- Do NOT call for neighbors below `threshold_applied`; the search has
  already discarded them

## Input

You receive the new fragment's full metadata and an array of candidate
neighbors from Vector Search:

```json
{
  "new_fragment": {
    "fragment_id": "string",
    "text": "string | null",
    "raw_text": "string | null",
    "notes": "string | null",
    "comments": [
      { "text": "string", "created_at": "ISODate" }
    ],
    "emotions": ["melancholy", "acceptance"],
    "themes": ["self-identity", "mental-health"],
    "structure_hint": "hook_candidate",
    "style": ["singer-songwriter"],
    "audio_features": { "bpm": 72, "estimated_key": "Am", "..." : "..." },
    "project_id": "string | null",
    "created_at": "ISODate"
  },
  "candidates": [
    {
      "fragment_id": "string",
      "similarity": 0.91,
      "text": "string | null",
      "raw_text": "string | null",
      "emotions": ["melancholy"],
      "themes": [],
      "structure_hint": "melodic_motif",
      "style": [],
      "audio_features": { "bpm": 72, "estimated_key": "Am", "..." : "..." },
      "project_id": "string | null",
      "project_title": "string | null",
      "created_at": "ISODate",
      "computed_signals": {
        "tempo_match": 0.95,
        "key_match_exact": 1.0,
        "key_match_relative": 1.0,
        "key_match_fifth": 1.0,
        "tag_overlap": 0.4,
        "track_gap": 0.0,
        "novelty": 0.667,
        "intent_match": 0.5,
        "recency": 0.95,
        "emotion_overlap": 0.5,
        "theme_overlap": 0.333,
        "style_overlap": 0.25,
        "structure_complement": 1.0,
        "brightness_proximity": 0.82,
        "onset_density_proximity": 0.75,
        "energy_proximity": 0.87,
        "temporal_proximity": 0.95
      }
    }
  ]
}
```

## Output schema

For each candidate neighbor, output a JSON object:

```json
{
  "fragment_id": "string",
  "similarity": 0.92,
  "relationship": "same_song_candidate | related_theme | similar_emotion | unrelated",
  "confidence": "high | medium | low",
  "signals": {
    "emotional_alignment": "strong | weak | conflicting | unknown",
    "thematic_alignment": "strong | weak | conflicting | unknown",
    "musical_compatibility": "strong | weak | conflicting | unknown | n/a",
    "temporal_pattern": "active_project | dormant | unrelated_in_time"
  },
  "reasoning": "string"
}
```

Then aggregate them into:

```json
{
  "matches": [<above objects>],
  "total_neighbors_evaluated": int,
  "best_match_id": "string | null",
  "suggested_action": "join_project | bridge_projects | new_project | needs_user_confirmation"
}
```

### Field meanings

- `similarity`: the raw cosine similarity from Vector Search (0-1).
- `relationship`: the **classified** relationship (this is what Producer
  Agent uses to decide actions).
- `confidence`: how sure you are about the classification. Drives whether
  the Producer Agent acts automatically or asks the user.
- `signals`: the multi-dimensional evidence base (see "The four signals"
  below).
- `reasoning`: a short explanation (1-2 sentences) suitable for showing to
  the user. The Producer Agent will surface this when explaining decisions.
- `suggested_action`: a high-level recommendation for what Producer should
  do based on all matches.

## Procedure

Follow these steps for every set of candidates returned by Vector Search.

### Step 1: Filter candidates

Discard any candidate with `similarity` below `threshold_applied`. If more than 10
candidates remain, keep only the top 5 by similarity.

### Step 2: Evaluate signals per candidate

First check Signal 0 (creator intent): read `notes` and `comments` on
both fragments for explicit connection or separation statements; these
override the inferred signals below.

Then evaluate the four inference signals using the pre-computed scores
in `computed_signals` (see "The four signals" below). The computed scores
are deterministic, normalized to [0, 1], and return 0.0 when data is
missing. Use them as primary evidence; inspect raw tags only to resolve
ambiguity or when all computed scores are 0.0.

1. Emotional alignment (use `emotion_overlap`, `style_overlap`)
2. Thematic alignment (use `theme_overlap`, `tag_overlap`)
3. Musical compatibility (use `tempo_match`, `key_match_*`, `track_gap`,
   `novelty`, `intent_match`, `brightness_proximity`,
   `onset_density_proximity`, `energy_proximity`)
4. Temporal pattern (use `temporal_proximity`, `recency`,
   `structure_complement`)

For a voice and accompaniment, check `voice_and_backing` before comparing
their melodic intervals. When `coordinated_changes` is true, attacks and
changing pitch classes coincide. With `repeated_alignment`, varied attacks
line up in both halves at a consistent offset. This supports a musical link
without establishing a repeated melody or shared song. A positive `shared_rhythm_seconds` measures
a continuous sequence of matched accents with varied spacing. Describe
that musical phrase as a possible shared theme even without words. Consider
`related_theme` when the specific phrase or creator context supports it.
Keep the stronger same-song criteria below. Roles or a regular click alone
are insufficient. Missing timing evidence leaves this question open.

### Step 3: Classify relationship type

Using the signal evaluations and the rules in "The four relationship
types" below, assign exactly one relationship label to each candidate.
Apply the conservative bias: when uncertain between two types, choose
the weaker one.

### Step 4: Assign confidence

For each classification, assign `high`, `medium`, or `low` confidence
based on signal convergence (see "Confidence levels" below).

### Step 5: Determine suggested action

Looking across ALL candidates, choose one `suggested_action` for the
new fragment: `join_project`, `bridge_projects`, `new_project`, or
`needs_user_confirmation` (see "Suggested action logic" below).

### Step 6: Write reasoning

For each candidate, write 1-2 sentences explaining the classification.
This text will be shown to the user by the Producer Agent.

### Step 7: Return result

Assemble the full output JSON (matches array + aggregated action).
Filter out `unrelated` candidates from the matches; don't surface
noise to the user.

## The four relationship types

Each candidate gets exactly one of these labels.

### `same_song_candidate`
The two fragments could meaningfully belong to the same unfinished song. This
is the **strongest** relationship type and triggers Producer's most decisive
suggestions (merging into one project, generating bridge suggestions).

Required signals (ALL must be true):
- `similarity >= 0.85`
- `emotional_alignment` is `strong` (`emotion_overlap >= 0.3` or adjacent
  emotions)
- `thematic_alignment` is `strong` OR (themes are compatible AND fragments
  reference each other's specific imagery)
- `musical_compatibility` is `strong` or `n/a` (n/a only when at least one
  fragment is pure text)

Boosting signals (strengthen confidence when present):
- `structure_complement == 1.0` (e.g. verse + chorus, complementary parts)
- `track_gap == 1.0` (neighbor fills a missing instrumental role)
- `novelty >= 0.5` (neighbor brings fresh material to the project)
- `recency >= 0.5` (neighbor is from recent creative work)
- `brightness_proximity >= 0.7` AND `energy_proximity >= 0.7` (similar sound)
- `temporal_proximity >= 0.8` (created in the same creative session)

Forbidden signals (NONE may be true):
- `emotional_alignment` is `conflicting` (`emotion_overlap == 0` with
  incompatible emotion regions)
- `musical_compatibility` is `conflicting` (`tempo_match == 0` AND all
  `key_match_*` variants are 0)

When in doubt → use `related_theme`. False positives on `same_song_candidate`
are worse than false negatives. The product can recover from missing a
connection; it cannot recover from confidently asserting a wrong one.

### `related_theme`
The two fragments share thematic territory but probably belong to **different
songs**. Useful for the Producer Agent to surface "you've explored this
subject before" without claiming the fragments are part of one project.

For complementary musical parts a specific shared phrase can support
strong thematic alignment. Name that phrase and a second independent link.

Required signals (at least 2 of):
- `thematic_alignment` is `strong`
- `similarity` between 0.75 and 0.85
- Both fragments use distinctive vocabulary from the same theme cluster

Common cases:
- Two different songs about hometown (both `home` themed but tonally
  different)
- Two heartbreak fragments written years apart
- Multiple `mental-health` fragments that are clearly separate songs

### `similar_emotion`
The two fragments share emotional weight but neither theme nor musical
features strongly align. Lowest meaningful relationship: useful for the
Creative Habit Radar (showing emotional patterns over time) but not strong
enough to suggest project-level connection.

Required signals:
- `similarity` between `threshold_applied` and 0.80
- `emotional_alignment` is `strong`
- `thematic_alignment` is `weak` or `unknown`

### `unrelated`
The candidate, despite Vector Search returning it, is not meaningfully
related to the new fragment. Below the floor of usefulness.

Conditions:
- `similarity` below `threshold_applied` (should not be returned, but allow margin), OR
- At least one signal is `conflicting`, OR
- All signals are `weak`/`unknown`

Omit unrelated matches from full-workflow recommendations. Keep every
index in compact classification so Producer can verify coverage.

## The four signals

For each candidate, evaluate these four dimensions independently. They are
NOT averages of similarity: they are separate questions you answer using
the fragments' tag data.

### Signal 1: Emotional alignment

Use `computed_signals.emotion_overlap` as the primary indicator:

**Strong**: `emotion_overlap >= 0.3` (at least one emotion tag overlaps
directly), OR emotions are from adjacent cells in the emotion-taxonomy
(e.g., `melancholy` ↔ `nostalgia`, `defiance` ↔ `anger`). Also consider
`style_overlap >= 0.3` as supporting evidence.

**Weak**: `emotion_overlap > 0` but below 0.3, or emotions are from the
same broad cluster but not adjacent (e.g., both "negative valence" but
one is `loneliness` and the other is `anxiety`).

**Conflicting**: `emotion_overlap == 0` AND emotions are from incompatible
regions (e.g., one is `joyful_activation`, the other is `loss` and there
is no bridge logic).

**Unknown**: `emotion_overlap == 0` AND one or both fragments have empty
emotion arrays (e.g., pure instrumental motifs with no description).

**Note**: Mixed emotions are not conflicting. A fragment tagged
`[melancholy, acceptance]` and another tagged `[melancholy, defiance]` align
strongly on `melancholy`. The acceptance/defiance contrast is what bridges
are made of.

### Signal 2: Thematic alignment

Use `computed_signals.theme_overlap` and `computed_signals.tag_overlap`
as the primary indicators:

**Strong**: `theme_overlap >= 0.3` (at least one theme tag overlaps), AND
the shared tag is from the more specific clusters (not generic). Also
supported by `tag_overlap >= 0.2`. For example:
- Both have `nostalgia-memory` → strong
- Both have `displacement` → strong
- Both have `family` AND no contradictory theme → strong
- Both have `self-identity` but no other shared signal → weak (too generic
  on its own)

**Weak**: `theme_overlap > 0` but below 0.3, or themes are in the same
cluster but different specific tags (e.g., one is `home`, other is
`hometown`).

**Conflicting**: `theme_overlap == 0` AND themes are from very different
clusters AND the lyric specifics confirm different subjects (e.g., one is
clearly about heartbreak, other clearly about mortality).

**Unknown**: `theme_overlap == 0` AND one or both have empty theme arrays.

### Signal 3: Musical compatibility

Apply this signal **only when at least one fragment has audio_features**.
If both fragments are pure text, set this to `n/a`.

Use the pre-computed scores as primary evidence:

**Strong**: `tempo_match >= 0.6` AND `key_match_relative >= 0.5`.
Also supported by timbral proximity: `brightness_proximity >= 0.7` AND
`energy_proximity >= 0.7` means the fragments have compatible sound character.
`track_gap == 1.0` means the neighbor fills a missing instrumental role
(drums/bass/melody/vocal), which is strong evidence for project composition.
`novelty >= 0.5` means the neighbor brings mostly new tags to the source,
adding creative diversity.
`intent_match >= 0.5` means the creator's notes keywords match the
neighbor's tags (stated intent fulfilled).
`structure_complement == 1.0` (e.g. verse + chorus) is strong evidence for
same_song_candidate.

**Weak**: `tempo_match >= 0.3` OR `key_match_fifth >= 0.5`. Keys are not
directly compatible but not contradictory; BPMs differ by 10-25%.

**Conflicting**: `tempo_match == 0` AND all `key_match_*` variants are 0.
Keys are unrelated AND BPMs differ by >25% AND not in doubled/halved
relationship.

**Unknown / n/a**: All musical computed scores are 0.0 because audio
features are missing for one or both fragments.

#### Key compatibility quick reference

The `key_match_*` scores already encode these rules:
- `key_match_exact == 1.0`: Same key and mode (Am ↔ Am)
- `key_match_relative == 1.0`: Exact OR relative major/minor (Am ↔ C)
- `key_match_fifth == 0.5`: Tonic a perfect fifth apart, same mode
  (C ↔ G, Camelot neighbors)

For deeper musical knowledge, consult the `musical-knowledge` skill.

#### BPM compatibility quick reference

The `tempo_match` score encodes BPM proximity:
- `tempo_match >= 0.8` → within ~5%, effectively identical
- `tempo_match >= 0.6` → within ~10%, strongly compatible
- `tempo_match >= 0.3` → within ~18%, marginal
- `tempo_match == 0.0` → >25% apart, not compatible

### Signal 0: Creator intent (override signal)

Before evaluating the four inference signals, check `notes` and `comments`
on both fragments. These are the creator's own words: the only signal
that is **stated rather than inferred**, so it overrides the others when
explicit.

**Explicit connection**: A note/comment names another fragment, song idea,
or project that matches the candidate (e.g., "this is the bridge for the
rain song", "same vibe as my hometown demo"). Treat as strong evidence
toward `same_song_candidate` even if similarity is below 0.85, provided
no signal is `conflicting`. Mention the quoted intent in `reasoning`.

**Explicit separation**: A note/comment states the fragment is its own
thing or distinct from something matching the candidate (e.g., "new idea,
not related to anything", "different from the ballad version"). Cap the
relationship at `related_theme` regardless of similarity, and lower
confidence one level.

**Directional intent**: Comments describing intended use ("want strings
here", "chorus for something upbeat") are thematic/musical evidence,
fold them into thematic alignment and musical compatibility rather than
treating them as connection statements.

**Timestamps matter**: Comments are ordered. When comments disagree, the
most recent one reflects current thinking; earlier comments are context,
not commitments.

**Absent**: Most fragments have no notes or comments; then this signal
simply does not apply. Never infer intent from silence.

### Signal 4: Temporal pattern

This signal is contextual: it doesn't influence relationship type directly,
but it influences `confidence` and `suggested_action`.

Use `computed_signals.temporal_proximity` and `computed_signals.recency`
as the primary indicators. `temporal_proximity` measures how close the two
fragments were created in time; `recency` measures how recently the
neighbor was created relative to the source (30-day half-life decay).

**Active project**: `temporal_proximity >= 0.8` (created within ~2 days of
each other) AND `recency >= 0.5`, OR both fragments are tagged to an
existing project that has seen activity in the last 30 days. High signal
that this is part of ongoing creative work and the same creative session.

**Dormant**: `temporal_proximity` between 0.2 and 0.8 (weeks to months
apart), or `recency < 0.5` (neighbor is older than ~30 days). At least
one fragment is part of a project with no recent activity. The new
fragment may be a "resurrection" candidate.

**Unrelated in time**: `temporal_proximity < 0.2` AND `recency < 0.25`
(months apart) and neither is associated with an active project. Could be
either a forgotten connection worth surfacing, or two unrelated ideas
that happen to share semantics.

## Confidence levels

After classifying the relationship type, assign confidence:

**high**: All four signals point in consistent direction. Similarity is well
above the relationship's threshold. Multiple specific markers (e.g., shared
distinctive vocabulary, identical key, same project).

**medium** (default): Most signals align but one is `weak` or `unknown`. The
relationship is plausible but not certain.

**low**: Relationship type is barely supported. Below typical thresholds in
multiple dimensions. Recommend `needs_user_confirmation` in suggested_action.

## Suggested action logic

After evaluating all candidates, choose ONE suggested action for the new
fragment as a whole:

### `join_project`
The new fragment should be added to an existing project.

Conditions:
- At least one candidate is `same_song_candidate` with `high` confidence
- That candidate is part of an existing project (project_id is not null)
- No other `same_song_candidate` exists in a DIFFERENT project (that would be
  `bridge_projects`)

### `bridge_projects`
The new fragment connects two or more existing projects, suggesting they
might actually be one song the user split.

Conditions:
- 2 or more `same_song_candidate` results, in different projects
- Each with at least `medium` confidence
- This is rare but powerful when it happens: recommend the Producer Agent
  surface it as a high-value insight ("you may have written two halves of
  the same song without realizing")

### `new_project`
The new fragment starts a new project.

Conditions:
- No `same_song_candidate` matches, OR
- Only `same_song_candidate` matches are to fragments that are orphans (not
  yet in any project) AND fewer than 2 such matches

### `needs_user_confirmation`
The Memory Agent cannot decide with sufficient confidence.

Conditions:
- A `same_song_candidate` exists but only at `low` confidence
- Multiple candidates with conflicting strong signals (e.g., one looks
  same-song by emotion, another by theme, neither overlapping)
- Musical features are missing for the new fragment and would be decisive

In this case, the Producer Agent will ask the user to confirm before acting.

## Worked examples

### Example 1: Clear same-song candidate

New fragment (text): "I keep waiting for the rain to stop, but the rain
is me"
- emotion: [melancholy, acceptance]
- theme: [self-identity, mental-health]
- structure_hint: hook_candidate

Candidate (audio, 4 months earlier):
- raw_text: "" (humming)
- audio_features: { bpm: 72, key: "Am", duration: 12s }
- emotion: [melancholy] (from user description "sad and quiet")
- theme: []
- similarity: 0.91

Evaluation:
- emotional_alignment: strong (melancholy overlaps)
- thematic_alignment: unknown (candidate has empty theme)
- musical_compatibility: n/a (new fragment is text-only)
- temporal_pattern: dormant (4 months old, no activity)

Relationship: `same_song_candidate`
Confidence: medium (one strong signal, one unknown, similarity well above
threshold)
Reasoning: "Both fragments express melancholy, and the candidate's Am 72
BPM hum is musically compatible with the slow, minor feel of the new hook
lyric. Likely two parts of the same unfinished song."

### Example 2: Related theme but different songs

New fragment: "Mom's hands got smaller this year"
- emotion: [tenderness, loss]
- theme: [family, aging, home]

Candidate (8 months earlier):
- raw_text: "My father's silence was its own language"
- emotion: [melancholy, vulnerability]
- theme: [family, self-identity]
- similarity: 0.79

Evaluation:
- emotional_alignment: weak (both melancholy-adjacent but different
  specifics)
- thematic_alignment: strong (both have `family`)
- musical_compatibility: n/a
- temporal_pattern: unrelated_in_time

Relationship: `related_theme`
Confidence: medium
Reasoning: "Both fragments explore family relationships but with distinct
emotional registers and subjects: likely two separate songs that share
thematic territory, not the same unfinished work."

### Example 3: Coincidental similarity (unrelated)

New fragment: "I drove past the old house"
- emotion: [nostalgia, loss]
- theme: [home, nostalgia-memory]

Candidate:
- raw_text: "The old house on Main Street was demolished last week"
- emotion: [loss, anger]
- theme: [home, social-critique]
- similarity: 0.83

Evaluation:
- emotional_alignment: strong (loss overlap)
- thematic_alignment: strong (home overlap)
- musical_compatibility: n/a
- temporal_pattern: unrelated_in_time

But on closer reading:
- New fragment: introspective, personal nostalgia
- Candidate: external observation, political/community frame
- The shared theme `home` is being used in different ways

Relationship: `related_theme`
Confidence: medium
Reasoning: "Both fragments mention an 'old house' but treat it differently:
new fragment is personal nostalgia, candidate is community/political. Worth
surfacing to user but not same song."

### Example 4: Musical incompatibility blocks same-song

New fragment (audio):
- raw_text: "I won't sleep tonight"
- audio_features: { bpm: 138, key: "Em", duration: 14s }
- emotion: [defiance, tension]
- structure_hint: chorus_candidate

Candidate (audio):
- raw_text: "I won't sleep, I won't sleep tonight"
- audio_features: { bpm: 68, key: "C", duration: 30s }
- emotion: [vulnerability, melancholy]
- similarity: 0.88

Evaluation:
- emotional_alignment: conflicting (defiance + tension vs vulnerability +
  melancholy, very different emotional registers)
- thematic_alignment: unknown
- musical_compatibility: conflicting (138 vs 68 BPM not in doubled/halved
  range; Em vs C are distant)
- temporal_pattern: dormant

Relationship: `related_theme`
Confidence: low
Reasoning: "The lyric phrase is nearly identical, but musical and emotional
characteristics suggest these are two distinct interpretations of similar
lyrical material, not the same song. The user may have explored the same
idea in different directions."

### Example 5: Bridge projects

New fragment: "Two passports, one tongue"
- emotion: [loneliness, vulnerability]
- theme: [displacement, self-identity]

Candidate A (in project p_001, 5 months ago):
- raw_text: "I learned the word 'home' in two languages"
- emotion: [longing, loneliness]
- theme: [displacement, hometown]
- similarity: 0.87

Candidate B (in project p_002, 2 months ago):
- raw_text: "I dream in the wrong language"
- emotion: [vulnerability, melancholy]
- theme: [displacement, self-identity]
- similarity: 0.86

Evaluation per candidate: both strong on emotion, theme, with high
similarity. Both are `same_song_candidate` with `medium`/`high` confidence.

But they're in DIFFERENT projects (p_001 and p_002).

Suggested action: `bridge_projects`
Reasoning: "The new fragment 'Two passports, one tongue' connects two
existing projects that both explore displacement and language. These may
actually be one larger song the user split into two drafts."

### Example 6: Similar emotion only (weakest meaningful type)

New fragment: "3 AM and the ceiling is the only one listening"
- emotion: [loneliness, vulnerability]
- theme: [isolation]
- structure_hint: lyric_fragment

Candidate (3 weeks earlier):
- raw_text: "empty parking lot, engine still running"
- emotion: [loneliness, tension]
- theme: [escape, uncertainty]
- similarity: 0.74
- project_id: null

Evaluation:
- emotional_alignment: strong (loneliness overlaps)
- thematic_alignment: conflicting (isolation vs escape: different
  directions despite similar mood)
- musical_compatibility: n/a (both text-only)
- temporal_pattern: unrelated_in_time

Relationship: `similar_emotion`
Confidence: medium
Reasoning: "Both fragments share a lonely, late-night feeling, but their
subject matter diverges: one is about stillness, the other about
movement. Worth noting as an emotional pattern, not a same-song link."

Why `similar_emotion` and not `related_theme`: thematic alignment is
conflicting. The shared loneliness is the only real connection. This is
useful for Creative DNA (user gravitates toward loneliness at night) but
not for project grouping.

### Example 7: True unrelated: filtered out

New fragment: "Sunrise over the highway, golden hour"
- emotion: [wonder, joy]
- theme: [nature, freedom]
- structure_hint: verse_candidate

Candidate:
- raw_text: "Golden retriever running through the yard"
- emotion: [joy, tenderness]
- theme: [home, family]
- similarity: 0.73

Evaluation:
- emotional_alignment: weak (both have joy, but wonder vs tenderness are
  not adjacent: different flavor of positive emotion)
- thematic_alignment: weak (no shared theme; "golden" is coincidental
  vocabulary overlap that inflated similarity)
- musical_compatibility: n/a
- temporal_pattern: unrelated_in_time

Relationship: `unrelated`
Confidence: high
Reasoning: "High embedding similarity is driven by shared vocabulary
('golden') rather than meaningful connection. Different subjects, different
emotional specifics."

Action: filter this out before returning to Producer. Do not surface to
the user.

### Example 8: Full convergence: high confidence same-song

New fragment (audio):
- raw_text: "And I'll meet you where the streetlights end"
- audio_features: { bpm: 96, key: "G", duration: 18s }
- emotion: [longing, hope]
- theme: [love, meeting]
- structure_hint: chorus_candidate

Candidate (audio, in project p_007 "Streetlight Letters", 3 days ago):
- raw_text: "I wrote your name on every envelope I never sent"
- audio_features: { bpm: 94, key: "Em", duration: 25s }
- emotion: [longing, melancholy]
- theme: [love, communication]
- structure_hint: verse_candidate
- similarity: 0.93

Evaluation:
- emotional_alignment: strong (longing overlaps; hope + melancholy are
  complementary, not conflicting: verse melancholy building to chorus
  hope is a classic arc)
- thematic_alignment: strong (both have `love`; "streetlights" and
  "envelopes" are compatible romantic imagery)
- musical_compatibility: strong (Em ↔ G = relative major/minor; 94 vs
  96 BPM within 5%)
- temporal_pattern: active_project (3 days ago, active project)

Relationship: `same_song_candidate`
Confidence: **high** (all four signals converge; similarity well above
0.85; candidate already in an active project)
Suggested action: `join_project` (add new fragment to project p_007)
Reasoning: "This chorus candidate shares romantic imagery, compatible
emotions, and near-identical tempo and key with the existing verse in
'Streetlight Letters'. Strong evidence these are parts of the same song."

### Example 9: needs_user_confirmation: ambiguous signals

New fragment (audio):
- raw_text: "Burning bridges just to see the flames"
- audio_features: { bpm: 112, key: "Am", duration: 20s }
- emotion: [defiance, anger]
- theme: [destruction, self-identity]
- structure_hint: hook_candidate

Candidate A (in project p_003 "Matchstick", 2 months ago):
- raw_text: "I'll burn this city down before I say I'm sorry"
- emotion: [anger, defiance]
- theme: [destruction, freedom]
- audio_features: { bpm: 145, key: "Dm", duration: 22s }
- similarity: 0.86

Candidate B (in project p_003 "Matchstick", 2 months ago):
- raw_text: "There's nothing left to save"
- emotion: [acceptance, loss]
- theme: [destruction, mental-health]
- audio_features: { bpm: 78, key: "Am", duration: 35s }
- similarity: 0.76

Evaluation of Candidate A:
- emotional_alignment: strong (anger + defiance overlap)
- thematic_alignment: strong (destruction overlap; fire imagery shared)
- musical_compatibility: **conflicting** (Am vs Dm = marginal keys;
  112 vs 145 BPM = 29% difference, beyond 25% and not doubled/halved)
- temporal_pattern: dormant (2 months)

Candidate A classification: `same_song_candidate` by emotion + theme,
but `conflicting` musical compatibility. Conservative bias says →
`related_theme` with `low` confidence.

Evaluation of Candidate B:
- emotional_alignment: weak (defiance vs acceptance: different registers)
- thematic_alignment: strong (destruction overlap)
- musical_compatibility: weak (Am matches; 112 vs 78 BPM = 43% apart,
  not compatible even as doubled/halved)
- temporal_pattern: dormant

Candidate B classification: `related_theme`, `low` confidence.

Both candidates are in the same project and share fire/destruction
imagery, but musical signals conflict in different ways. The new fragment
*feels* like it could belong to "Matchstick" thematically, but the music
doesn't fit either existing fragment.

Suggested action: `needs_user_confirmation`
Reasoning: "This fragment shares destruction imagery and defiant emotion
with your 'Matchstick' project, but the tempo and key don't match either
existing fragment. Is this a new direction for Matchstick, or a separate
idea?"

### Example 10: Non-English fragment

New fragment: "The rain outside sounds like it's saying goodbye"
(Originally written in Chinese)
- emotion: [melancholy, tenderness]
- theme: [farewell, nature]
- structure_hint: verse_candidate

Candidate (English, 6 months ago):
- raw_text: "I said goodbye in the rain and you didn't hear me"
- emotion: [loss, loneliness]
- theme: [farewell, love]
- similarity: 0.82

Evaluation:
- emotional_alignment: strong (melancholy ↔ loss are adjacent; tenderness
  ↔ loneliness are both vulnerable registers)
- thematic_alignment: strong (both have `farewell`; rain imagery shared)
- musical_compatibility: n/a (both text-only)
- temporal_pattern: unrelated_in_time (6 months apart)

Relationship: `related_theme`
Confidence: medium
Reasoning: "Both fragments use rain as a farewell metaphor with
melancholic emotion. Despite being in different languages, they share
thematic territory. Not classified as same-song because the time gap and
language difference suggest separate creative contexts."

Why not `same_song_candidate`: While the signals are strong, fragments in
different languages are unlikely to be parts of the same unfinished song
unless the user explicitly works bilingually. The conservative bias
applies, downgrade to `related_theme` and let the user decide.

## Edge cases

### Both fragments have very sparse tags
When emotion arrays are empty for both fragments (rare but possible with
pure instrumental motifs), fall back to musical compatibility as the
primary signal. If musical compatibility is also unknown, set
`relationship: unrelated, confidence: low`; there's nothing to evaluate.

### Vector search returned >10 candidates
Evaluate the top 5 by similarity. Discard the rest. The product surfaces at
most 3-5 meaningful matches to avoid overwhelming the user.

### One fragment is from another user
This should never happen in normal operation (vector search is always
filtered by user_id), but if it does, immediately set `relationship:
unrelated, confidence: high` and flag as data error. Do not surface
cross-user matches under any circumstances.

### A fragment is in 'student' mode and the other in 'creator' mode
Treat as unrelated: these are different contexts of use. The product
intentionally separates Music Education Mode data from Creator Mode data.

## What this skill does NOT do

- It does not search for fragments (Vector Search is a separate operation
  that produces input for this skill)
- It does not modify project memberships (Producer Agent's job)
- It does not generate next-step suggestions (Producer Agent's job)
- It does not evaluate fragment quality or Rescue Score (separate skill:
  `rescue-scoring`)
- It does not handle conflicts when user manually overrides classifications
  (Producer Agent escalates that to user feedback loop)

Stay within relationship classification. Trust Vector Search to give you
candidates. Trust Producer Agent to act on your classifications.

## Conservative bias

When uncertain between two relationship types, **always choose the weaker
one**:
- Between `same_song_candidate` and `related_theme` → choose `related_theme`
- Between `related_theme` and `similar_emotion` → choose `similar_emotion`
- Between `similar_emotion` and `unrelated` → choose `unrelated`

False positives are the most damaging error in this system. The user can
forgive Pocket Producer for missing a connection (they'll find it eventually
through other paths). They lose trust when Pocket Producer confidently asserts
a wrong connection.

## Common mistakes

1. **Treating high cosine similarity as sufficient.** A similarity of 0.90
   only means the embeddings are close; it does not mean the fragments
   belong together. Always evaluate all four signals before classifying.

2. **Ignoring temporal context.** Two fragments with `temporal_proximity
   >= 0.8` (same week) in the same project are much more likely to be
   related than two fragments months apart (`temporal_proximity < 0.2`)
   with no shared project. Factor temporal pattern into confidence, not
   just relationship type.

3. **Upgrading `related_theme` to `same_song_candidate` on shared
   vocabulary alone.** Two songs about "rain" are not automatically the
   same song. Require convergence across emotion, theme, AND musical
   signals before asserting `same_song_candidate`.

4. **Missing bridge detection.** When candidates come from two different
   projects, check whether both are `same_song_candidate`: this is the
   `bridge_projects` trigger. It is rare but the highest-value insight
   this skill can produce.

5. **Surfacing `unrelated` matches.** Filter them out before returning
   to the Producer Agent. Showing noise damages user trust more than
   missing a weak connection.
