#!/usr/bin/env bash
set -euo pipefail

: "${SLEEPWALKER_API_KEY:?Set SLEEPWALKER_API_KEY first}"
API="${SLEEPWALKER_API_BASE_URL:-http://localhost:8000}"

curl -s "${API}/v1/content-intelligence/runs" \
  -H "Authorization: Bearer ${SLEEPWALKER_API_KEY}" \
  -H "Content-Type: application/json" \
  -d '{
    "url": "https://www.example.com",
    "analysis_depth": "full",
    "idempotency_key": "acme-content-1"
  }'
