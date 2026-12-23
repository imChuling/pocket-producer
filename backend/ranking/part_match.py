"""CPU-only inference from stored beat frames. No loading of executable checkpoints."""

import json
import logging
from functools import lru_cache
from pathlib import Path

import numpy as np

from ranking import beat_sync

VERSION = "part-match-v1"
HIDDEN = 16
DIM = 3 * 7 + 6
logger = logging.getLogger(__name__)


def unit(x):
    return x / max(1e-7, np.linalg.norm(x))


def describe(clip):
    """Absolute time bins, no wrapping or inferred tempo. Pad short clips with silence."""
    if clip is None or clip.duration < 6:
        return None
    n = min(430, len(clip.onset))
    audible = clip.rms[:n] > beat_sync.SILENT_RMS
    if audible.sum() < 40:
        return None
    c = np.zeros((430, 12))
    pitch = clip.chroma[:, :n].T.astype(float)
    pitch = np.maximum(pitch - np.median(pitch, axis=1, keepdims=True), 0)
    c[:n] = (
        pitch / np.maximum(1e-6, np.linalg.norm(pitch, axis=1, keepdims=True)) * audible[:, None]
    )
    if c.sum() < 1e-6:
        return None
    mean = c.mean(axis=0)
    global_pitch = unit(mean - mean.mean())[None, :]
    change = c - mean
    change[:n] *= audible[:, None]
    change[n:] = 0
    # Context and target pitch maps at whole-clip, second and quarter-second scales.
    maps = (
        global_pitch,
        unit(change.reshape(10, 43, 12).sum(axis=1)),
        unit(change[:420].reshape(42, 10, 12).sum(axis=1)),
    )
    rhythm = []
    for raw in (clip.onset, clip.rms):
        x = np.zeros(430)
        v = np.sqrt(np.maximum(raw[:n].astype(float), 0))
        x[:n] = v - v.mean()
        spectrum = np.abs(np.fft.rfft(x, n=512))[2:144]
        rhythm.extend(
            [unit(x), unit(np.convolve(x, np.ones(5), "same")), unit(spectrum - spectrum.mean())]
        )
    return maps, tuple(rhythm)


def feature_grid(left, right):
    """Sufficient statistics for symmetric circulant pitch predictors.

    Each interval coefficient maps a context pitch to target pitches at +/- k.
    Contracting these maps with the target first saves recomputation per neuron.
    """
    out = []
    for scale in range(3):
        x = np.stack([d[0][scale] for d in left])
        y = np.stack([d[0][scale] for d in right])
        z = np.einsum("ati,btj->abij", x, y, optimize=True)
        idx = np.arange(12)
        for k in range(7):
            out.append(
                (z[:, :, idx, (idx + k) % 12] + z[:, :, idx, (idx - k) % 12]).sum(axis=-1) * 0.5
            )
    for i in range(6):
        out.append(np.stack([d[1][i] for d in left]) @ np.stack([d[1][i] for d in right]).T)
    return np.stack(out, axis=-1).astype(np.float32)


def features(left, right):
    return feature_grid([left], [right])[0, 0]


class Network:
    def __init__(self, artifact):
        if artifact.get("version") != VERSION or artifact.get("blend") not in (0.5, 1.0):
            raise ValueError("Unsupported part model")
        self.blend = artifact["blend"]
        for key, shape in {
            "mean": (DIM,),
            "scale": (DIM,),
            "w": (HIDDEN, DIM),
            "b": (HIDDEN,),
            "head": (HIDDEN,),
        }.items():
            value = np.asarray(artifact["params"][key], dtype=np.float32)
            if value.shape != shape or not np.isfinite(value).all():
                raise ValueError("Invalid checkpoint array")
            setattr(self, key, value)
        if np.any(self.scale <= 0):
            raise ValueError("Invalid feature scale")

    def score(self, x):
        normalized = np.clip((x - self.mean) / self.scale, -5, 5)
        return np.tanh(normalized @ self.w.T + self.b) @ self.head


@lru_cache(maxsize=2)
def load_network(path):
    if not path:
        return None
    try:
        return Network(json.loads(Path(path).read_text()))
    except (AttributeError, ValueError, TypeError, KeyError, OSError, OverflowError):
        logger.warning("Part Match unavailable, retaining the previous ranking")
        return None
