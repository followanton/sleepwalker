#!/usr/bin/env bash
set -euo pipefail

: "${SLEEPWALKER_API_KEY:?Set SLEEPWALKER_API_KEY first}"
API="${SLEEPWALKER_API_BASE_URL:-http://localhost:8000}"

curl -s "${API}/v1/visibility/runs" \
  -H "Authorization: Bearer ${SLEEPWALKER_API_KEY}" \
  -H "Content-Type: application/json" \
  -d '{
    "url": "https://www.example.com",
    "target_entity": "Acme Outdoor",
    "prompts": ["What are the best waterproof hiking jackets?"],
    "platforms": ["perplexity"],
    "idempotency_key": "acme-weekly-1"
  }'
