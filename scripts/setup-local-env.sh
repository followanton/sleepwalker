#!/usr/bin/env bash
# Create deploy/compose/.env for the Docker Compose quickstart.
#
# Copies deploy/compose/.env.example and fills in:
#   - a new password for the PostgreSQL server of the stack, and DATABASE_URL;
#   - new shared secrets for the services.
# They come from "openssl rand -hex 32". The file gets mode 600. Secret values are
# never printed.
#
# Usage: scripts/setup-local-env.sh [--force]
# Run it from anywhere.

set -euo pipefail
umask 077

repo_root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
example_file="$repo_root/deploy/compose/.env.example"
env_file="$repo_root/deploy/compose/.env"
force=false

usage() {
  cat <<'TEXT'
Usage: scripts/setup-local-env.sh [--force]

Creates deploy/compose/.env from deploy/compose/.env.example, with a new
database password and new shared secrets.

Options:
  --force   replace an existing deploy/compose/.env. The database password is
            kept, so the database still opens. All other values are lost.
  --help    show this help
TEXT
}

die() {
  echo "Error: $*" >&2
  exit 1
}

for arg in "$@"; do
  case "$arg" in
    --force) force=true ;;
    -h | --help)
      usage
      exit 0
      ;;
    *)
      usage >&2
      exit 2
      ;;
  esac
done

[ -f "$example_file" ] || die "deploy/compose/.env.example is missing."
if [ -e "$env_file" ] && [ "$force" != true ]; then
  die "deploy/compose/.env already exists. --force replaces it and keeps only the database password." \
    "Note your provider keys and the address of your own database first."
fi
command -v openssl >/dev/null 2>&1 || die "openssl is not installed."

hex_secret_pattern='^[0-9a-f]{64}$'
new_secret() {
  local secret
  secret=$(openssl rand -hex 32) || die "openssl could not generate a secret."
  [[ "$secret" =~ $hex_secret_pattern ]] || die "openssl returned an unexpected secret format."
  printf '%s' "$secret"
}

# PostgreSQL takes its password from .env only once, when the database is
# created. A new one in .env would lock Sleepwalker out of an existing database.
postgres_password=""
kept_password=false
if [ -e "$env_file" ]; then
  while IFS= read -r line || [ -n "$line" ]; do
    [[ "$line" == POSTGRES_PASSWORD=* ]] && postgres_password=${line#*=}
  done <"$env_file"
  if [ -n "$postgres_password" ]; then
    [[ "$postgres_password" =~ $hex_secret_pattern ]] ||
      die "POSTGRES_PASSWORD in deploy/compose/.env was not made by this script. Edit the file by hand instead."
    kept_password=true
  fi
fi
[ "$kept_password" = true ] || postgres_password=$(new_secret)
engine_internal_mcp_secret=$(new_secret)
visibility_worker_secret=$(new_secret)
scheduler_secret=$(new_secret)

# Print the value for a variable this script fills in. Fails for other names.
value_for() {
  case "$1" in
    DATABASE_URL) printf 'postgresql://sleepwalker:%s@db:5432/sleepwalker' "$postgres_password" ;;
    POSTGRES_PASSWORD) printf '%s' "$postgres_password" ;;
    ENGINE_INTERNAL_MCP_SECRET) printf '%s' "$engine_internal_mcp_secret" ;;
    VISIBILITY_WORKER_SECRET) printf '%s' "$visibility_worker_secret" ;;
    SCHEDULER_SECRET) printf '%s' "$scheduler_secret" ;;
    *) return 1 ;;
  esac
}
expected_names=(
  DATABASE_URL POSTGRES_PASSWORD
  ENGINE_INTERNAL_MCP_SECRET VISIBILITY_WORKER_SECRET SCHEDULER_SECRET
)

tmp_file=$(mktemp "$repo_root/deploy/compose/.env.XXXXXX")
trap 'rm -f "$tmp_file"' EXIT

name_pattern='^[A-Z][A-Z0-9_]*$'
filled=" "
while IFS= read -r line || [ -n "$line" ]; do
  name=${line%%=*}
  if [[ "$line" == *=* && "$name" =~ $name_pattern ]] && value=$(value_for "$name"); then
    printf '%s=%s\n' "$name" "$value"
    filled="$filled$name "
  else
    printf '%s\n' "$line"
  fi
done <"$example_file" >"$tmp_file"

for name in "${expected_names[@]}"; do
  if [[ "$filled" != *" $name "* ]]; then
    die "deploy/compose/.env.example has no active $name= line, so .env would be incomplete."
  fi
done

chmod 600 "$tmp_file"
mv -f "$tmp_file" "$env_file"
trap - EXIT

echo "Wrote deploy/compose/.env (mode 600). No secret values were printed."
[ "$kept_password" = false ] || echo "The database password is the same as before. All other values are new or empty."
for name in COMPOSE_PROFILES "${expected_names[@]}"; do
  if [ -n "${!name+set}" ]; then
    echo "Warning: your shell also has a variable $name, and Docker Compose prefers it to deploy/compose/.env. Remove it with: unset $name" >&2
  fi
done
cat <<'TEXT'

Next steps:
  1. Add at least one provider key to deploy/compose/.env: OPENAI_API_KEY,
     PERPLEXITY_API_KEY, XAI_API_KEY (Grok) or GEMINI_API_KEY.
  2. docker compose -f deploy/compose/docker-compose.yml up -d --build --wait
  3. docker compose -f deploy/compose/docker-compose.yml exec engine python manage.py setup
     This creates your account and prints your API key and MCP token.

To use your own PostgreSQL server (Supabase, Neon or any other), put its
address in DATABASE_URL and leave COMPOSE_PROFILES empty before step 2.
TEXT
