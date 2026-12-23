"""Soft functional harmony for the optional local vocal model."""

import numpy as np
from scipy.ndimage import gaussian_filter1d
from scipy.special import logsumexp, softmax

from ranking import melody_fit as mf
from ranking.harmonic_search import LAGS, ROTATE, STEP, unit

# Scale degree, triad quality, seventh quality. Include harmonic minor V.
QUALITY = (
    (0, 4, 7),
    (0, 3, 7),
    (0, 3, 6),
    (0, 4, 7, 11),
    (0, 3, 7, 10),
    (0, 4, 7, 10),
    (0, 3, 6, 10),
)
MAJOR = [(0, 0, 3), (2, 1, 4), (4, 1, 4), (5, 0, 3), (7, 0, 5), (9, 1, 4), (11, 2, 6)]
MINOR = [(0, 1, 4), (2, 2, 6), (3, 0, 3), (5, 1, 4), (7, 0, 5), (8, 0, 3), (10, 0, 5)]
NAMES = (("I", "ii", "iii", "IV", "V", "vi", "vii°"), ("i", "ii°", "III", "iv", "V", "VI", "VII"))
TABLE = np.array(
    [
        [(root + k) % 12 + q * 12 for root, *qs in mode for q in qs]
        for mode in (MAJOR, MINOR)
        for k in range(12)
    ]
)
TEMPLATES = unit(
    np.stack([np.roll(np.isin(np.arange(12), q), r) for q in QUALITY for r in range(12)]).astype(
        float
    )
)


def low_register(y):
    """Lowest prominent spectral peak, weak/unvoiced frames left unknown."""
    from scipy.fft import rfft

    from ranking.beat_sync import HOP_LENGTH, SAMPLE_RATE

    window = 8192
    frames = np.lib.stride_tricks.sliding_window_view(np.pad(y, window // 2), window)[
        :: HOP_LENGTH * 4
    ]
    mag = abs(rfft(frames * np.hanning(window).astype(np.float32), n=16384))[:, :200]
    freq = np.arange(200) * SAMPLE_RATE / 16384
    peaks = (
        (mag > np.roll(mag, 1, axis=1))
        & (mag > np.roll(mag, -1, axis=1))
        & (freq > 39)
        & (freq < 196)
        & (mag > np.maximum(1.0, mag.max(1, keepdims=True) * 0.32))
    )
    notes = np.rint(69 + 12 * np.log2(np.maximum(1, freq[peaks.argmax(1)]) / 440)).astype(int)
    return (np.eye(12, dtype=np.float32)[notes % 12] * peaks.any(1)[:, None]).T.repeat(4, axis=1)


def analyze(pitch, bass=None, prior=None):
    # Compare complete keys, including directed dominant-tonic transitions.
    p = unit(gaussian_filter1d(pitch.astype(float), 0.85, axis=0))
    z = 18 * (p @ TEMPLATES.T)
    if bass is not None:
        z += 1.4 * (bass @ (TEMPLATES > 0).T)
    z = z[:, TABLE]
    conditional = softmax(z, axis=2)
    tonic = conditional[:, :, :2].sum(2)
    dominant = conditional[:, :, 8:10].sum(2)
    prep = conditional[:, :, 2:4].sum(2) + conditional[:, :, 6:8].sum(2)
    cadence = dominant[:-1] * tonic[1:] + 0.5 * prep[:-1] * dominant[1:]
    scores = 3 * logsumexp(z, axis=2).mean(0) + 3 * tonic.mean(0) + 3 * cadence.sum(0)
    if prior is not None:
        # A learned tonic resolves some otherwise equivalent chord functions.
        scores = 0.5 * (scores + np.log(np.maximum(prior, 1e-10)))
    key = softmax(scores)
    k = int(key.argmax())
    idx = conditional[:, k].argmax(1)
    post = np.zeros((len(p), 84))
    for j, ix in enumerate(TABLE):
        post[:, ix] += conditional[:, j] * key[j]
    inv = None
    if bass is not None:
        inv = []
        for chord, b in zip(TABLE[k, idx], bass):
            tones = QUALITY[chord // 12]
            note = (int(b.argmax()) - chord % 12) % 12
            valid = pitch[len(inv)].max() > 0 and note in tones and b.max() > 0.55
            inv.append(tones.index(note) if valid else None)
    sounding = np.max(pitch, axis=1) > 0
    labels = []
    for i, valid in zip(idx, sounding):
        label = NAMES[k // 12][i // 2]
        if i % 2:
            label = label.replace("°", "ø") + "7"
        labels.append(label if valid else None)
    return dict(
        tonic=k % 12 if sounding.any() else None,
        mode=("major", "minor")[k // 12] if sounding.any() else None,
        key=key,
        function=labels,
        inversion=inv,
        posterior=post.reshape(len(p), 7, 12),
    )


def observation(clip, profile, prior=None):
    n = len(profile.sound)
    low = getattr(clip, "bass", None)
    if low is not None:
        low = low[:, : n * STEP].reshape(12, n, STEP).mean(2).T
    return analyze(profile.channels[0], low, prior)


def similarity(x, other, observation, weights):
    # Expected pitch classes from the singer's distribution over chord quality and root.
    pred = softmax((mf.design(x) @ weights).transpose(0, 2, 1), axis=(1, 2))

    def project(p):
        return mf.center(p.reshape(len(p), 84) @ TEMPLATES)

    a, b = project(pred), project(observation["posterior"])
    pos = np.arange(len(a)) - LAGS[:, None]
    idx = pos.clip(0, len(b) - 1)
    mask = (idx == pos) & other.sound[idx] & (x[:, :, 0].max(1) > 0)
    joint = a.T @ (b[idx] * mask[..., None])
    return joint[:, np.arange(12), ROTATE].sum(-1) / mask.sum(1).clip(min=8)[:, None]


def relative_mode(key, scale):
    """Diagnostic only. Compare exactly the two modes of a predicted scale."""
    minor = (scale - 3) % 12
    a, b = key[scale], key[12 + minor]
    if max(a, b) <= 2 * min(a, b):
        return None
    return (scale, "major") if a > b else (minor, "minor")
