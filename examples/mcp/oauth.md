# MCP OAuth setup

Hosted connectors, such as Claude on the web or ChatGPT, connect with OAuth. It
is off until you configure it, and it needs a public HTTPS address for the MCP
server, because hosted clients cannot reach `localhost`.

1. Put a reverse proxy with HTTPS in front of the MCP server, for example at
   `https://mcp.sleepwalker.example.com`.
2. Add these settings to `deploy/compose/.env`:

   ```bash
   MCP_PUBLIC_BASE_URL=https://mcp.sleepwalker.example.com
   MCP_ALLOWED_HOSTS=mcp.sleepwalker.example.com
   MCP_OAUTH_REDIRECT_URIS=<the callback URL from the documentation of your client>
   MCP_OAUTH_CLIENT_SECRET=<output of: openssl rand -hex 32>
   ```

3. Apply them:

   ```bash
   docker compose -f deploy/compose/docker-compose.yml up -d --wait
   ```

4. In the client, add a connector with the address
   `https://mcp.sleepwalker.example.com/mcp`, the client ID `sleepwalker-local`
   and the same client secret.
5. The client opens the approval page of your server. Check which app asks and
   what it asks for. Then paste an MCP token that you made with `manage.py` and
   select **Authorize**.

The app gets a token of its own, with the access it asked for and at most the
access of the token you pasted. It works for 30 days. To end the access earlier,
find the app's token with `manage.py tokens list` and revoke it with
`manage.py tokens revoke <id>`.

Details: `apps/docs/src/content/docs/self-hosting/security.md` (section "MCP
OAuth") and `apps/docs/src/content/docs/mcp/setup.md`.
