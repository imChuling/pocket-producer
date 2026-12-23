"""Image-local export of the frozen GPT-2 text tower and its tokenizer."""

from pathlib import Path

import numpy as np

from .graph_io import load_graph
from .msclap import MsClapAdapter


def _masked(tokens):
    """Pass the causal padding mask explicitly to avoid tracing vmap operations."""
    import torch

    ids = tokens["input_ids"]
    length = ids.shape[1]
    causal = torch.ones(length, length, dtype=torch.bool).tril()
    visible = causal & tokens["attention_mask"][:, None, None, :].bool()
    return {"input_ids": ids, "attention_mask": (~visible).float() * torch.finfo(torch.float32).min}


def load_text_graph(path: Path, revision: str):
    import torch
    from tokenizers import Tokenizer

    files = {"revision": b"", "tokenizer": b""}
    graph = load_graph(torch.jit.load, path, files).eval()
    if files["revision"].decode("ascii") != revision:
        raise ValueError("MS-CLAP text and audio revision mismatch")
    tokenizer = Tokenizer.from_str(files["tokenizer"].decode("utf-8"))

    def encode(texts: list[str]) -> np.ndarray:
        vectors = []
        with torch.no_grad():
            for text in texts:
                # Preserve the MS-CLAP 2023 EOS suffix, padding and token IDs.
                token = tokenizer.encode(text + " <|endoftext|>")
                if len(token.ids) > 1024:
                    raise ValueError("Text exceeds the GPT-2 context window")
                inputs = {"input_ids": torch.tensor([token.ids]),
                          "attention_mask": torch.tensor([token.attention_mask])}
                vectors.append(graph(_masked(inputs))[0].numpy())
        batch = np.stack(vectors)
        return batch / np.linalg.norm(batch, axis=1, keepdims=True)

    return encode


def export_text_graph(original: MsClapAdapter, path: Path):
    import torch

    model = original._load()
    sample = model.preprocess_text(["warmup"])
    # preprocess_text sets the backend tokenizer's fixed-length padding.
    tokenizer = model.tokenizer.backend_tokenizer.to_str()
    tower = model.clap.caption_encoder.eval()
    with torch.no_grad():
        graph = torch.jit.trace(tower, (_masked(sample),), check_trace=False)
        graph.save(str(path), _extra_files={
            "revision": original.model_card.revision, "tokenizer": tokenizer,
        })
    baked = load_text_graph(path, original.model_card.revision)
    for prompts in (["a bass loop", "a melody loop", "明亮的钢琴!", ""], ["echo " * 90]):
        actual = baked(prompts)
        if actual.shape != (len(prompts), 1024) or not np.isfinite(actual).all():
            raise ValueError("Invalid baked text embeddings")
        np.testing.assert_allclose(actual, original.encode_text(prompts), atol=1e-6, rtol=1e-5)


if __name__ == "__main__":
    import sys

    import torch

    torch.set_num_threads(2)
    export_text_graph(MsClapAdapter(), Path(sys.argv[1]))
