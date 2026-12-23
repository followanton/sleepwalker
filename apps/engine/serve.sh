#!/bin/sh
# Start the engine or the MCP server in a container: serve.sh engine, serve.sh mcp
#
# A service cannot start with a wrong setting or without its database. The
# container then stays up, says why in its log and tries again. If it stopped
# instead, Docker would restart it again and again, and "docker compose up --wait"
# would wait forever: a container that keeps restarting never counts as unhealthy.

trap 'exit 143' TERM INT

case "$1" in
  engine)
    # Creates or updates the database tables, then checks the settings.
    check() { python manage.py migrate && python -c 'import engine_service'; }
    app=engine_service:app
    port=8000
    ;;
  mcp)
    check() { python -c 'import mcp_server_cloud'; }
    app=mcp_server_cloud:app
    port=8002
    ;;
  *)
    echo "Usage: serve.sh engine|mcp" >&2
    exit 2
    ;;
esac

until check; do
  echo "Sleepwalker cannot start yet. The reason is above. Next try in 10 seconds." >&2
  sleep 10 &
  wait $!
done
exec uvicorn "$app" --host 0.0.0.0 --port "$port"
