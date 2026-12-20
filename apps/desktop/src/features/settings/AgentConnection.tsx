import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { useEngine } from "../../shared/api/context";
import type { AgentOut } from "../../shared/api/types";
import { QueryState } from "../../shared/ui/QueryState";

/** The block to paste into an agent client's MCP settings (Claude Desktop's format). */
export function agentConfig(agent: AgentOut): string {
  return JSON.stringify(
    { mcpServers: { [agent.server]: { command: agent.command, args: agent.args } } },
    null,
    2,
  );
}

const SHARED = ["sessions", "angles", "symptoms", "advice"] as const;
const NEVER = ["video", "images", "files"] as const;

export function AgentConnection() {
  const { t } = useTranslation();
  const engine = useEngine();
  const agent = useQuery({ queryKey: ["agent"], queryFn: engine.agent });
  const [copied, setCopied] = useState(false);

  const copy = (text: string) => {
    void navigator.clipboard.writeText(text).then(() => {
      setCopied(true);
    });
  };

  return (
    <section className="card" data-testid="agent-connection">
      <h2>{t("agent.title")}</h2>
      <p>{t("agent.intro")}</p>
      <div className="row" style={{ alignItems: "flex-start", gap: "2rem" }}>
        <div>
          <strong>{t("agent.sharedTitle")}</strong>
          <ul>
            {SHARED.map((k) => (
              <li key={k}>{t(`agent.shared.${k}`)}</li>
            ))}
          </ul>
        </div>
        <div data-testid="agent-never">
          <strong>{t("agent.neverTitle")}</strong>
          <ul>
            {NEVER.map((k) => (
              <li key={k}>{t(`agent.never.${k}`)}</li>
            ))}
          </ul>
        </div>
      </div>
      <p className="muted">{t("agent.provider")}</p>
      <p className="muted">{t("agent.notMedical")}</p>
      <h3>{t("agent.howTitle")}</h3>
      <p>{t("agent.how")}</p>
      <QueryState query={agent}>
        {(a) => {
          const text = agentConfig(a);
          return (
            <>
              <pre className="config" data-testid="agent-config">
                {text}
              </pre>
              <button
                type="button"
                onClick={() => {
                  copy(text);
                }}
              >
                {copied ? t("agent.copied") : t("agent.copy")}
              </button>
            </>
          );
        }}
      </QueryState>
      <p>{t("agent.example")}</p>
      <blockquote>{t("agent.examplePrompt")}</blockquote>
    </section>
  );
}
