#!/bin/bash

# Fetch only the baked audio tower while the web app starts. Defer the
# original checkpoint and GPT-2 until background text warmup.
if [[ "$POCKET_ENABLE_CLAP" == 1 && "$HF_HUB_OFFLINE" == 1 ]]; then
  if [[ -s "$POCKET_CLAP_GRAPH" ]]; then
    (
      cat "$POCKET_CLAP_GRAPH" >/dev/null
      if [[ -s "$POCKET_CLAP_TEXT_GRAPH" ]]; then
        cat "$POCKET_CLAP_TEXT_GRAPH" >/dev/null
      fi
    ) &
  elif [[ -n "$HF_HOME" ]]; then
    for weight in "$HF_HOME"/hub/models--microsoft--msclap/snapshots/*/CLAP_weights_2023.pth \
                  "$HF_HOME"/hub/models--gpt2/snapshots/*/{model.safetensors,pytorch_model.bin}; do
      if [[ -f "$weight" ]]; then
        cat "$weight" >/dev/null &
      fi
    done
  fi
fi

# A remote MCP endpoint needs no second Node service on every API instance.
case "$MCP_SERVER_URL" in
  ""|http://127.0.0.1:8081/*|http://localhost:8081/*)
    export MDB_MCP_CONNECTION_STRING="$MONGODB_CONNECTION_STRING"
    mongodb-mcp-server --transport http --httpHost 127.0.0.1 --httpPort 8081 &
    ;;
esac

# The memory client falls back to PyMongo until MCP is available.
exec uvicorn --factory api.bootstrap:create_app --host 0.0.0.0 --port $PORT
