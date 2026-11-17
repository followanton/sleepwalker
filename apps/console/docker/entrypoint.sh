#!/bin/sh
# Console container entrypoint. On every start it writes /config.js from the
# VITE_* environment variables and puts the origins of the configured URLs into
# the Content-Security-Policy connect-src directive of index.html. Then it runs
# the container command (nginx by default).
set -eu

LC_ALL=C
export LC_ALL

WEB_ROOT=${SLEEPWALKER_WEB_ROOT:-/usr/share/nginx/html}
INDEX_TEMPLATE=${SLEEPWALKER_INDEX_TEMPLATE:-/usr/share/nginx/index.html.template}
CONNECT_SRC_TOKEN=__SLEEPWALKER_CONNECT_SRC__

fail() {
  echo "sleepwalker-console: $*" >&2
  exit 1
}

# Prints a value as a JSON string literal. Only printable ASCII is accepted,
# so a value can never end the string early or add control characters.
json_string() {
  case $2 in
    *[!\ -~]*) fail "$1 contains characters other than printable ASCII" ;;
  esac
  printf '"%s"' "$(printf '%s' "$2" | sed -e 's/\\/\\\\/g' -e 's/"/\\"/g')"
}

# Prints scheme://host[:port] of an http(s) URL and rejects anything else.
url_origin() {
  case $2 in
    http://*|https://*) ;;
    *) fail "$1 must be an http:// or https:// URL" ;;
  esac
  scheme=${2%%://*}
  rest=${2#*://}
  host_port=${rest%%[/?#]*}
  case $host_port in
    '') fail "$1 has no host" ;;
    *@*) fail "$1 must not contain credentials" ;;
    *[!]A-Za-z0-9.:[-]*) fail "$1 has characters that are not allowed in a host name" ;;
  esac
  printf '%s://%s' "$scheme" "$host_port"
}

json_boolean() {
  case $(printf '%s' "$2" | tr '[:upper:]' '[:lower:]') in
    true|1|yes|on) printf 'true' ;;
    false|0|no|off) printf 'false' ;;
    *) fail "$1 must be true or false" ;;
  esac
}

missing=''
for name in VITE_SUPABASE_URL VITE_SUPABASE_ANON_KEY VITE_ENGINE_API_URL; do
  eval "value=\${$name:-}"
  [ -n "$value" ] || missing="$missing $name"
done
if [ -n "$missing" ]; then
  fail "missing required environment variables:$missing. Set them and start the container again."
fi

supabase_origin=$(url_origin VITE_SUPABASE_URL "$VITE_SUPABASE_URL")
engine_origin=$(url_origin VITE_ENGINE_API_URL "$VITE_ENGINE_API_URL")

config="\"supabaseUrl\":$(json_string VITE_SUPABASE_URL "$VITE_SUPABASE_URL")"
config="$config,\"supabaseAnonKey\":$(json_string VITE_SUPABASE_ANON_KEY "$VITE_SUPABASE_ANON_KEY")"
config="$config,\"engineApiUrl\":$(json_string VITE_ENGINE_API_URL "$VITE_ENGINE_API_URL")"

origins="$supabase_origin"
case " $origins " in *" $engine_origin "*) ;; *) origins="$origins $engine_origin" ;; esac

if [ -n "${VITE_MCP_SERVER_URL:-}" ]; then
  mcp_origin=$(url_origin VITE_MCP_SERVER_URL "$VITE_MCP_SERVER_URL")
  config="$config,\"mcpServerUrl\":$(json_string VITE_MCP_SERVER_URL "$VITE_MCP_SERVER_URL")"
  case " $origins " in *" $mcp_origin "*) ;; *) origins="$origins $mcp_origin" ;; esac
fi

if [ -n "${VITE_MCP_ENABLE_WRITE_TOOLS:-}" ]; then
  config="$config,\"mcpEnableWriteTools\":$(json_boolean VITE_MCP_ENABLE_WRITE_TOOLS "$VITE_MCP_ENABLE_WRITE_TOOLS")"
fi

if [ -n "${VITE_DOCS_URL:-}" ]; then
  url_origin VITE_DOCS_URL "$VITE_DOCS_URL" >/dev/null
  config="$config,\"docsUrl\":$(json_string VITE_DOCS_URL "$VITE_DOCS_URL")"
fi

[ -f "$INDEX_TEMPLATE" ] || fail "index.html template not found at $INDEX_TEMPLATE"

printf 'window.__SLEEPWALKER_CONFIG__ = {%s};\n' "$config" > "$WEB_ROOT/config.js"

if grep -q "$CONNECT_SRC_TOKEN" "$INDEX_TEMPLATE"; then
  # Origins only contain [A-Za-z0-9.:[]-], the scheme and spaces, so they are
  # safe in this sed replacement.
  sed "s|$CONNECT_SRC_TOKEN|$origins|g" "$INDEX_TEMPLATE" > "$WEB_ROOT/index.html"
else
  echo "sleepwalker-console: warning: $INDEX_TEMPLATE has no $CONNECT_SRC_TOKEN token; keeping the CSP from the build" >&2
  cat "$INDEX_TEMPLATE" > "$WEB_ROOT/index.html"
fi

echo "sleepwalker-console: wrote config.js; connect-src allows 'self' $origins"

exec "$@"
