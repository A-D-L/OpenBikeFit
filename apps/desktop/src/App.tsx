import { QueryClient, QueryClientProvider, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { createMemoryRouter, NavLink, Outlet, RouterProvider, type RouteObject, useLocation } from "react-router";

import { AgentPage } from "./features/agent/AgentPage";
import { AnalysesPage } from "./features/analyses/AnalysesPage";
import { AnalyzePage } from "./features/analyze/AnalyzePage";
import { BikePage } from "./features/bikes/BikePage";
import { BikesPage } from "./features/bikes/BikesPage";
import { HomePage } from "./features/home/HomePage";
import { AnalysisBar } from "./features/jobs/AnalysisBar";
import { LivePage } from "./features/live/LivePage";
import { ProfilesPage } from "./features/profiles/ProfilesPage";
import { SessionPage } from "./features/session/SessionPage";
import { SettingsPage } from "./features/settings/SettingsPage";
import { WelcomePage } from "./features/welcome/WelcomePage";
import type { EngineClient } from "./shared/api/client";
import { EngineProvider, useEngineState, useRestartEngine } from "./shared/api/context";

const subLink = ({ isActive }: { isActive: boolean }) => (isActive ? "sub active" : "sub");

function Shell() {
  const { t } = useTranslation();
  const engine = useEngineState();
  const restart = useRestartEngine();
  const queryClient = useQueryClient();
  const { pathname } = useLocation();
  // A report is one of the analyses; a sub-page keeps its parent readable in the menu.
  const analyses = pathname.startsWith("/sessions/")
    ? "active"
    : pathname.startsWith("/analyses/")
      ? "open"
      : "";
  return (
    <div className="layout">
      <nav className="sidebar" aria-label="Navigation">
        <div className="brand">{t("app.name")}</div>
        <NavLink to="/" end>
          {t("nav.home")}
        </NavLink>
        <NavLink
          to="/analyses"
          end
          className={({ isActive }) => (isActive ? "active" : analyses)}
        >
          {t("nav.analyses")}
        </NavLink>
        <NavLink to="/analyses/live" className={subLink}>
          {t("nav.live")}
        </NavLink>
        <NavLink to="/analyses/file" className={subLink}>
          {t("nav.file")}
        </NavLink>
        <NavLink to="/bikes">{t("nav.bikes")}</NavLink>
        <NavLink to="/profiles">{t("nav.profiles")}</NavLink>
        <NavLink to="/agent">{t("nav.agent")}</NavLink>
        <NavLink to="/settings">{t("nav.settings")}</NavLink>
        <p className="disclaimer">{t("app.disclaimer")}</p>
      </nav>
      <main>
        {engine.status === "ready" ? (
          <div className="page">
            <AnalysisBar />
            <Outlet />
          </div>
        ) : engine.status === "connecting" ? (
          <p className="muted">{t("app.connecting")}</p>
        ) : engine.status === "stopped" ? (
          <div className="card stack" role="alert" data-testid="engine-stopped">
            <h1>{t("app.engineStopped")}</h1>
            <p>{t("app.engineStoppedHelp")}</p>
            <div>
              <button
                className="primary"
                onClick={() => {
                  queryClient.clear(); // what the old engine answered
                  restart();
                }}
              >
                {t("app.engineRestart")}
              </button>
            </div>
          </div>
        ) : (
          <div className="card" role="alert">
            <p className="error">{t("app.engineError")}</p>
            <p className="muted">{t("app.engineErrorHelp")}</p>
          </div>
        )}
      </main>
    </div>
  );
}

export const routes: RouteObject[] = [
  {
    element: <Shell />,
    children: [
      { index: true, element: <HomePage /> },
      { path: "analyses", element: <AnalysesPage /> },
      { path: "analyses/live", element: <LivePage /> },
      { path: "analyses/file", element: <AnalyzePage /> },
      { path: "sessions/:sessionId", element: <SessionPage /> },
      { path: "bikes", element: <BikesPage /> },
      { path: "bikes/:bikeId", element: <BikePage /> },
      { path: "profiles", element: <ProfilesPage /> },
      { path: "agent", element: <AgentPage /> },
      { path: "settings", element: <SettingsPage /> },
      { path: "welcome", element: <WelcomePage /> },
    ],
  },
];

export function App({
  client,
  initialPath = "/",
}: {
  client?: EngineClient;
  initialPath?: string;
}) {
  // A memory router: a desktop app has no address bar, and it works the same under tauri://.
  const [router] = useState(() => createMemoryRouter(routes, { initialEntries: [initialPath] }));
  const [queryClient] = useState(
    () => new QueryClient({ defaultOptions: { queries: { retry: 1, refetchOnWindowFocus: false } } }),
  );
  return (
    <QueryClientProvider client={queryClient}>
      <EngineProvider client={client}>
        <RouterProvider router={router} />
      </EngineProvider>
    </QueryClientProvider>
  );
}
