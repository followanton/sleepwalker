#!/usr/bin/env bash
# Create deploy/compose/.env for the Docker Compose quickstart.
#
# Reads the local Supabase stack with "supabase status -o env", copies
# deploy/compose/.env.example and fills in:
#   - the Supabase URL for containers (host.docker.internal) and for the browser;
#   - the anon key, the service role key and the JWT secret of the local stack;
#   - new shared secrets from "openssl rand -hex 32".
# The file gets mode 600. Secret values are never printed.
#
# Usage: scripts/setup-local-env.sh [--force]
# Run it from anywhere after "supabase start".

set -euo pipefail
umask 077

repo_root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
example_file="$repo_root/deploy/compose/.env.example"
env_file="$repo_root/deploy/compose/.env"
force=false

usage() {
  cat <<'EOF'
Usage: scripts/setup-local-env.sh [--force]

Creates deploy/compose/.env from deploy/compose/.env.example and the local
Supabase stack. Start the stack first with "supabase start" in the
repository root.

Options:
  --force   replace an existing deploy/compose/.env (its values are lost)
  --help    show this help
EOF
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
  die "deploy/compose/.env already exists. Run again with --force to replace it."
fi
command -v supabase >/dev/null 2>&1 || die "the Supabase CLI is not installed: https://supabase.com/docs/guides/local-development"
command -v openssl >/dev/null 2>&1 || die "openssl is not installed."

# Only stdout is captured, and it stays in this variable. Errors from the
# Supabase CLI go to the terminal as usual.
if ! status_env=$(cd "$repo_root" && supabase status -o env); then
  die "could not read the local Supabase stack. Run \"supabase start\" in the repository root first."
fi

# Print the value of one variable from the status output, without quotes.
status_value() {
  local wanted=$1 line value=""
  while IFS= read -r line; do
    if [[ "$line" == "$wanted="* ]]; then
      value=${line#*=}
      break
    fi
  done <<<"$status_env"
  value=${value#\"}
  value=${value%\"}
  printf '%s' "$value"
}

api_url=$(status_value API_URL)
anon_key=$(status_value ANON_KEY)
service_role_key=$(status_value SERVICE_ROLE_KEY)
jwt_secret=$(status_value JWT_SECRET)

[ -n "$api_url" ] || die "\"supabase status\" did not report API_URL. Is the local stack running?"
if [ -z "$anon_key" ] || [ -z "$service_role_key" ] || [ -z "$jwt_secret" ]; then
  die "\"supabase status\" did not report ANON_KEY, SERVICE_ROLE_KEY and JWT_SECRET. Fill in deploy/compose/.env by hand instead (see .env.example)."
fi

# Values go into .env unquoted, so only allow characters that need no quoting.
safe_value_pattern='^[A-Za-z0-9._~:/+=-]+$'
url_pattern='^https?://'
for name in api_url anon_key service_role_key jwt_secret; do
  if ! [[ "${!name}" =~ $safe_value_pattern ]]; then
    die "the local stack reported a value for $name with characters this script does not handle. Fill in deploy/compose/.env by hand."
  fi
done
[[ "$api_url" =~ $url_pattern ]] || die "API_URL from \"supabase status\" is not an http(s) URL."

# The browser uses the URL as reported. Containers cannot reach the host's
# loopback address, so they go through host.docker.internal instead.
browser_supabase_url=${api_url%/}
scheme=${browser_supabase_url%%://*}
rest=${browser_supabase_url#*://}
host_port=${rest%%/*}
path=${rest#"$host_port"}
host=${host_port%%:*}
port=""
if [[ "$host_port" == *:* ]]; then
  port=":${host_port##*:}"
fi
case "$host" in
  127.0.0.1 | localhost | 0.0.0.0)
    container_supabase_url="$scheme://host.docker.internal$port$path"
    ;;
  *)
    container_supabase_url=$browser_supabase_url
    ;;
esac

hex_secret_pattern='^[0-9a-f]{64}$'
new_secret() {
  local secret
  secret=$(openssl rand -hex 32) || die "openssl could not generate a secret."
  [[ "$secret" =~ $hex_secret_pattern ]] || die "openssl returned an unexpected secret format."
  printf '%s' "$secret"
}
engine_internal_mcp_secret=$(new_secret)
visibility_worker_secret=$(new_secret)
scheduler_secret=$(new_secret)

# Print the value for a variable this script fills in. Fails for other names.
value_for() {
  case "$1" in
    SUPABASE_URL) printf '%s' "$container_supabase_url" ;;
    SUPABASE_ANON_KEY | VITE_SUPABASE_ANON_KEY) printf '%s' "$anon_key" ;;
    SUPABASE_SERVICE_ROLE_KEY) printf '%s' "$service_role_key" ;;
    SUPABASE_JWT_SECRET) printf '%s' "$jwt_secret" ;;
    VITE_SUPABASE_URL) printf '%s' "$browser_supabase_url" ;;
    ENGINE_INTERNAL_MCP_SECRET) printf '%s' "$engine_internal_mcp_secret" ;;
    VISIBILITY_WORKER_SECRET) printf '%s' "$visibility_worker_secret" ;;
    SCHEDULER_SECRET) printf '%s' "$scheduler_secret" ;;
    *) return 1 ;;
  esac
}
expected_names=(
  SUPABASE_URL SUPABASE_ANON_KEY SUPABASE_SERVICE_ROLE_KEY SUPABASE_JWT_SECRET
  VITE_SUPABASE_URL VITE_SUPABASE_ANON_KEY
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

cat <<EOF
Wrote deploy/compose/.env (mode 600). No secret values were printed.
  Supabase URL for containers: $container_supabase_url
  Supabase URL for the browser: $browser_supabase_url
  New shared secrets: ENGINE_INTERNAL_MCP_SECRET, VISIBILITY_WORKER_SECRET, SCHEDULER_SECRET

Next steps:
  1. Add OPENAI_API_KEY and PERPLEXITY_API_KEY to deploy/compose/.env.
     XAI_API_KEY (Grok) and GEMINI_API_KEY (Gemini) are optional.
  2. docker compose -f deploy/compose/docker-compose.yml up --build
  3. Open http://localhost:3000 and create an account.

This setup is for your own computer. The local Supabase stack uses published
keys and passwords and may be reachable from your network. Read "The local
Supabase stack" in apps/docs/src/content/docs/self-hosting/security.md, and
use your own Supabase project for anything other machines reach.
EOF
