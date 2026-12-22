/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** Development only: port printed by the engine started on its own. */
  readonly VITE_ENGINE_PORT?: string;
  /** Development only: secret printed by the engine started on its own. */
  readonly VITE_ENGINE_SECRET?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
