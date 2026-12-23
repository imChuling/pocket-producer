"""One backend switch. The deployed hybrid configuration remains unchanged."""
import os


def model_first():
    return os.getenv("POCKET_GROUPING_MODE", "").strip().lower() == "model_first"


def library_auditions():
    """Optional retrieval is independent of who groups the library."""
    return model_first() or (
        os.getenv("POCKET_GROUPING_MODE", "").strip().lower() == "hybrid"
        and bool(os.getenv("POCKET_SKETCH_WEIGHTS"))
    )
