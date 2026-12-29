// What to paste in an agent's MCP settings (docs/AGENT.md).
import type { AgentOut } from "../../shared/api/types";

/** The block of a JSON configuration file (Claude Desktop, Cursor, Gemini CLI…). */
export function agentConfig(agent: AgentOut): string {
  return JSON.stringify(
    { mcpServers: { [agent.server]: { command: agent.command, args: agent.args } } },
    null,
    2,
  );
}

const quoted = (arg: string) => (/[\s"]/.test(arg) ? `"${arg.replaceAll('"', '\\"')}"` : arg);

/** The command that adds the server to Claude Code. */
export function claudeCodeCommand(agent: AgentOut): string {
  return ["claude", "mcp", "add", agent.server, "--", agent.command, ...agent.args]
    .map(quoted)
    .join(" ");
}
