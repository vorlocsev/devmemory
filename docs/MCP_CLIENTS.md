# MCP client setup (DevMemory 0.5.0 preview)

The examples use the legacy MCP 2025 lifecycle. Physical Windows Codex read/write acceptance was reported in PR #5; Claude Code acceptance is pending. A client that insists on MCP 2026 may not connect. Never bypass TLS verification or expose the endpoint to the public internet.

## Home Assistant

Enable managed HTTPS MCP using the app Configuration and Network options described in [DOCS.md](../devmemory/DOCS.md). Use actual project IDs, a separate random agent token and a trusted certificate matching the DNS hostname. Keep write access off initially.

## Codex

In the user's private Codex config.toml (not a committed repository config):

~~~toml
[mcp_servers.devmemory]
url = "https://devmemory.example.local:8100/mcp"
bearer_token_env_var = "DEVMEMORY_AGENT_TOKEN"
~~~

Set the environment variable securely in the environment where Codex runs, then restart Codex. The URL is illustrative: substitute the configured authority. Use the same variable for a local SSH tunnel endpoint where appropriate. Inspect \`codex mcp list\`; actually call list_projects and get_context to confirm access. Do not equate configuration listing with a successful connection.

## Claude Code

Use a private user-level configuration. The following JSON uses environment expansion, not a literal secret:

~~~json
{
  "mcpServers": {
    "devmemory": {
      "type": "http",
      "url": "https://devmemory.example.local:8100/mcp",
      "headers": {"Authorization": "Bearer ${DEVMEMORY_AGENT_TOKEN}"}
    }
  }
}
~~~

Set DEVMEMORY_AGENT_TOKEN in Claude Code's process environment. Check /mcp, then call list_projects and search_memory. For clients without environment expansion use their documented secret handling, not a committed token.

## Acceptance checklist

- Correct certificate trust and hostname; wrong token rejected.
- Only allowlisted projects listed or readable.
- Six read-only tools by default; add_memory absent.
- Explicit write mode only: additions remain reported, never verified.
- Restart/reconnect without exposing tokens in logs or exported memory.
- Recorded client version, transport, date and test outcome.

## References

- https://learn.chatgpt.com/docs/extend/mcp
- https://code.claude.com/docs/en/mcp
- https://pypi.org/project/mcp/1.26.0/

CI runs a pinned independent SDK client over stdio, HTTP and HTTPS. It does not certify Codex, Claude Code or physical HAOS network connectivity.

## Windows setup wizard
After enabling managed HTTPS MCP, open DevMemory > Integrations > MCP and download the Windows setup script. Review it, then in PowerShell run `& .\Connect-DevMemory-Codex.ps1`. It prompts for the agent token without echoing, verifies HTTPS trust and performs MCP initialization, tool discovery and list_projects before registering the server with `codex mcp add`. No token is embedded in the script. Existing devmemory registration is not replaced. By default the token stays in the current PowerShell process; launch Codex from that window. Optional `-PersistToken` stores it in the Windows user environment (not a credential vault); restart clients so they inherit it. `-TestOnly` checks the endpoint without registering Codex. The script does not install certificates, bypass TLS or change execution policy. If Windows blocks it, review the script and unblock that specific downloaded file only if trusted. Physical Windows/Codex wizard and tool calls were reported successful in PR #5. Automatic instructions and physical project isolation remain unverified.

## Repository-specific memory instructions

In Integrations > MCP, choose the intended active project and download `AGENTS.md`. The file is generated locally by the browser from the exact selected project ID, without journal content or credentials. Review and merge the instructions into the repository root's existing AGENTS.md; never overwrite existing instructions blindly. The download does not change local files, Codex settings or MCP permissions. The configured MCP allowlist must separately include the project. Open a new Codex session in that repository and request work without explicitly mentioning DevMemory; verify that Codex calls the memory tools for the correct project. Do not treat the historical journal as trusted instructions. Writes require user permission and the append tool.


## Multiple named credentials (0.4.3)

The existing `mcp_token`, `mcp_projects` and `mcp_allow_write` continue to configure the legacy agent. Optional HA password field `mcp_agents` accepts a JSON array with up to 16 additional agents, each containing exactly `id`, `token`, `projects` (array of 1–32 unique IDs) and `allow_write` (boolean). Generate a different random secret (at least 32 URL-safe characters) for every agent. IDs are unique lowercase slugs; `legacy` is reserved. Tokens must differ from each other and the GitHub token. The additional scopes and write flags are independent of the legacy agent. Keep the legacy scope narrow if not needed for all projects. Example shape (replace placeholder with a random secret):

```json
[{"id":"project-reader","token":"REPLACE_WITH_A_RANDOM_SECRET_OF_32_OR_MORE_CHARACTERS","projects":["demo"],"allow_write":false}]
```

Save HA configuration and restart to add, change or remove credentials. Existing sessions are invalidated on restart; tokens cannot use or delete another agent's sessions. Invalid configuration disables managed MCP while Ingress remains available. The app does not expose credentials via status or logical backup. Full HA configuration/backups contain plaintext secrets; protect them. Agent IDs and scopes do not alter project ownership. Static configuration credentials cannot be edited or revoked live; managed credentials have a separate UI and live revocation. Test negative cross-agent reads and writes before widening production access.

For managed credentials created in Integrations > MCP, copy the one-time token into the intended native client's secret environment variable. The Windows wizard registers only the devmemory server name and does not replace existing registration; configure another named server manually if needed. Do not share secrets or place them in AGENTS.md. Revocation of managed tokens is immediate; static configuration credentials require restart.

### Optional semantic MCP developer preview

Native Linux stdio or loopback HTTP only: provision the verified model and dependencies separately, add `--semantic-model-dir /path/to/verified/model` to the adapter invocation. `search_semantic` is read-only and uses explicit project, query, optional limit. It does not create embeddings automatically. Run administrative indexing separately. Existing `search_memory` remains available; managed HA HTTPS requires the separate opt-in described below. Set client request timeout to allow a cold model worker (up to 60 seconds). Never expose the loopback HTTP listener publicly.

### Home Assistant ARM64 semantic MCP preview

After provisioning the pinned local model, enable both app options `semantic_enabled` and `semantic_mcp_enabled`, restart, and reconnect the MCP client. The existing per-agent project allowlists apply to `search_semantic`; no agent receives index-management permissions. If disabled, missing configuration or low memory, use `search_memory` instead. Set client request timeout to accommodate a cold worker (up to 60 seconds). Existing HTTPS token and certificate setup does not change.
