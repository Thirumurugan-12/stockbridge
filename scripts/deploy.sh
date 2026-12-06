#!/usr/bin/env bash
# Deploy StockBridge to Cloud Run. Usage: PROJECT=my-proj GE_ENGINE_ID=... ./scripts/deploy.sh
set -euo pipefail
PROJECT="${PROJECT:?set PROJECT}"
REGION="${REGION:-asia-south1}"
LIVE_LOCATION="${LIVE_LOCATION:-us-central1}"
SERVICE="${SERVICE:-stockbridge}"
gcloud services enable run.googleapis.com cloudbuild.googleapis.com aiplatform.googleapis.com discoveryengine.googleapis.com --project "$PROJECT"
gcloud run deploy "$SERVICE" \
  --project "$PROJECT" --region "$REGION" --source . \
  --allow-unauthenticated --timeout 3600 --session-affinity --max-instances 1 \
  --set-env-vars "GOOGLE_GENAI_USE_VERTEXAI=true,GOOGLE_CLOUD_PROJECT=$PROJECT,GOOGLE_CLOUD_LOCATION=$LIVE_LOCATION,LIVE_MODEL=${LIVE_MODEL:-gemini-3.8-live},GE_PROJECT=$PROJECT,GE_LOCATION=${GE_LOCATION:-global},GE_ENGINE_ID=${GE_ENGINE_ID:-}"
echo "Grant the Cloud Run service account roles/aiplatform.user and roles/discoveryengine.viewer if calls return 403."
