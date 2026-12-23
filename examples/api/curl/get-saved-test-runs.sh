#!/usr/bin/env bash
set -euo pipefail

: "${SLEEPWALKER_API_KEY:?Set SLEEPWALKER_API_KEY first}"
: "${SLEEPWALKER_TEST_ID:?Set SLEEPWALKER_TEST_ID first}"
API="${SLEEPWALKER_API_BASE_URL:-http://localhost:8000}"

curl -s "${API}/v1/tests/${SLEEPWALKER_TEST_ID}/runs?limit=5" \
  -H "Authorization: Bearer ${SLEEPWALKER_API_KEY}"
