"""One native mono decode per upload, shared by tagging, CLAP and librosa."""

import math
import tempfile
import threading
from pathlib import Path


def _decode(path):
    import numpy as np
    import soundfile

    try:
        audio, sr = soundfile.read(path, dtype="float32")
    except soundfile.LibsndfileError:
        # Match librosa's PCM16 fallback without importing its analysis stack.
        from audioread.ffdec import FFmpegAudioFile

        with FFmpegAudioFile(path) as reader:
            pcm = np.frombuffer(b"".join(reader), dtype="<i2")
            audio = pcm.astype(np.float32).reshape(-1, reader.channels) / 32768.0
            sr = reader.samplerate
    return (audio.mean(axis=1) if audio.ndim > 1 else audio), sr


class Recording:
    def __init__(self, uri: str):
        if not uri.startswith("gs://"):
            raise ValueError("Expected an uploaded recording")
        self.bucket, self.name = uri[5:].split("/", 1)
        self._lock = threading.Lock()
        self._decoded = None

    def native(self):
        with self._lock:
            if self._decoded is None:
                from api._clients import get_gcs_client

                suffix = Path(self.name).suffix or ".webm"
                with tempfile.NamedTemporaryFile(suffix=suffix) as tmp:
                    blob = get_gcs_client().bucket(self.bucket).blob(self.name)
                    blob.download_to_filename(tmp.name)
                    self._decoded = _decode(tmp.name)
            return self._decoded

    def evidence(self):
        from tools.music_evidence import listen

        return listen(*self.native())

    def samples(self, rate: int):
        """Match librosa.load(..., sr=rate, mono=True), including end padding."""
        audio, native_rate = self.native()
        if native_rate == rate:
            return audio
        import numpy as np
        import soxr

        samples = soxr.resample(audio, native_rate, rate, quality="HQ")
        length = math.ceil(len(audio) * (rate / native_rate))
        if len(samples) < length:
            return np.pad(samples, (0, length - len(samples)))
        return samples[:length]
