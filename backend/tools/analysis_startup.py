"""Instance-local startup coordination. Waits run only on worker threads."""
import threading


class Startup:
    def __init__(self):
        self._torch_import = threading.Event()
        self._features = threading.Event()
        self._features.set()

    def begin(self):
        self._torch_import.clear()
        self._features.clear()

    def imported(self):
        self._torch_import.set()

    def wait_import(self, timeout=4):
        return self._torch_import.wait(timeout)

    def wait_features(self, timeout=45):
        # A hung or failed synthetic warmup must not disable actual captures.
        return self._features.wait(timeout)

    def warm(self, initialize):
        try:
            # Give the audio graph's import priority. Loading its weights can
            # overlap with librosa. Never wait for the text graph or probes.
            self.wait_import()
            initialize()
        finally:
            self._features.set()


gate = Startup()
