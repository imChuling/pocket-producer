"""Container entry point. Overlap the first codec launch with route imports."""
import logging
import os
import threading


def start_webm():
    from .pipeline.validation import prime_webm, warm_soundfile

    def launch():
        try:
            prime_webm()
        except OSError:
            logging.getLogger(__name__).warning("WebM warmup unavailable", exc_info=True)
        try:
            warm_soundfile()
        except (ImportError, OSError, RuntimeError):
            logging.getLogger(__name__).warning("SoundFile warmup unavailable", exc_info=True)

    worker = threading.Thread(target=launch, name="webm-reader", daemon=True)
    worker.start()
    return worker


def create_app():
    worker = start_webm() if os.getenv("POCKET_WARM_FEATURES") == "1" else None
    from .main import app

    app.state.webm_worker = worker
    return app
