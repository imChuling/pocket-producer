"""Cross-recording audition gate on stored audio. No online learning."""

import json
import logging
import re
from functools import lru_cache
from pathlib import Path

import numpy as np

from ranking import beat_sync

VERSION = "sketch-v1"
PULSE = 12
TONAL = 10
_FPS = beat_sync.SAMPLE_RATE / beat_sync.HOP_LENGTH
_GRID = np.arange(96) / 96
_SCALES = np.stack([np.roll([1, 0, 1, 0, 1, 1, 0, 1, 0, 1, 0, 1], i) for i in range(12)])
_FIFTHS = np.arange(12) * 7 % 12


def _unit(x):
    return x / max(1e-8, np.linalg.norm(x))


def _periodicity(values):
    # Fold octaves of pulse rate. No dependence on a common start or clip length.
    x = np.sqrt(values.astype(float))
    x -= x.mean()
    ac = np.correlate(x, x, "full")[len(x) - 1 :]
    ac = np.maximum(ac / max(ac[0], 1e-9), 0)
    lags = (_FPS * 60 / 120) * 2 ** (_GRID[None, :] + np.arange(-1, 2)[:, None])
    peaks = sum(np.interp(lags * i, np.arange(len(ac)), ac, right=0) / i for i in (1, 2, 3))
    profile = peaks.max(axis=0)
    profile = np.maximum(profile - np.median(profile), 0)
    return _unit(profile), _unit(sum(np.roll(profile, i) for i in range(-4, 5))), profile.max()


def extract(clip):
    if clip is None or clip.duration < 6:
        return None
    active = clip.rms > beat_sync.SILENT_RMS
    if active.sum() < 40 or np.count_nonzero(clip.onset > clip.onset.max() * 0.1) < 3:
        return None
    pitch = clip.chroma[:, active].astype(float)
    pitch = np.maximum(pitch - np.median(pitch, axis=0), 0).mean(axis=1)
    pitch = _unit(pitch - pitch.mean())
    scale = _unit(_SCALES @ pitch)[_FIFTHS]
    return (_periodicity(clip.onset), _periodicity(clip.rms), pitch, scale)


def compare(a, b):
    values = []
    for i in (0, 1):
        x, u, s = a[i]
        y, v, t = b[i]
        values.extend([x @ y, u @ v, min(s, t), max(s, t), s * t * (x @ y), np.sqrt(x * y).sum()])
    for i in (2, 3):
        x, y = a[i], b[i]
        values.extend([x @ y, *(x @ (np.roll(y, k) + np.roll(y, -k)) * 0.5 for k in (1, 2, 5, 6))])
    return np.array(values)


class Model:
    def __init__(self, data):
        if data.get("version") != VERSION:
            raise ValueError("Unknown audition model")
        self.threshold = float(data["threshold"])
        self.pitched_threshold = float(data["pitched_threshold"])
        if not (0 < self.threshold < 1 and 0 < self.pitched_threshold < 1):
            raise ValueError("Invalid audition threshold")
        for key, n in (("pulse", PULSE), ("tonal", TONAL)):
            w = np.asarray(data[key], dtype=float)
            if w.shape != (n + 1,) or not np.isfinite(w).all() or np.max(abs(w)) > 1e6:
                raise ValueError("Invalid audition coefficients")
            setattr(self, key, w)

        from ranking.pulse_match import Clock, Pulse

        self.net = Pulse(data["pulse_net"]) if "pulse_net" in data else None
        self.clock = Clock(data["clock_net"]) if "clock_net" in data else None
        self.mix = float(data.get("clock_mix", 0))
        if not 0 <= self.mix <= 1 or self.mix and (self.clock is None or self.net is None):
            raise ValueError("Invalid tempo blend")
        self.penalties = None
        if "penalties" in data:
            p = np.asarray(data["penalties"], dtype=float)
            if p.shape != (5,) or not np.isfinite(p).all() or p[0] != 1 or np.any(np.diff(p) < 0):
                raise ValueError("Invalid size penalty")
            self.penalties = p
        self.axis = None
        if "drum_axis" in data or "drum_cutoff" in data:
            self.axis = np.asarray(data["drum_axis"], dtype=float)
            self.cutoff = float(data["drum_cutoff"])
            if (
                self.axis.shape != (1024,)
                or not np.isclose(np.linalg.norm(self.axis), 1.0)
                or not -1 < self.cutoff < 1
            ):
                raise ValueError("Invalid percussion classifier")

        self.library = None
        self.prior = None
        if "prior" in data:
            prior = data["prior"]
            if not isinstance(prior, dict) or "prior" in prior:
                raise ValueError("Invalid prior")
            self.prior = Model(prior)
        if "library" in data:
            from ranking.library_match import Library

            if self.clock is None or self.prior is None:
                raise ValueError("Missing library evidence")
            self.library = Library(data["library"])

    def for_pool(self, size):
        # The clock gate is calibrated on small multi-candidate searches only.
        return self.prior if self.prior is not None and not 2 <= size <= 8 else self

    def route(self, doc):
        """A transient hint for this comparison only. Never retag an existing take."""
        if (
            self.axis is None
            or doc.get("role_hint") == "vocal"
            or "tags" in (doc.get("user_edited_fields") or [])
        ):
            return doc
        rep = (doc.get("representations") or {}).get("audio_semantic") or {}
        try:
            v = np.asarray(rep.get("vector"), dtype=float)
        except (ValueError, TypeError, OverflowError):
            return doc
        if v.shape != self.axis.shape or not np.isfinite(v).all() or np.linalg.norm(v) < 1e-8:
            return doc
        if self.axis @ _unit(v) >= self.cutoff:
            return dict(doc, role_hint="percussion", tags=["percussion"])
        if doc.get("role_hint") == "percussion":
            return dict(doc, role_hint=None, tags=[])
        return doc

    def strength(self, raw, drum, size):
        cutoff = np.where(drum, self.threshold, self.pitched_threshold)
        odds = raw / np.maximum(1 - raw, 1e-10)
        penalty = (
            np.interp(size, [8, 16, 32, 64, 100], self.penalties)
            if self.penalties is not None
            else max(1, size / 8)
        )
        return odds / (cutoff / (1 - cutoff)) / penalty

    def score(self, values, drum, pulse_features=None, shared=None):
        def head(x, w):
            return 1 / (1 + np.exp(-np.clip(x @ w[:-1] + w[-1], -30, 30)))

        p = head(values[..., :PULSE], self.pulse)
        if self.net is not None and self.mix < 1:
            if pulse_features is None:
                raise ValueError("Pulse evidence required")
            p = self.net.predict(pulse_features)
        if self.mix:
            if shared is None:
                raise ValueError("Missing clock agreement")
            p = (1 - self.mix) * p + self.mix * shared
        h = head(values[..., PULSE:], self.tonal)
        return p * np.where(drum, 1.0, h)


@lru_cache(maxsize=2)
def load_model(path):
    try:
        return Model(json.loads(Path(path).read_text()))
    except (AttributeError, ValueError, TypeError, KeyError, OSError, OverflowError):
        logging.getLogger(__name__).warning("Invalid cross-recording weights")
        return None


def instrument(doc):
    tags = " ".join(x for x in doc.get("tags", []) or [] if isinstance(x, str)).lower()
    for name, pattern in (
        ("piano", r"\b(?:piano|keys|keyboard)\b|钢琴|键盘"),
        ("guitar", r"\bguitars?\b|吉他"),
        ("bass", r"\bbass\b|贝斯"),
    ):
        if re.search(pattern, tags):
            return name
    if re.search(
        r"\b(?:vocals?|singing|chords?|melody|no|without|non)\b|人声|主唱|和弦|无|没有", tags
    ):
        return None
    if re.search(r"\b(?:drums?|drumkit|percussion)\b|鼓组|架子鼓|打击乐", tags):
        return "drums"
    if "tags" not in (doc.get("user_edited_fields") or []) and doc.get("role_hint") == "percussion":
        return "drums"
