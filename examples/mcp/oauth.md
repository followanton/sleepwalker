# MCP OAuth setup

OAuth lets an MCP client connect through your instance's sign-in page instead
of a pasted token. It is off until you configure it, and it needs a public
HTTPS address for the MCP server, because hosted clients cannot reach
`localhost`.

1. Serve the MCP server over HTTPS, for example at
   `https://mcp.sleepwalker.example.com`.
2. Set these in the MCP server's environment:

   ```bash
   MCP_PUBLIC_BASE_URL=https://mcp.sleepwalker.example.com
   MCP_ALLOWED_HOSTS=mcp.sleepwalker.example.com
   MCP_OAUTH_REDIRECT_URIS=<the callback URL your MCP client documents>
   MCP_OAUTH_CLIENT_ID=sleepwalker-local
   MCP_OAUTH_CLIENT_SECRET=<output of: openssl rand -hex 32>
   ```

3. Restart the MCP server.
4. In the client, add the endpoint `https://mcp.sleepwalker.example.com/mcp`
   with the same client ID and client secret.
5. The client opens the sign-in page. Sign in with your Sleepwalker account,
   review the requested access and authorize the connection.

Details: `apps/docs/src/content/docs/self-hosting/security.md` (section
"MCP OAuth") and `apps/docs/src/content/docs/mcp/setup.md`.
