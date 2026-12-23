"""Local snapshot repair and evidence shared by the grouping agents."""

import unicodedata
from collections import defaultdict
from copy import deepcopy


def reconcile(fragments, projects):
    """Pure repair for a complete snapshot. Never apply a partial query as a snapshot."""
    fs, ps = deepcopy(fragments), deepcopy(projects)
    ordinary = {(p["user_id"], str(p["_id"])): p for p in ps if not p.get("audiotool_project_id")}
    candidates = defaultdict(set)
    assigned = defaultdict(list)
    for (owner, pid), p in ordinary.items():
        for fid in p.get("fragment_ids", []):
            candidates[owner, str(fid)].add(pid)
    for f in fs:
        uid, fid = f["user_id"], str(f["_id"])
        old = str(f.get("project_id") or "")
        possible = candidates[uid, fid]
        pid = (
            old if (uid, old) in ordinary else next(iter(possible)) if len(possible) == 1 else None
        )
        if old and pid != old:
            for key in (
                "project_id",
                "project_title",
                "connection_reason",
                "connection_types",
                "agent_narrative",
                "grouping_decided_by",
                "grouping_decision",
            ):
                f.pop(key, None)
        if pid:
            assigned[uid, pid].append(fid)
            f.update(project_id=pid, project_title=ordinary[uid, pid].get("title", ""))
    for key, p in ordinary.items():
        members = assigned[key]
        keep = set(members)
        ordered = list(
            dict.fromkeys([str(x) for x in p.get("fragment_ids", []) if str(x) in keep] + members)
        )
        if ordered != p.get("fragment_ids") or len(ordered) < 2:
            for field in (
                "next_action",
                "score_breakdown",
                "connection_reasons",
                "connection_types",
                "sections",
            ):
                p.pop(field, None)
            p["rescue_score"] = None
        p["fragment_ids"] = ordered
        if (mix := p.get("mix")) and not {mix.get("left"), mix.get("right")} <= keep:
            p.pop("mix")
    return fs, ps


def section_evidence(envelope, fps, bpm):
    """Review ~12s sections. A long stable ending cannot explain a sparse introduction."""
    import numpy as np

    from tools.audio_features import _periodic_accents

    if not bpm or bpm <= 0 or fps <= 0 or len(envelope) < fps * 36:
        return {}
    parts = np.array_split(envelope, round(len(envelope) / (fps * 12)))
    hits = gap = longest = 0
    for part in parts:
        if _periodic_accents(part, fps, bpm):
            hits += 1
            gap = 0
        else:
            gap += 1
            longest = max(longest, gap)
    support = hits / len(parts)
    result = {"section_support": round(support, 3), "unsupported_run": longest}
    if support < 0.8 or longest >= 2:
        result.update(confidence="low", reason="inconsistent_sections")
    return result


def section_role(winners):
    """Offline CLAP votes. A voice and instruments can enter at different times."""
    from collections import Counter

    votes = Counter(winners)
    if votes["music"] >= 2:
        return "mix"
    if votes["music"] or (votes["voice"] and votes["backing"]):
        return "uncertain"
    for name, role in (("voice", "voice"), ("backing", "instrument"), ("pulse", "pulse")):
        if votes[name] >= 2 and votes[name] * 2 > len(winners):
            return role
    return "uncertain"


def audition_candidate(left, right, values):
    """Offline listening queue only. Positive Part Match logits are not probabilities."""
    if {left, right} not in ({"voice", "pulse"}, {"voice", "instrument"}):
        return False
    return len(values) >= 2 and sum(v > 0 for v in values) * 2 > len(values)


def musical_input(doc):
    """Scoped evidence view. Preserve explicit edits and leave legacy cards intact."""
    af = doc.get("audio_features") or {}
    rhythm = af.get("rhythm") or {}
    if not rhythm:
        return doc
    fields = doc.get("user_edited_fields") or []
    result = dict(doc)
    if rhythm.get("confidence") in ("low", "ambiguous") or rhythm.get("section_support", 1) < 0.8:
        result["audio_features"] = dict(af, bpm=None)
        if "bpm" not in fields:
            result["bpm"] = None
    elif "bpm" in af and "bpm" not in fields:
        result["bpm"] = af["bpm"]
    if "estimated_key" in af and "key" not in fields:
        key = af["estimated_key"]
        result["key"] = key + "m" if key and af.get("estimated_mode") == "minor" else key
    return result


def written_overlap(a, b):
    """A review cue only. Exclude transcripts, repeated hooks and section headings."""

    def lines(doc):
        text = doc.get("raw_text") or doc.get("text") or ""
        for line in text.splitlines():
            if line.strip().startswith(("[", "(")):
                continue
            clean = "".join(
                c for c in unicodedata.normalize("NFKC", line).casefold() if c.isalnum()
            )
            if len(clean) >= 16 or sum("\u4e00" <= c <= "\u9fff" for c in clean) >= 8:
                yield clean

    if a.get("type") == b.get("type") == "text":
        count = len(set(lines(a)) & set(lines(b)))
        if count >= 2:
            return {"shared_written_lines": count}
    return {}


def grounded_action(proposal, fragments):
    """Fall back to a reversible audition when an edit lacks measured support."""
    import re

    if not isinstance(proposal, dict) or not isinstance(proposal.get("action"), str):
        return proposal
    takes = [musical_input(f) for f in fragments if f.get("type") == "audio"]
    if not any((f.get("audio_features") or {}).get("rhythm") for f in takes):
        return proposal
    action = proposal["action"]
    timing = (
        r"bpm|time[\s-]*stretch|quantiz|quantis|tempo|speed up|slow down|量化|变速|调速|节拍网格"
    )
    pitch = r"transpos|semitone|pitch[\s-]*shift|(?:major|minor) key|移调|升调|降调|半音"
    if (re.search(timing, action, re.I) and any(not f.get("bpm") for f in takes)) or (
        re.search(pitch, action, re.I) and any(not f.get("key") for f in takes)
    ):
        return {
            "action": (
                "Listen to the first phrase of each take at its recorded speed and pitch. "
                "Try moving just the second entrance, then compare the two endings."
                if len(takes) > 1
                else "Listen at the recorded speed and pitch. Mark the end of the first phrase."
            ),
            "estimated_time": "5 min",
        }
    return proposal
