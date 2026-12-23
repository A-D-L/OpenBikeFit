import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { createMemoryRouter, NavLink, Outlet, RouterProvider, type RouteObject } from "react-router";

import { AnalyzePage } from "./features/analyze/AnalyzePage";
import { BikePage } from "./features/bikes/BikePage";
import { BikesPage } from "./features/bikes/BikesPage";
import { AnalysisBar } from "./features/jobs/AnalysisBar";
import { LivePage } from "./features/live/LivePage";
import { SessionPage } from "./features/session/SessionPage";
import { SessionsPage } from "./features/sessions/SessionsPage";
import { SettingsPage } from "./features/settings/SettingsPage";
import { WelcomePage } from "./features/welcome/WelcomePage";
import type { EngineClient } from "./shared/api/client";
import { EngineProvider, useEngineState } from "./shared/api/context";

function Shell() {
  const { t } = useTranslation();
  const engine = useEngineState();
  return (
    <div className="layout">
      <nav className="sidebar" aria-label="Navigation">
        <div className="brand">{t("app.name")}</div>
        <NavLink to="/" end>
          {t("nav.sessions")}
        </NavLink>
        <NavLink to="/analyze">{t("nav.analyze")}</NavLink>
        <NavLink to="/bikes">{t("nav.bikes")}</NavLink>
        <NavLink to="/live">{t("nav.live")}</NavLink>
        <NavLink to="/settings">{t("nav.settings")}</NavLink>
        <p className="disclaimer">{t("app.disclaimer")}</p>
      </nav>
      <main>
        {engine.status === "ready" ? (
          <>
            <AnalysisBar />
            <Outlet />
          </>
        ) : engine.status === "connecting" ? (
          <p className="muted">{t("app.connecting")}</p>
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
      { index: true, element: <SessionsPage /> },
      { path: "analyze", element: <AnalyzePage /> },
      { path: "sessions/:sessionId", element: <SessionPage /> },
      { path: "bikes", element: <BikesPage /> },
      { path: "bikes/:bikeId", element: <BikePage /> },
      { path: "live", element: <LivePage /> },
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
