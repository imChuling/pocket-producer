"""Read-only project evidence for the agents and isolated incremental library trials."""

import os
from datetime import UTC, datetime
from math import isfinite

from bson import ObjectId

from ranking import arrangement, beat_sync, part_match, project_fit


def _positive(v):
    return v[0] > 0 and v[1] > 0


def assess(windows, model):
    """Only pool different members at the SAME position in their performances.

    A single high-scoring member cannot support a join. No time grid is
    fitted, and a window with an absent member never overrides that member.
    """
    if len(windows) < 2:
        return None
    margins = []
    for t in set.intersection(*(set(row) for row in windows)):
        rows = [row[t] for row in windows]
        if sum(map(_positive, rows)) < max(2, len(rows) // 2 + 1):
            continue
        score = model.margin(rows)
        if score is not None and isfinite(score):
            margins.append(score)
    return max(margins, default=None)


def from_row(row, sections=None):
    if row["kind"] == "text":
        shared = row.get("shared_written_lines", 0) >= 2
        return project_fit.Link("answer", shared, seed=shared)
    if row["kind"] != "audio":
        return project_fit.Link("separate", False, conflict=True)
    if set(row["roles"]) - {"voice", "lead", "bed", "pulse"}:
        return project_fit.Link("separate", False, conflict=bool(row["duplicate"]))
    values = list(row["vectors"].values())
    if row["duplicate"] or not values:
        return project_fit.Link("separate", False, conflict=row["duplicate"])
    # A repeated, strong rejection is distinct from a missing measurement.
    conflict = len(values) >= 2 and all(v[0] < -2 for v in values)
    support = row["mode"] in {"layer", "answer"} or any(map(_positive, values))
    score = sections.score(row["vectors"]) if sections is not None else None
    return project_fit.Link(
        row["mode"], support, seed=row["seed"], conflict=conflict, section=score
    )


def plan(order, rows, model, existing=()):
    """Replay a complete graph for a single owner. Only past edges affect each step."""
    index = {frozenset((r["a"], r["b"])): r for r in rows}
    links = {key: from_row(r, model.sections) for key, r in index.items()}

    def margin(candidate, members):
        edges = [index.get(frozenset((candidate, m))) for m in members]
        if any(not r for r in edges):
            return None
        if all(r["kind"] == "text" for r in edges):
            return 1.0 if all(r.get("shared_written_lines", 0) >= 2 for r in edges) else None
        if any(r["kind"] != "audio" or r["duplicate"] for r in edges):
            return None
        return assess([r["vectors"] for r in edges], model)

    return project_fit.evolve(order, links, margin, existing, sections=model.sections)


def append_draft(db, user_id, pid, expected, oid):
    """Append in an isolated trial. A stale plan cannot replace a mix or move a take."""

    def commit(session):
        target = {
            "_id": pid,
            "user_id": user_id,
            "fragment_ids": expected,
            "audiotool_project_id": {"$exists": False},
        }
        project = db["projects"].find_one(target, session=session)
        free = {"_id": oid, "user_id": user_id, "status": "ready", "project_id": {"$exists": False}}
        if (
            not project
            or str(oid) in expected
            or not db["fragments"].find_one(free, session=session)
        ):
            return False
        members = {
            "_id": {"$in": [ObjectId(fid) for fid in expected]},
            "user_id": user_id,
            "project_id": str(pid),
        }
        if db["fragments"].count_documents(members, session=session) != len(expected):
            return False
        attached = db["fragments"].update_one(
            free,
            {
                "$set": {
                    "project_id": str(pid),
                    "project_title": project["title"],
                    "connection_types": ["related_theme"],
                    "connection_reason": "Try with the other parts at the original pace.",
                }
            },
            session=session,
        )
        saved = db["projects"].update_one(
            target,
            {
                "$push": {"fragment_ids": str(oid)},
                "$set": {"last_activity_at": datetime.now(UTC)},
                "$unset": {
                    "next_action": "",
                    "rescue_score": "",
                    "score_breakdown": "",
                    "sections": "",
                },
            },
            session=session,
        )
        if attached.matched_count != 1 or saved.matched_count != 1:
            raise RuntimeError("Stale project draft")
        return True

    with db.client.start_session() as session:
        return session.with_transaction(commit)


def previews(db, user_id, source, requested):
    """Optional, bounded read of whole projects, not just the retrieved member."""
    paths = [
        os.getenv(k)
        for k in (
            "POCKET_PROJECT_FIT_WEIGHTS",
            "POCKET_PART_MATCH_WEIGHTS",
            "POCKET_ARRANGEMENT_WEIGHTS",
        )
    ]
    pids = [ObjectId(p) for p in sorted(requested) if ObjectId.is_valid(p)][:6]
    if not all(paths) or not pids:
        return {}
    try:
        model = project_fit.load(paths[0])
        net = part_match.load_network(paths[1])
        local = arrangement.load_model(paths[2])
    except (KeyError, ValueError, TypeError, OSError):
        return {}
    if net is None:
        return {}
    owners = {"user_id": user_id}
    projects = {}
    for p in db["projects"].find(
        {**owners, "_id": {"$in": pids}, "audiotool_project_id": {"$exists": False}},
        {"fragment_ids": 1},
    ):
        ids = p.get("fragment_ids", [])
        if (
            2 <= len(ids) <= 12
            and len(set(ids)) == len(ids)
            and all(ObjectId.is_valid(x) for x in ids)
        ):
            projects[str(p["_id"])] = ids
    if not projects:
        return {}
    ids = {ObjectId(i) for group in projects.values() for i in group}
    docs = db["fragments"].find(
        {**owners, "status": "ready", "_id": {"$in": [source, *ids]}},
        {"project_id": 1, "type": 1, "representations.beat_frames": 1},
    )
    docs = {str(x["_id"]): x for x in docs}

    def decode(x):
        return beat_sync.decode_frames((x.get("representations") or {}).get("beat_frames"))

    incoming = docs.get(str(source), {})
    if incoming.get("type") != "audio":
        return {}
    a = decode(incoming)
    if a is None:
        return {}
    result = {}
    for pid, members in projects.items():
        if str(source) in members or any(docs.get(i, {}).get("project_id") != pid for i in members):
            continue
        audio = [i for i in members if docs[i].get("type") == "audio"]
        if len(audio) < 2:
            continue
        rows = [project_fit.edge(a, decode(docs[i]), net, local) for i in audio]
        if any(v is None for v in rows):
            continue
        margin = assess([{0: v} for v in rows], model)
        result[pid] = {
            "audio_members": len(audio),
            "other_members": len(members) - len(audio),
            "corroborating": sum(bool(_positive(v)) for v in rows),
            "opening_supported": bool(margin is not None and margin >= 0),
        }
        if model.sections is not None and len(audio) == len(members):
            scores = [model.sections.score({0: v}) for v in rows]
            value = model.sections.margin(scores)
            result[pid]["cross_section_support"] = bool(value is not None and value >= 0)
    return result


def new_relations(incoming, library, windows, roles, parts, local):
    """Build only the new edges of one owner's offline library.

    Keys for windows and roles are fragment IDs, not titles or project labels.
    Reuse decoded time windows. The caller retains the graph between arrivals
    and passes confirmed memberships to plan(). A retry adds no edges.
    """
    from tools.library_review import written_overlap

    owner = incoming.get("user_id")
    previous = {doc["_id"]: doc for doc in library}
    if not owner or any(doc.get("user_id") != owner for doc in previous.values()):
        raise ValueError("Cannot compare different libraries")
    a = incoming["_id"]
    if a in previous:
        return []
    edges = []
    for b, doc in previous.items():
        row = {"a": a, "b": b, "kind": "mixed", "mode": "review", "seed": False}
        if incoming["type"] == doc["type"] == "text":
            shared = written_overlap(incoming, doc)
            row.update(
                kind="text", mode="answer" if shared else "separate", seed=bool(shared), **shared
            )
        elif incoming["type"] == doc["type"] == "audio":
            left, right = windows.get(a, {}), windows.get(b, {})
            vectors = {}
            cues = []
            scores = []
            for sec in sorted(left.keys() & right.keys()):
                x, y = left[sec], right[sec]
                v = project_fit.edge(x, y, parts, local)
                if v is not None:
                    vectors[sec] = v.tolist()
                cues.append(arrangement.compare(x, y, local))
                scores.append(float(v[0]) if v is not None else None)
            pair = [roles.get(k, "unknown") for k in (a, b)]
            decision = arrangement.decide(*pair, cues, scores)
            row.update(
                kind="audio",
                roles=pair,
                vectors=vectors,
                duplicate=any(c and c["same_preview"] for c in cues),
                mode=decision["mode"],
                seed=decision["group"],
            )
        edges.append(row)
    return edges
