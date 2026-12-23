#!/usr/bin/env bash
# Build and deploy the backend to Cloud Run with the full, versioned
# configuration. Run from anywhere:
#
#   backend/deploy/deploy.sh            # build image from source and deploy
#   backend/deploy/deploy.sh --config   # re-apply env/scaling only, no rebuild
#
#   backend/deploy/deploy.sh --candidate   # test tagged revision without switching users
#
# - Env vars come from cloudrun.env.yaml.
# - Secrets come from Secret Manager.
# - Scaling comes from the flags below.
# A previous --no-traffic deployment can pin production to an older revision.
set -euo pipefail

SERVICE=pocket-producer
REGION=us-central1
PROJECT=pocket-producer-ce3e9
HERE="$(cd "$(dirname "$0")" && pwd)"
BACKEND="$(cd "$HERE/.." && pwd)"

# Scale to zero by default. A warm 2-vCPU/4Gi instance costs about USD 4 a
# day, so pay for it only on demo days. The first visitor after an idle
# period may wait a minute or more for CLAP. Before a poster session, either open
# the site yourself a few minutes early, or run
#   MIN_INSTANCES=1 backend/deploy/deploy.sh --config
# in the morning and set it back to 0 in the evening.
MIN_INSTANCES="${MIN_INSTANCES:-0}"
MAX_INSTANCES="${MAX_INSTANCES:-2}"

COMMON=(
  --project "$PROJECT"
  --region "$REGION"
  --memory 4Gi
  --cpu 2
  --no-cpu-throttling
  --cpu-boost
  --concurrency 10
  --timeout 300
  --min-instances "$MIN_INSTANCES"
  --max-instances "$MAX_INSTANCES"
  --env-vars-file "$HERE/cloudrun.env.yaml"
  --update-secrets "MONGODB_CONNECTION_STRING=mongodb-connection-string:latest,VOYAGE_API_KEY=voyage-api-key:latest,GOOGLE_API_KEY=google-api-key:latest,JOB_TRIGGER_SECRET=job-trigger-secret:latest"
)

if [[ "${1:-}" == "--config" ]]; then
  gcloud run services update "$SERVICE" "${COMMON[@]}"
elif [[ "${1:-}" == "--candidate" ]]; then
  gcloud run deploy "$SERVICE" --source "$BACKEND" "${COMMON[@]}" --no-traffic --tag cold-check
elif [[ $# -eq 0 ]]; then
  gcloud run deploy "$SERVICE" --source "$BACKEND" "${COMMON[@]}"
else
  echo "Expected --config, --candidate or no argument" >&2
  exit 2
fi

echo
echo "Waiting for readiness..."
describe=(gcloud run services describe "$SERVICE" --project "$PROJECT" --region "$REGION")
URL="$("${describe[@]}" --format='json(status.traffic,status.latestReadyRevisionName,status.url)' |
  python3 -c '
import json, sys
status = json.load(sys.stdin)["status"]
current = status["latestReadyRevisionName"]
routes = [r for r in status["traffic"] if r.get("revisionName") == current]
if sys.argv[1] == "--candidate":
    tag = next((r for r in routes if r.get("tag") == "cold-check"), None)
    if not tag or tag.get("percent"):
        sys.exit("Expected a zero-traffic cold-check tag on " + current)
    print(tag["url"])
else:
    if sum(r.get("percent", 0) for r in routes) != 100:
        sys.exit("Production traffic is not fully on " + current + ". Check Cloud Run routing.")
    print(status["url"])
' "${1:-}")"
echo "Probing $URL/ready"
for _ in $(seq 1 40); do
  if body="$(curl -sf --max-time 20 "$URL/ready")"; then
    echo "$body"
    if [[ "${1:-}" != "--candidate" ]] || python3 -c '
import json, sys
r = json.load(sys.stdin)
ready = (r.get("mongo") == "ok" and r.get("clap") == "ready"
         and r.get("clap_text") == "ready" and r.get("fusion_registered") is True)
sys.exit(0 if ready else 1)
' <<< "$body"; then
      exit 0
    fi
  fi
  sleep 5
done
echo "Readiness failed after 40 attempts at $URL/ready. Check the Cloud Run logs." >&2
exit 1
