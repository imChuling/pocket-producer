"""Offline paired-stem diagnostic. No inference APIs, production writes or fitting.

Run with HF_HUB_OFFLINE=1 and cached MS-CLAP weights. Blocks follow paired_music.py.
Every query has exactly one same-song candidate. Roles are supplied by the archive.
"""
import argparse
import os
from pathlib import Path

import numpy as np
from paired_music import as_pair, pairs
from scipy.stats import rankdata

from ranking import beat_sync
from ranking.cross_role import attack_offset, temporal_fit
from ranking.fusion_ranker import load_weights
from ranking.grouping import pair_signals
from tools.audio_features import _measure
from tools.part_evidence import _frames, voice_and_backing

WEIGHTS = Path(__file__).resolve().parents[1] / "backend/artifacts/fusion-deploy/weights.json"
RATE = beat_sync.SAMPLE_RATE
SIZE = 16


def extract(pair, model):
    docs = as_pair([beat_sync.frames(y, RATE) for y in pair])
    for y, doc in zip(pair, docs):
        features = _measure(y, RATE)
        key = features.get("estimated_key")
        if key and features.get("estimated_mode") == "minor":
            key += "m"
        doc.update(key=key, bpm=features.get("bpm"), vector=model.encode_audio(y, RATE).tolist())
    return docs


def compare(source, candidates, weights):
    """Compute all scores without access to the correct index."""
    rows = []
    query = _frames(source)
    for peer in candidates:
        signals = pair_signals(
            source["vector"], peer["vector"], source["bpm"], peer["bpm"],
            source["key"], peer["key"], source["tags"], peer["tags"],
        )
        cue = voice_and_backing(source, peer)
        strong = bool(cue.get("shared_rhythm_seconds") or cue.get("repeated_alignment"))
        clip = _frames(peer)
        rows.append((signals[0], np.dot(signals, weights), strong,
                     temporal_fit(query, clip), temporal_fit(query, clip, anchored=True)))

    cosine, fusion, flags, fits, fixed = zip(*rows)
    # Each view gets a vote based on its rank, independent of raw score scales.
    # Fall back to Fusion for the entire query if any comparison lacks timing.
    base = rankdata(fusion)
    result = {
        "cosine": cosine, "fusion": fusion,
        "cue_then_fusion": base + len(rows) * np.array(flags),
    }
    available = None not in fits and None not in fixed
    for name, measurements in (("anchored", fixed), ("flexible", fits)):
        if available:
            rhythm, pitch = zip(*measurements)
            timing = rankdata(rhythm) + rankdata(pitch)
            result[name] = timing
            result[name + "_fusion"] = base + timing
        else:
            result[name] = result[name + "_fusion"] = base
    return result, available


def top_k(scores, target, k):
    """Expected hit with uniform tie breaking. All-equal scores yield k / N."""
    values = np.asarray(scores)
    better = np.count_nonzero(values > values[target])
    tied = np.count_nonzero(values == values[target])
    return min(1., max(0., (k - better) / tied))


def evaluate(records, weights):
    if len(records) != SIZE:
        raise ValueError("Expected a complete block of 16 song pairs")
    counts = {}
    for offset in (0, 1):
        for role in (0, 1):
            candidates = [r[offset][1-role] for r in records]
            totals = {}
            available = 0
            for i, record in enumerate(records):
                scores, measured = compare(record[0][role], candidates, weights)
                available += measured
                for name, values in scores.items():
                    totals.setdefault(name, np.zeros(2))
                    totals[name] += [top_k(values, i, k) for k in (1, 3)]
            counts[offset, role] = (available, totals)
    return counts


def offset_hits(records):
    """Post-hoc check on known pairs only. Ground truth never enters ranking."""
    for offset in (0, 1):
        expected = offset * RATE / beat_sync.HOP_LENGTH
        for role in (0, 1):
            matches = [attack_offset(_frames(r[0][role]), _frames(r[offset][1-role]))
                       for r in records]
            hits = sum(m is not None and abs(m[0] - expected) <= 2 for m in matches)
            print(f"Offset within two hops, {offset}s, role {role}, {hits}/{len(matches)}")


def report(blocks):
    for offset in (0, 1):
        for role, label in enumerate(("vocal query", "backing query")):
            rows = [block[offset, role] for block in blocks]
            print(f"{label}, candidate offset {offset}s, timing {sum(x[0] for x in rows)}"
                  f"/{SIZE*len(rows)} queries, fractional hits @1 and @3")
            for name in rows[0][1]:
                first, three = sum(totals[name] for _, totals in rows)
                print(f"  {name:18s} {first:6.2f} {three:6.2f}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--blocks", type=int, choices=range(1, 7), default=6)
    args = parser.parse_args()
    if os.getenv("HF_HUB_OFFLINE") != "1":
        parser.error("Set HF_HUB_OFFLINE=1 and use locally cached weights")
    import torch

    from ranking.adapters.msclap import MsClapAdapter

    torch.set_num_threads(2)
    model = MsClapAdapter()
    weights = load_weights(WEIGHTS)["weights"]
    records, blocks = [], []
    for pair in pairs(args.archive, SIZE * args.blocks):
        records.append([extract([y[t*RATE:(t+10)*RATE] for y in pair], model) for t in (0, 1)])
        if len(records) == SIZE:
            blocks.append(evaluate(records, weights))
            offset_hits(records)
            records = []
            print(f"Finished block {len(blocks)}", flush=True)
    print("First blocks")
    report(blocks[:2])
    if len(blocks) > 2:
        print("Additional blocks")
        report(blocks[2:])
    print("All blocks, pooled directions")
    for offset in (0, 1):
        print(f"Candidate offset {offset}s, Recall@1 and Recall@3")
        for name in blocks[0][offset, 0][1]:
            hits = sum(b[offset, role][1][name] for b in blocks for role in (0, 1))
            one, three = hits / (SIZE * len(blocks) * 2)
            print(f"  {name:18s} {one:6.1%} {three:6.1%}")


if __name__ == "__main__":
    main()
