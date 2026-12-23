"""Independent procedural harmonic controls. No inferred or hand-labeled real inversions."""

import json
import numpy as np
from part_data import SAMPLE_RATE
from ranking.beat_sync import frames, encode_frames, decode_frames
from ranking.harmonic_search import profile
from ranking.functional import observation


def keyboard(pcs, bass, t):
    def note(midi):
        phase = 2 * np.pi * t * 440 * 2 ** ((midi - 69) / 12)
        return np.sin(phase) + 0.28 * np.sin(2 * phase) + 0.12 * np.sin(3 * phase)

    env = np.minimum(1, t * 100) * np.exp(-2 * t)
    return (
        env
        * 0.08
        * (0.92 * note(36 + bass % 12) + sum(note(60 + pc % 12) for pc in pcs))
    )


def run():
    import sys
    from train_context import sm
    from ranking.intent_fit import tonic as estimate

    guard = (
        sm.load_model(sys.argv[1]).library.harmonic.melody.guard
        if len(sys.argv) > 1
        else None
    )
    checks = []
    for minor in (False, True):
        for key in range(12):
            tonic = [0, 3 if minor else 4, 7]
            prep = [5, 8 if minor else 9, 0]
            dom = [7, 11, 2, 5]
            t = np.arange(int(SAMPLE_RATE * 1.18)) / SAMPLE_RATE
            notes = [tonic, prep, dom, dom, dom, dom, tonic, tonic]
            low = [0, 5, *dom, 0, 0]
            y = np.concatenate(
                [
                    keyboard(np.array(chord) + key, b + key, t)
                    for chord, b in zip(notes, low)
                ]
            )
            c = decode_frames(encode_frames(frames(y, SAMPLE_RATE, bass=True)))
            prior = None
            if guard and guard.joint.intent:
                head = guard.joint.intent
                prior = estimate(profile(c), head.key, guard.key, head.scale)
            result = observation(c, profile(c), prior)
            ok = result["tonic"] == key and result["mode"] == (
                "minor" if minor else "major"
            )
            row = [ok]
            for inversion, idx in enumerate([12, 17, 22, 27]):
                match = result["function"][idx] == "V7" and ok
                row.extend([match, match and result["inversion"][idx] == inversion])
            checks.append(row)
    counts = np.array(checks).reshape(2, 12, 9).sum(1)
    print(
        "chords",
        json.dumps(
            dict(
                keys=counts[:, 0].tolist(),
                dominants=counts[:, 1::2].tolist(),
                inversions=counts[:, 2::2].tolist(),
            )
        ),
    )


if __name__ == "__main__":
    run()
