"""MS-CLAP 2023 adapter (frozen).

First deployment candidate from the bake-off shortlist:

- MIT-licensed repository.
- Native audio and text towers.
- Small enough for CPU inference.

Weights download once on first use. Loading is lazy, so importing this module
never triggers a download.
"""

import hashlib
import tempfile
from pathlib import Path

import numpy as np

from ranking.adapters.base import RepresentationModelCard

_MSCLAP_VERSION = "2023"
# msclap's 2023 config embeds a 7 s window and picks it at random from longer
# clips. Cropping to the first 7 s keeps the embedding deterministic.
MAX_SECONDS = 7


def _weights_revision(model) -> str:
    """Checkpoint file sha256 as the revision, or the package version if no file is found."""
    for attribute in ("model_fp", "weights_path", "ckpt_path"):
        path = getattr(model, attribute, None)
        if path and Path(str(path)).exists():
            # Hash in chunks: read_bytes() would hold the whole 658 MB
            # checkpoint in memory next to the loaded model during warmup.
            digest = hashlib.sha256()
            with open(str(path), "rb") as handle:
                for chunk in iter(lambda: handle.read(1 << 20), b""):
                    digest.update(chunk)
            return f"sha256:{digest.hexdigest()}"
    return f"msclap-package-{_MSCLAP_VERSION}"


def to_mono(waveform: np.ndarray) -> np.ndarray:
    """Downmix multichannel audio to mono.

    Accepts (frames, channels), as soundfile returns it, or (channels, frames).
    The shorter axis is taken as the channel axis.
    """
    audio = np.asarray(waveform, dtype=np.float32)
    if audio.ndim == 2:
        return audio.mean(axis=int(np.argmin(audio.shape)))
    return audio.reshape(-1)


def prepare_waveform(waveform: np.ndarray, sample_rate: int) -> np.ndarray:
    """Mono audio cropped to the first MAX_SECONDS."""
    mono = to_mono(waveform)
    return np.ascontiguousarray(mono[: int(MAX_SECONDS * sample_rate)])


class MsClapAdapter:
    def __init__(self):
        self._model = None
        self.model_card = RepresentationModelCard(
            model_id=f"msclap-{_MSCLAP_VERSION}",
            revision="unresolved-until-first-load",
            modality="audio_semantic",
            dims=1024,
            license="MIT repository; weights/training-data audit tracked in DATA_CREDITS.md",
        )

    def _load(self):
        if self._model is None:
            from msclap import CLAP

            self._model = CLAP(version=_MSCLAP_VERSION, use_cuda=False)
            self.model_card = RepresentationModelCard(
                model_id=self.model_card.model_id,
                revision=_weights_revision(self._model),
                modality=self.model_card.modality,
                dims=self.model_card.dims,
                license=self.model_card.license,
            )
        return self._model

    def encode_audio(self, waveform: np.ndarray, sample_rate: int) -> np.ndarray:
        import soundfile

        model = self._load()
        mono = prepare_waveform(waveform, sample_rate)
        with tempfile.NamedTemporaryFile(suffix=".wav") as handle:
            soundfile.write(handle.name, mono, sample_rate)
            embeddings = model.get_audio_embeddings([handle.name])
        vector = np.asarray(embeddings).reshape(-1)
        return vector / np.linalg.norm(vector)

    def encode_text(self, texts: list[str]) -> np.ndarray:
        model = self._load()
        embeddings = np.asarray(model.get_text_embeddings(texts))
        norms = np.linalg.norm(embeddings, axis=1, keepdims=True)
        return embeddings / norms
