"""Bake the frozen 2023 audio tower into the image, on its target CPU stack.

Only the model forward pass is traced. File decoding, resampling, looping and
normalization stay outside the graph. Load the optional text tower separately.
"""
import io
import logging
import re
from dataclasses import replace
from pathlib import Path

import numpy as np

from .graph_io import load_graph
from .msclap import MAX_SECONDS, MsClapAdapter, prepare_waveform

_RATE = 44100
_SAMPLES = MAX_SECONDS * _RATE


class AudioGraphAdapter(MsClapAdapter):
    def __init__(self, graph, revision: str, text_path: Path | None):
        super().__init__()
        self.graph = graph
        self._text_path = text_path
        self._text_encoder = None
        self.model_card = replace(self.model_card, revision=revision)

    def encode_text(self, texts: list[str]) -> np.ndarray:
        if self._text_path and self._text_encoder is None:
            from .text_graph import load_text_graph

            logger = logging.getLogger(__name__)
            try:
                self._text_encoder = load_text_graph(self._text_path, self.model_card.revision)
                logger.info("Loaded baked MS-CLAP text graph")
            except Exception:
                logger.exception("Invalid text graph, using original MS-CLAP text encoder")
                self._text_path = None
        if self._text_encoder:
            return self._text_encoder(texts)
        return super().encode_text(texts)

    def encode_audio(self, waveform: np.ndarray, sample_rate: int) -> np.ndarray:
        import soundfile
        import torch

        # Match MsClapAdapter's PCM16 WAV round trip, including clipping and
        # rounding. The input is always mono and at most seven seconds.
        stream = io.BytesIO()
        soundfile.write(stream, prepare_waveform(waveform, sample_rate), sample_rate,
                        format="WAV", subtype="PCM_16")
        stream.seek(0)
        samples, _ = soundfile.read(stream, dtype="float32")
        if samples.size == 0:
            raise ValueError("Empty MS-CLAP input")
        with torch.no_grad():
            audio = torch.from_numpy(samples)
            if sample_rate != _RATE:
                from torchaudio.transforms import Resample

                audio = Resample(sample_rate, _RATE)(audio)
            repeats = (_SAMPLES + audio.numel() - 1) // audio.numel()
            fixed = audio.repeat(repeats)[:_SAMPLES].reshape(1, _SAMPLES)
            vector = self.graph(fixed)[0].numpy().reshape(-1)
        return vector / np.linalg.norm(vector)


def load_audio_graph(path: Path, text_path: Path | None = None) -> AudioGraphAdapter:
    import torch

    # Read only the image's own build artifact. Never load uploaded graphs.
    extra = {"revision": b""}
    graph = load_graph(torch.jit.load, path, extra)
    revision = extra["revision"].decode("ascii")
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", revision):
        raise ValueError("Missing MS-CLAP checkpoint revision")
    return AudioGraphAdapter(graph.eval(), revision, text_path)


def export_audio_graph(original: MsClapAdapter, path: Path):
    import torch

    model = original._load()
    if (model.args.sampling_rate, model.args.duration) != (_RATE, MAX_SECONDS):
        raise ValueError("Unexpected MS-CLAP audio configuration")
    with torch.no_grad():
        graph = torch.jit.trace(model.clap.audio_encoder.eval(), torch.zeros(1, _SAMPLES),
                                check_trace=False)
        graph.save(str(path), _extra_files={"revision": original.model_card.revision})
    # Validate the serialized graph with the same codecs used in production.
    baked = load_audio_graph(path)
    for rate in (16000, 44100, 48000):
        t = np.arange(rate * 2) / rate
        tone = (.4 * np.sin(2 * np.pi * 220 * t) * np.exp(-4 * (t % .5))).astype(np.float32)
        expected = original.encode_audio(tone, rate)
        result = baked.encode_audio(tone, rate)
        if result.shape != (1024,) or not np.isfinite(result).all():
            raise ValueError("Invalid baked MS-CLAP output")
        np.testing.assert_allclose(result, expected, atol=1e-6, rtol=1e-5)


if __name__ == "__main__":
    import sys

    import torch

    torch.set_num_threads(2)
    export_audio_graph(MsClapAdapter(), Path(sys.argv[1]))
