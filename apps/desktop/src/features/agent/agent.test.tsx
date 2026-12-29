import { fireEvent, render, screen } from "@testing-library/react";

import { App } from "../../App";
import { AGENT, fakeEngine, SESSION } from "../../test/fakeEngine";
import { agentConfig, claudeCodeCommand } from "./config";

describe("agent page", () => {
  it("writes the block an MCP client expects", () => {
    expect(JSON.parse(agentConfig(AGENT))).toEqual({
      mcpServers: { openbikefit: { command: AGENT.command, args: AGENT.args } },
    });
  });

  it("quotes the paths with spaces in the Claude Code command", () => {
    const agent = { ...AGENT, command: "C:/Program Files/OpenBikeFit/python.exe" };
    expect(claudeCodeCommand(agent)).toBe(
      'claude mcp add openbikefit -- "C:/Program Files/OpenBikeFit/python.exe" -m openbikefit.mcp --data-dir C:/Users/rider/OpenBikeFit',
    );
  });

  it("explains each client, and that videos never leave", async () => {
    const { client } = fakeEngine();
    render(<App client={client} initialPath="/agent" />);
    expect(await screen.findByTestId("agent-config")).toHaveTextContent("mcpServers");
    fireEvent.click(screen.getByRole("button", { name: "Claude Code" }));
    expect(screen.getByTestId("agent-config")).toHaveTextContent("claude mcp add openbikefit");
    expect(screen.getByTestId("agent-never")).toHaveTextContent("Vos vidéos");
    expect(screen.getByTestId("agent-page")).toHaveTextContent("pas un avis médical");
  });

  it("is reached from a report, which no longer asks the questionnaire", async () => {
    const { client, calls } = fakeEngine();
    render(<App client={client} initialPath={`/sessions/${SESSION.session.id}`} />);
    fireEvent.click(await screen.findByRole("link", { name: "Brancher un agent" }));
    expect(await screen.findByTestId("agent-page")).toBeInTheDocument();
    expect(calls.some((c) => /symptoms|advice/.test(c.path))).toBe(false);
  });
});
