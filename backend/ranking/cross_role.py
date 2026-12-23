"""Experimental complementary-part retrieval on stored audio evidence."""

from dataclasses import replace

import numpy as np

from ranking import beat_sync
from ranking.cosine_core import InsufficientContextError
from ranking.grouping import pair_fusion_score
from ranking.schemas import RankedCandidate, RankEvidence, RankResponse
from tools.part_evidence import _frames, _harmony, _onset, _role

RATE = beat_sync.SAMPLE_RATE


def attack_offset(left, right, *, anchored=False):
    """Return candidate placement in analysis hops and attack correlation."""
    if left is None or right is None:
        return None
    n = min(len(left.onset), len(right.onset))
    if n < 6 * RATE / beat_sync.HOP_LENGTH:
        return None
    x, y = _onset(left.onset[:n]), _onset(right.onset[:n])
    # Seek a shared attack pattern within +/-1.25 s. No rolling across the ends.
    radius = 2 if anchored else round(1.25 * RATE / beat_sync.HOP_LENGTH)
    corr = np.correlate(x, y, "full")[n - 1 - radius : n + radius]
    if np.ptp(corr) < 1e-8:
        return None
    lag = int(corr.argmax()) - radius
    return lag, float(corr.max())


def temporal_fit(left, right, *, anchored=False):
    """Contrast simultaneous changes with unordered pitch classes at a common lag.

    This is a research comparison, separate from the session-grid Beat Fit ranker.
    The search window is symmetric and is identical for both test conditions.
    """
    match = attack_offset(left, right, anchored=anchored)
    if match is None:
        return None
    lag, strength = match
    n = min(len(left.onset), len(right.onset))

    # Compare the same sounding interval in both parts at the inferred offset.
    def pooled(clip, start):
        return _harmony(
            replace(clip, rms=clip.rms[start:], chroma=clip.chroma[:, start:]), n - abs(lag)
        )

    a, a_mask = pooled(left, max(lag, 0))
    b, b_mask = pooled(right, max(-lag, 0))
    mask = a_mask & b_mask
    if mask.sum() < 10:
        return None
    a, b = a[mask], b[mask]
    lift = (a * b).sum(axis=1).mean() - a.mean(axis=0) @ b.mean(axis=0)
    return strength, float(lift)


def role(doc):
    """Explicit part tags override the optional zero-shot classification."""
    label = _role(doc)
    if label or "tags" in (doc.get("user_edited_fields") or []):
        return label
    hint = doc.get("role_hint")
    if hint == "vocal":
        return "voice"
    if hint in ("chords", "bass", "percussion"):
        return "backing"
    return None


def _vector(doc):
    return ((doc.get("representations") or {}).get("audio_semantic") or {}).get("vector")


def _order(rows, *, role_bonus=True):
    """Average ranks of acoustic fit, rhythm and harmony. Ties share a rank."""
    from scipy.stats import rankdata

    if not rows:
        return []
    # Prefer complementary roles. Unknown roles remain discoverable.
    views = np.asarray([row["signals"] for row in rows])
    ranks = rankdata(views, axis=0) / len(rows)
    for row, contributions in zip(rows, ranks):
        row["score"] = float(role_bonus and row["complement"]) + float(contributions.mean())
        row["parts"] = contributions / 3
    return sorted(rows, key=lambda r: (-r["score"], r["id"]))


def _fit_rows(source, peers, weights, *, cross_recording=False):
    """Rank unplaced recordings without choosing project membership or placement."""
    from ranking.sketch_match import instrument

    query = _frames(source)
    kind = role(source)
    primary = instrument(source) if cross_recording else None
    rows = []
    for peer in peers:
        if peer["_id"] == source["_id"]:
            continue
        other = role(peer)
        second = instrument(peer) if cross_recording else None
        if cross_recording:
            if (primary and primary == second) or kind == other == "voice":
                continue
            if second:
                other = "backing"
        elif (
            kind
            and other == kind
            and all(
                "tags" in (d.get("user_edited_fields") or []) or not d.get("role_hint")
                for d in (source, peer)
            )
        ):
            continue
        try:
            fit = temporal_fit(query, _frames(peer))
            if fit is None:
                continue
            fusion = pair_fusion_score(
                weights,
                _vector(source),
                _vector(peer),
                source.get("bpm"),
                peer.get("bpm"),
                source.get("key"),
                peer.get("key"),
                source.get("tags") or [],
                peer.get("tags") or [],
            )
        except (ValueError, TypeError):
            continue
        if not np.isfinite([fusion, *fit]).all():
            continue
        rows.append(
            {
                "id": str(peer["_id"]),
                "title": peer.get("title") or "Untitled recording",
                "role": other,
                "complement": bool(kind and other and kind != other),
                "can_pair": not source.get("project_id") and not peer.get("project_id"),
                "signals": [fusion, *fit],
            }
        )
    return rows


def shortlist_rows(rows, kind, blend):
    """Keep the two vocal-contrast slots, then order all remaining alternatives."""
    from scipy.stats import rankdata

    if not all(r.get("learned") is not None for r in rows):
        blend = 0

    def ordered(pool):
        ranked = _order(pool, role_bonus=False)
        if blend and ranked:
            learned = rankdata([r["learned"] for r in ranked]) / len(ranked)
            for row, value in zip(ranked, learned):
                row["score"] = row["score"] * (1 - blend) + value * blend
            ranked.sort(key=lambda r: (-r["score"], r["id"]))
        return ranked

    contrast = [r for r in rows if (kind == "voice") != (r["role"] == "voice")]
    priority = ordered(contrast)[:2]
    seen = {r["id"] for r in priority}
    return priority + ordered([r for r in rows if r["id"] not in seen])


def _across(source, peers, rows, model):
    from ranking import pulse_match
    from ranking.sketch_match import compare, extract, instrument

    clip = _frames(source)
    x = extract(clip)
    if x is None:
        return []

    pulse = pulse_match.profile(clip) if model.net and model.mix < 1 else None
    grid = model.clock.predict(clip) if model.clock else None
    accepted = []
    for r in rows:
        peer = peers[r["id"]]
        other = _frames(peer)
        y = extract(other)
        if y is None:
            continue
        drum = "drums" in (instrument(source), instrument(peer))
        features = pulse_match.compare(pulse, pulse_match.profile(other)) if pulse else None
        shared = (
            pulse_match.agreement(grid, model.clock.predict(other)) if grid is not None else None
        )
        ratio = model.strength(model.score(compare(x, y), drum, features, shared), drum, len(rows))
        if ratio >= 1:
            r.update(strength=float(ratio), basis="pulse" if drum else "pulse_pitch")
            accepted.append(r)
    return sorted(accepted, key=lambda r: (-r["strength"], r["id"]))[:3]


def _taste(source, peer, *, include_motion=False):
    """Small, symmetric pair descriptors for on-device use. Never expose raw embeddings."""
    from ranking.sketch_match import compare, extract, instrument

    a, b = extract(_frames(source)), extract(_frames(peer))
    if a is None or b is None:
        return {}
    x = compare(a, b)
    kinds = {instrument(source), instrument(peer)}
    left, right = np.asarray(_vector(source)), np.asarray(_vector(peer))
    timbre = float(left @ right) / max(1e-9, np.linalg.norm(left) * np.linalg.norm(right))
    values = [
        *x[[0, 1, 6, 7, 12, 13, 15, 17, 18]],
        timbre,
        float("voice" in (role(source), role(peer))),
        *(float(k in kinds) for k in ("guitar", "piano", "drums")),
    ]
    if include_motion and "drums" not in kinds:
        from ranking.library_match import motion

        values.extend(motion(_frames(source), _frames(peer)))
    return {"taste": np.round(np.clip(values, -1, 1), 3).tolist()}


def find_fits(
    source,
    peers,
    weights,
    *,
    network=None,
    target="any",
    sketch=None,
    personal=False,
    refresh=None,
    compare_only=False,
    harmony=False,
):
    """Use a calibrated cutoff for cross-recording search when requested.

    Related search keeps two voice-contrast suggestions and an open comparison.

    Rank within the contrast pool so many similar takes cannot skew it.
    A missing vocal label is never reported to the musician as proof of backing.
    """
    from ranking.sketch_match import instrument

    if sketch is not None:
        source = sketch.route(source)
        peers = (sketch.route(p) for p in peers)

    def matches(p):
        if sketch is not None and instrument(p):
            return target in ("any", "backing")
        return target == "any" or role(p) == target

    eligible = (p for p in peers if matches(p) and p["_id"] != source["_id"])
    if harmony:
        from ranking.harmonic_search import audition

        head = getattr(getattr(sketch, "library", None), "harmonic", None)
        return audition(source, eligible, role, head, refresh, personal) if head else []
    library_scores = None
    if sketch is not None and sketch.library is not None:
        from ranking.library_match import retrieve

        eligible, library_scores = retrieve(
            sketch, source, eligible, role, compare_only=compare_only
        )
        if refresh is not None:
            eligible = refresh(eligible)
    by_id = {str(p["_id"]): p for p in eligible}
    rows = _fit_rows(source, by_id.values(), weights, cross_recording=sketch is not None)
    blend = 0
    if network is not None and rows and sketch is None:
        from ranking.part_match import describe, feature_grid

        query = describe(_frames(source))
        clips = [describe(_frames(by_id[r["id"]])) for r in rows]
        if query is not None and all(c is not None for c in clips):
            scores = network.score(feature_grid([query], clips))[0]
            if np.isfinite(scores).all():
                blend = network.blend
                for row, value in zip(rows, scores):
                    row["learned"] = float(value)
    if library_scores is not None:
        query = _frames(source)
        accepted = []
        limit = 12 if personal or compare_only else 3
        if not compare_only and sketch.library.reference_cuts is not None:
            limit = min(limit, sum(library_scores[r["id"]].reference for r in rows))
        for row in rows:
            item = library_scores[row["id"]]
            score, drum = item.score, item.drum
            if sketch.library.context is not None:
                score += sketch.library.context.refine(query, _frames(by_id[row["id"]]), drum)
                if sketch.library.agreement is not None:
                    score = sketch.library.agreement.score(item.baseline, score)
                if not compare_only and not item.reference and score < item.cutoff:
                    continue
            elif not drum:
                score += sketch.library.bonus(query, _frames(by_id[row["id"]]))
            row.update(
                strength=score + 0.1 * row["complement"], basis="pulse" if drum else "pulse_pitch"
            )
            accepted.append(row)
        shortlist = sorted(accepted, key=lambda r: (-r["strength"], r["id"]))[:limit]
    elif sketch is not None:
        shortlist = _across(source, by_id, rows, sketch.for_pool(len(by_id)))
    else:
        shortlist = shortlist_rows(rows, role(source), blend)[:3]
    return [
        {
            "id": r["id"],
            "title": r["title"],
            "role": r["role"],
            "complement": r["complement"],
            "can_pair": not compare_only and r["can_pair"],
            "rhythm": round(r["signals"][1], 3),
            "harmony": round(r["signals"][2], 3),
            "fusion": round(r["signals"][0], 3),
            **({"sketch_basis": r["basis"]} if sketch is not None else {}),
            **(
                _taste(
                    source,
                    by_id[r["id"]],
                    include_motion=sketch is not None and sketch.library is not None,
                )
                if personal
                else {}
            ),
            **({"part_match": round(r["learned"], 3)} if blend else {}),
        }
        for r in shortlist
    ]


class CrossRoleRanker:
    """The DAW supplies a fixed clock. Never seek or shift an inserted region."""

    model_id = "cross-role-v1"
    model_card = {
        "id": model_id,
        "task": "experimental complementary-part retrieval",
        "type": "Fusion, shared-beat attacks and pitch classes, ranked within the request",
        "limitations": [
            "Requires session audio and shared beat evidence",
            "An audition suggestion cannot establish song membership",
        ],
    }

    def __init__(self, weights):
        self.weights = np.asarray(weights)

    def healthy(self):
        return True

    def rank(self, request):
        from ranking.features import key_match, serving_key, tag_overlap, tempo_match

        session = request.session
        if not session.session_beats or not session.region_audio_embeddings:
            raise InsufficientContextError("Need session audio on a beat grid")
        grid = session.session_beats.model_dump()
        regions = np.asarray(session.region_audio_embeddings, dtype=float)
        if regions.ndim != 2 or not np.isfinite(regions).all():
            raise InsufficientContextError("Invalid session audio")
        norms = np.linalg.norm(regions, axis=1)
        regions = regions[norms > 0] / norms[norms > 0, None]
        if not len(regions):
            raise InsufficientContextError("No sounding regions")
        mean = regions.mean(axis=0)
        mean /= max(1e-12, np.linalg.norm(mean))
        kind = role({"type": "audio", "tags": session.context_tags})
        rows = []
        for candidate in request.candidates:
            other = role({"type": "audio", "tags": candidate.tags})
            if kind and kind == other:
                continue
            vec = np.asarray(candidate.audio_embedding or [], dtype=float)
            if vec.shape != mean.shape or not np.isfinite(vec).all() or not np.linalg.norm(vec):
                continue
            measured = beat_sync.candidate_measurements(
                grid,
                candidate.beat_frames,
                shared_onsets_only=True,
            )
            if not measured or not all(measured.available):
                continue
            vec /= np.linalg.norm(vec)
            # Same session conventions as Fusion. Keep the continuous logit.
            fusion = self.weights @ [
                mean @ vec,
                (regions @ vec).max(),
                tempo_match(session.bpm, candidate.bpm),
                key_match(serving_key(session.key), serving_key(candidate.key)),
                tag_overlap(session.context_tags, candidate.tags),
            ]
            harmony, rhythm = measured.values
            if np.isfinite([fusion, rhythm, harmony]).all():
                rows.append(
                    {
                        "id": candidate.fragment_id,
                        "complement": bool(kind and other),
                        "signals": [float(fusion), rhythm, harmony],
                    }
                )
        if not rows:
            raise InsufficientContextError("No compatible parts with shared beats")
        ranked = []
        for row in _order(rows)[: request.limit]:
            evidence = [
                RankEvidence(code=code, label=label, contribution=float(part), raw_value=value)
                for (code, label), value, part in zip(
                    [
                        ("model_signal", "Fusion"),
                        ("beat_rhythm", "Shared-beat attacks"),
                        ("beat_harmony", "Pitch-class overlap"),
                    ],
                    row["signals"],
                    row["parts"],
                )
            ]
            if row["complement"]:
                evidence.insert(
                    0,
                    RankEvidence(code="role_gap_fill", label="Contrasting part", contribution=1.0),
                )
            ranked.append(
                RankedCandidate(
                    fragment_id=row["id"],
                    score=row["score"],
                    evidence=evidence,
                    signals=[*row["signals"], float(row["complement"])],
                    signal_available=[True] * 4,
                )
            )
        return RankResponse(
            request_id="",
            model_id=self.model_id,
            fallback_used=False,
            implementation_revision="grid-rank-v1",
            candidates=ranked,
            signal_names=["fusion_logit", "shared_onsets", "chroma", "opposite_role"],
        )
