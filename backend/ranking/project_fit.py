"""Local experiment: score the evidence across members before growing a draft.

The optional section score also tests parts from different phrases. A positive margin is evidence
for a trial, not permission to move an existing recording or to retime it.
"""

import json
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np

from ranking import arrangement, part_match

VERSION = "project-fit-v1"
WIDTH = 2 + arrangement.DIM


def edge(left, right, parts, local):
    """One performance window in recorded time. No pitch or tempo corrections."""
    signal = arrangement.design(left, right)
    if signal is None:
        return None
    a, b = part_match.describe(left), part_match.describe(right)
    if a is None or b is None:
        return None
    score = parts.score(part_match.features(a, b))
    return np.r_[score, signal @ local[:-1] + local[-1], signal]


def pool(rows):
    """Set statistics keep the weakest match as well as the strongest."""
    x = np.asarray(rows, float)
    if x.ndim != 2 or len(x) < 2 or not np.isfinite(x).all():
        return None
    return np.concatenate((x.mean(0), x.min(0), x.max(0), x.std(0)))


@dataclass(frozen=True)
class Sections:
    """Cross-section evidence only. Never determines playback or creates seeds."""

    weights: np.ndarray
    member_cut: float
    project_cut: float

    def score(self, windows):
        if not windows:
            return None
        x = np.asarray(list(windows.values()), float)
        if x.ndim != 2 or x.shape[1] != WIDTH or not np.isfinite(x).all():
            return None
        return float(x.mean(0) @ self.weights)

    def margin(self, scores):
        # A high average alone can be the result of one strong bridge.
        valid = sorted((s for s in scores if s is not None), reverse=True)
        needed = max(2, len(scores) // 2 + 1)
        if len(valid) < needed:
            return None
        return min(sum(valid) / len(valid), valid[needed - 1]) - self.project_cut

    def review(self, cues):
        if any(c.conflict for c in cues):
            return None
        scores = [c.section for c in cues]
        margin = self.margin(scores)
        if margin is None:
            return None
        # Two independent arrangement links can corroborate different phrases.
        direct = sorted(
            c.section
            for c in cues
            if c.section is not None and c.mode in {"answer", "layer"} and c.support
        )
        if not direct or direct[-1] < self.member_cut:
            return None
        if len(direct) >= 2 and sum(c.support for c in cues) > len(cues) // 2:
            return max(margin, direct[-2] - self.member_cut)
        return margin


@dataclass(frozen=True)
class Model:
    coefficients: np.ndarray
    threshold: float
    sections: Sections | None = None

    def margin(self, rows):
        x = pool(rows)
        if x is None:
            return None
        return float(x @ self.coefficients[:-1] + self.coefficients[-1] - self.threshold)


@lru_cache(maxsize=2)
def load(path):
    data = json.loads(Path(path).read_text())
    w = np.asarray(data["coefficients"], float)
    threshold = float(data["threshold"])
    if (
        data["version"] != VERSION
        or w.shape != (4 * WIDTH + 1,)
        or not np.isfinite(w).all()
        or not np.isfinite(threshold)
    ):
        raise ValueError("Invalid project model")
    spec = data.get("sections")
    if spec is None:
        return Model(w, threshold)
    if not isinstance(spec, dict):
        raise ValueError("Invalid cross-section model")
    weights = np.asarray(spec["weights"], float)
    low, high = float(spec["member_cut"]), float(spec["project_cut"])
    if (
        spec["version"] != 1
        or weights.shape != (WIDTH,)
        or not np.isfinite(weights).all()
        or not 0 < low < high < np.inf
    ):
        raise ValueError("Invalid cross-section calibration")
    return Model(w, threshold, Sections(weights, low, high))


@dataclass(frozen=True)
class Link:
    mode: str
    support: bool
    seed: bool = False
    conflict: bool = False
    section: float | None = None


def choose(links, projects, margins):
    """Require a direct musical link, corroboration, and an uncontested project."""
    candidates = []
    for pid, ids in projects.items():
        margin = margins.get(pid)
        if margin is None or not np.isfinite(margin) or margin < 0:
            continue
        unique = set(ids)
        cues = [links[k] for k in unique if k in links]
        if (
            not any(c.support and c.mode in {"answer", "layer"} for c in cues)
            or any(c.conflict for c in cues)
            or sum(c.support for c in cues) < max(2, len(unique) // 2 + 1)
        ):
            continue
        candidates.append(pid)
    return candidates[0] if len(candidates) == 1 else None


@dataclass(frozen=True)
class Event:
    kind: str
    trigger: str
    members: tuple[str, ...]


def evolve(order, edges, margin, existing=(), *, sections=None):
    """Replay arrivals. Existing memberships are immutable. No future edges are read.

    After a seed or join, search all previously unassigned takes again.
    A single bridge never merges projects. The caller supplies one owner's data.
    """
    projects = {i: tuple(p) for i, p in enumerate(existing)}
    assigned = [x for p in projects.values() for x in p]
    if len(set(assigned)) != len(assigned):
        raise ValueError("Conflicting membership")
    seen = set(assigned)
    pending = []
    events = []
    for trigger in order:
        if trigger in seen:
            continue
        seen.add(trigger)
        pending.append(trigger)
        while True:

            def partner(x, y):
                return edges.get(frozenset((x, y)))

            proposals = []
            contested = set()
            for x in pending:
                links = {y: c for p in projects.values() for y in p if (c := partner(x, y))}
                possible = {
                    i: p
                    for i, p in projects.items()
                    if sum(y in links and links[y].support for y in p) >= 2
                }
                margins = {i: margin(x, p) for i, p in possible.items()}
                pid = choose(links, possible, margins)
                if pid is not None:
                    proposals.append((margins[pid], x, pid))
                elif any(v is not None and v >= 0 for v in margins.values()):
                    contested.add(x)
                elif sections is not None:
                    # A second pass only on abstentions. No override of competing fits.
                    fits = []
                    for i, members in projects.items():
                        if not all(y in links for y in members):
                            continue
                        value = sections.review([links[y] for y in members])
                        if value is not None and value >= 0:
                            fits.append((value, x, i))
                    if len(fits) == 1:
                        proposals.extend(fits)
                    elif fits:
                        contested.add(x)
            if proposals:
                _, x, pid = max(proposals, key=lambda v: v[0])
                projects[pid] += (x,)
                pending.remove(x)
                events.append(Event("join", trigger, projects[pid]))
                continue
            seeds = []
            for i, x in enumerate(pending):
                for y in pending[i + 1 :]:
                    c = partner(x, y)
                    if (
                        c
                        and c.seed
                        and c.support
                        and not c.conflict
                        and x not in contested
                        and y not in contested
                    ):
                        seeds.append((x, y))
            counts = Counter(x for pair in seeds for x in pair)
            ready = [(x, y) for x, y in seeds if counts[x] == counts[y] == 1]
            if not ready:
                break
            x, y = ready[0]
            projects[len(projects)] = (x, y)
            pending.remove(x)
            pending.remove(y)
            events.append(Event("create", trigger, (x, y)))
    return events
