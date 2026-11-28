#!/bin/bash

# MongoDB MCP server, in the background on port 8081.
export MDB_MCP_CONNECTION_STRING="$MONGODB_CONNECTION_STRING"
mongodb-mcp-server --transport http --httpHost 0.0.0.0 --httpPort 8081 &
MCP_PID=$!

# Wait up to 10 s for the MCP server. The API starts either way.
for i in $(seq 1 10); do
  if curl -sf -o /dev/null http://127.0.0.1:8081/mcp 2>/dev/null; then
    echo "MongoDB MCP server ready on port 8081"
    break
  fi
  sleep 1
done

exec uvicorn api.main:app --host 0.0.0.0 --port $PORT
