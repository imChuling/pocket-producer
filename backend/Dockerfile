FROM python:3.11-slim

RUN apt-get update && apt-get install -y \
    libsndfile1 ffmpeg curl \
    && curl -fsSL https://deb.nodesource.com/setup_20.x | bash - \
    && apt-get install -y nodejs \
    && rm -rf /var/lib/apt/lists/*

# Pinned to match the standalone mongodb-mcp service. @latest would let the
# protocol and endpoints drift between builds.
RUN npm install -g mongodb-mcp-server@1.10.0

WORKDIR /app

RUN pip install uv

COPY requirements.txt ./
RUN uv pip install --system -r requirements.txt

# CLAP stack, gated at runtime by POCKET_ENABLE_CLAP.
# - CPU-only torch keeps the image lean; msclap resolves its remaining deps
#   against it.
# - Weights are baked in at build time, so a fresh instance never downloads
#   them mid-request.
# - torch, torchaudio and torchcodec are pinned together. torchaudio >= 2.9
#   decodes through torchcodec, and an unpinned install can pull a torchaudio
#   that needs torchcodec without installing it, which breaks every CLAP
#   encode at ingest.
RUN uv pip install --system --index-url https://download.pytorch.org/whl/cpu \
    --extra-index-url https://pypi.org/simple --index-strategy unsafe-best-match \
    "torch==2.13.0" "torchaudio==2.11.0" "torchcodec==0.15.0" \
    && uv pip install --system "msclap>=1.3,<2" "soundfile>=0.12,<1"
ENV HF_HOME=/opt/hf-cache
RUN python -c "from huggingface_hub import hf_hub_download; hf_hub_download('microsoft/msclap', 'CLAP_weights_2023.pth')" \
    && python -c "from transformers import GPT2Tokenizer, GPT2Model; GPT2Tokenizer.from_pretrained('gpt2'); GPT2Model.from_pretrained('gpt2')"
ENV HF_HUB_OFFLINE=1

COPY agents/ ./agents/
COPY tools/ ./tools/
COPY api/ ./api/
COPY jobs/ ./jobs/
COPY skills/ ./skills/
COPY ranking/ ./ranking/
COPY artifacts/ ./artifacts/
COPY start.sh ./

# Run the actual offline CPU path once during the build. This stores bytecode
# and Numba caches in the image and catches missing codecs before deployment.
RUN chmod +x start.sh && POCKET_ENABLE_CLAP=1 python -c "\
import numpy as np; from ranking.adapters import shared; \
from ranking.harmonic_probe import chroma_from_audio; \
x = np.sin(220 * 2 * np.pi * np.arange(44100) / 22050).astype(np.float32); \
v = shared.encode_audio(x, 22050); assert v.shape == (1024,) and np.isfinite(v).all(); \
assert len(chroma_from_audio(x, 22050)) == 12; shared.encode_text(['warmup'])"

# Export on the target image. The build fails on any difference beyond the
# float32 tolerance across the synthetic audio fixtures.
ENV POCKET_CLAP_GRAPH=/opt/msclap-audio.pt
RUN python -m ranking.adapters.audio_graph "$POCKET_CLAP_GRAPH"
ENV POCKET_CLAP_TEXT_GRAPH=/opt/msclap-text.pt
RUN python -m ranking.adapters.text_graph "$POCKET_CLAP_TEXT_GRAPH"

# Compile the feature path in the image for a portable Numba CPU target.
# Leave the second vCPU available for requests during analysis.
ENV NUMBA_CPU_NAME=generic OPENBLAS_NUM_THREADS=1
RUN python -c "from tools.audio_features import warm_features; warm_features()"

ENV PORT=8000
ENV ENABLE_MCP_MEMORY_TOOLS=1
ENV MCP_SERVER_URL=http://127.0.0.1:8081/mcp
EXPOSE 8000
CMD ["./start.sh"]
