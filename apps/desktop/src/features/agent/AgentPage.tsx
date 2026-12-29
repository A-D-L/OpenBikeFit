// How to plug an AI agent into the measures, through the local MCP server (issue #71).
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { useEngine } from "../../shared/api/context";
import type { AgentOut } from "../../shared/api/types";
import { QueryState } from "../../shared/ui/QueryState";
import { agentConfig, claudeCodeCommand } from "./config";

const SHARED = ["sessions", "angles", "symptoms", "advice"] as const;
const NEVER = ["video", "images", "files"] as const;
const EXAMPLES = ["comfort", "compare", "reliable"] as const;

const CLIENTS = ["desktop", "code", "other"] as const;
type Client = (typeof CLIENTS)[number];
const STEPS: Record<Client, readonly string[]> = {
  desktop: ["open", "paste", "restart"],
  code: ["run", "check"],
  other: ["open", "paste", "restart"],
};

function CopyBlock({ text }: { text: string }) {
  const { t } = useTranslation();
  const [copied, setCopied] = useState<"no" | "yes" | "failed">("no");
  return (
    <div className="stack">
      <pre className="config" data-testid="agent-config">
        {text}
      </pre>
      <div className="row">
        <button
          className="primary"
          onClick={() => {
            navigator.clipboard.writeText(text).then(
              () => {
                setCopied("yes");
              },
              () => {
                setCopied("failed");
              },
            );
          }}
        >
          {copied === "yes" ? t("agent.copied") : t("agent.copy")}
        </button>
        {copied === "failed" && (
          <span className="error" role="alert">
            {t("agent.copyFailed")}
          </span>
        )}
      </div>
    </div>
  );
}

function Setup({ agent }: { agent: AgentOut }) {
  const { t } = useTranslation();
  const [client, setClient] = useState<Client>("desktop");
  return (
    <>
      <div className="segmented" role="group" aria-label={t("agent.client")}>
        {CLIENTS.map((c) => (
          <button
            key={c}
            aria-pressed={c === client}
            onClick={() => {
              setClient(c);
            }}
          >
            {t(`agent.clients.${c}`)}
          </button>
        ))}
      </div>
      <ol className="steps">
        {STEPS[client].map((step) => (
          <li key={step}>{t(`agent.steps.${client}.${step}`)}</li>
        ))}
      </ol>
      <CopyBlock
        key={client}
        text={client === "code" ? claudeCodeCommand(agent) : agentConfig(agent)}
      />
      <p className="muted">{t("agent.closedApp")}</p>
    </>
  );
}

export function AgentPage() {
  const { t } = useTranslation();
  const engine = useEngine();
  const agent = useQuery({ queryKey: ["agent"], queryFn: engine.agent });
  return (
    <div className="stack" data-testid="agent-page">
      <header className="page-header">
        <h1>{t("agent.title")}</h1>
        <p className="muted">{t("agent.intro")}</p>
      </header>
      <div className="split">
        <section className="card stack">
          <h2>{t("agent.howTitle")}</h2>
          <QueryState query={agent}>{(a) => <Setup agent={a} />}</QueryState>
        </section>
        <section className="card stack">
          <h2>{t("agent.askTitle")}</h2>
          {EXAMPLES.map((k) => (
            <blockquote key={k}>{t(`agent.examples.${k}`)}</blockquote>
          ))}
          <p className="muted">{t("agent.asksBack")}</p>
        </section>
      </div>
      <div className="split">
        <section className="card">
          <h2>{t("agent.sharedTitle")}</h2>
          <ul>
            {SHARED.map((k) => (
              <li key={k}>{t(`agent.shared.${k}`)}</li>
            ))}
          </ul>
          <p className="muted">{t("agent.provider")}</p>
        </section>
        <section className="card" data-testid="agent-never">
          <h2>{t("agent.neverTitle")}</h2>
          <ul>
            {NEVER.map((k) => (
              <li key={k}>{t(`agent.never.${k}`)}</li>
            ))}
          </ul>
          <p className="muted">{t("agent.notMedical")}</p>
        </section>
      </div>
    </div>
  );
}
