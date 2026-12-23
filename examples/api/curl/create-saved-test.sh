#!/usr/bin/env bash
set -euo pipefail

: "${SLEEPWALKER_API_KEY:?Set SLEEPWALKER_API_KEY first}"
API="${SLEEPWALKER_API_BASE_URL:-http://localhost:8000}"

# The schedule starts a run every week, and each run uses 2 credits.
curl -s "${API}/v1/tests" \
  -H "Authorization: Bearer ${SLEEPWALKER_API_KEY}" \
  -H "Content-Type: application/json" \
  -d '{
    "name": "Hiking jackets",
    "url": "https://www.example.com/jackets",
    "test_type": "ai_citations",
    "brand_name": "Acme Outdoor",
    "prompts": ["What are the best waterproof hiking jackets?"],
    "platforms": ["openai", "perplexity"],
    "schedule": "weekly"
  }'
