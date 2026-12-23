"""Local diagnostic with known, inferred or absent roles and missing partners."""

import argparse
import os
from collections import Counter

import numpy as np
from complementary_retrieval import RATE, SIZE, WEIGHTS, extract, load_weights, pairs
from ranking.cross_role import _fit_rows, _order, find_fits
from ranking.role_probe import CONFIDENCE_THRESHOLD, build_probe_from_adapter


def variants(pair, model, probe, index, counts):
    modes = {"given": [], "probe": [], "unknown": []}
    for i, doc in enumerate(extract(pair, model)):
        vector = doc.pop("vector")
        doc["representations"]["audio_semantic"] = {"vector": vector}
        doc["_id"] = str(index * 2 + i)
        label, conf = probe.classify(vector)
        hint = label if conf >= CONFIDENCE_THRESHOLD else None
        counts[i, hint] += 1
        modes["given"].append(dict(doc, user_edited_fields=["tags"]))
        modes["probe"].append(dict(doc, role_hint=hint, tags=[hint] if hint else []))
        modes["unknown"].append(dict(doc, tags=[]))
    return modes


def evaluate(block, weights):
    counts = Counter()
    for mode in block[0][0]:
        library = [doc for takes in block for doc in takes[0][mode]]
        later = [doc for takes in block for doc in takes[1][mode]]
        for source in library:
            target = str(int(source["_id"]) ^ 1)
            for label, pool in (("aligned", library), ("nonoverlap", later)):
                if mode == "probe":
                    baseline = _order(_fit_rows(source, pool, weights))
                    ids = [row["id"] for row in baseline[:3]]
                    counts["two_labels", label, "R1"] += target in ids[:1]
                    counts["two_labels", label, "R3"] += target in ids
                hits = find_fits(source, pool, weights)
                ids = [row["id"] for row in hits]
                counts[mode, label, "R1"] += target in ids[:1]
                counts[mode, label, "R3"] += target in ids
                counts[mode, label, "issued"] += bool(ids)
                if label == "aligned":
                    unmatched = [doc for doc in library if doc["_id"] != target]
                    counts[mode, "absent", "issued"] += bool(
                        find_fits(source, unmatched, weights)
                    )
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive")
    parser.add_argument("--blocks", type=int, choices=range(1, 7), default=6)
    args = parser.parse_args()
    if os.getenv("HF_HUB_OFFLINE") != "1":
        parser.error("Use the cached MS-CLAP model with HF_HUB_OFFLINE=1")
    import torch
    from ranking.adapters.msclap import MsClapAdapter

    torch.set_num_threads(2)
    model = MsClapAdapter()
    probe = build_probe_from_adapter(model)
    weights = np.array(load_weights(WEIGHTS)["weights"])
    counts, totals = Counter(), Counter()
    block = []
    for i, pair in enumerate(pairs(args.archive, SIZE * args.blocks)):
        block.append(
            [
                variants(
                    [y[t * RATE : (t + 10) * RATE] for y in pair],
                    model,
                    probe,
                    i,
                    counts,
                )
                for t in (0, 10)
            ]
        )
        if len(block) == SIZE:
            result = evaluate(block, weights)
            print(i + 1, dict(result), flush=True)
            totals.update(result)
            block.clear()
    print("Probe labels by role across both windows", counts)
    print("Total per condition", args.blocks * SIZE * 2)
    for key in sorted(totals):
        print(*key, totals[key])


if __name__ == "__main__":
    main()
