import { render, screen, within } from "@testing-library/react";

import { App } from "../../App";
import { AGENT, fakeEngine } from "../../test/fakeEngine";
import { agentConfig } from "./AgentConnection";

describe("agent connection", () => {
  it("writes the block an MCP client expects", () => {
    expect(JSON.parse(agentConfig(AGENT))).toEqual({
      mcpServers: { openbikefit: { command: AGENT.command, args: AGENT.args } },
    });
  });

  it("says what the agent reads and that videos never leave", async () => {
    const { client } = fakeEngine();
    render(<App client={client} initialPath="/settings" />);
    const panel = await screen.findByTestId("agent-connection");
    expect(await within(panel).findByTestId("agent-config")).toHaveTextContent(
      "openbikefit.mcp",
    );
    expect(within(panel).getByTestId("agent-never")).toHaveTextContent("Vos vidéos");
    expect(panel).toHaveTextContent("pas un avis médical");
  });
});
