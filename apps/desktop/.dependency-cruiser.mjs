// Architecture of the interface (ARCHITECTURE.md §4), checked in CI by `pnpm arch`.
//
//   App.tsx -> features/* -> shared/*
//
// A link between two features is declared here, on purpose. Before adding one, ask whether the
// piece belongs in shared/ instead.
const FEATURE_LINKS = {
  agent: [],
  analyses: ["jobs"],
  analyze: ["bikes", "calibration"],
  bikes: [],
  calibration: [],
  home: ["live", "welcome"],
  jobs: [],
  live: ["bikes", "session"],
  models: [],
  profiles: [],
  session: ["bikes", "calibration", "jobs"],
  settings: ["models"],
  welcome: ["models"],
};

const TESTS = "(\\.test\\.tsx?$|^src/test/)";

const featureRules = Object.entries(FEATURE_LINKS).map(([feature, allowed]) => ({
  name: `feature-${feature}`,
  comment: `features/${feature} may only import: ${[...allowed, "shared"].join(", ")}`,
  severity: "error",
  from: { path: `^src/features/${feature}/`, pathNot: TESTS },
  to: { path: "^src/features/", pathNot: `^src/features/(${[feature, ...allowed].join("|")})/` },
}));

/** @type {import("dependency-cruiser").IConfiguration} */
export default {
  forbidden: [
    ...featureRules,
    {
      name: "feature-undeclared",
      comment: "a new feature must be listed in FEATURE_LINKS",
      severity: "error",
      from: {
        path: "^src/features/",
        pathNot: `^src/features/(${Object.keys(FEATURE_LINKS).join("|")})/`,
      },
      to: {},
    },
    {
      name: "shared-stays-at-the-bottom",
      comment: "shared/ never depends on a page nor on the application",
      severity: "error",
      from: { path: "^src/shared/", pathNot: TESTS },
      to: { path: "^src/(features/|App\\.tsx|main\\.tsx)" },
    },
    {
      name: "features-do-not-import-the-app",
      severity: "error",
      from: { path: "^src/features/", pathNot: TESTS },
      to: { path: "^src/(App|main)\\.tsx$" },
    },
    {
      name: "no-test-code-in-production",
      severity: "error",
      from: { pathNot: TESTS },
      to: { path: TESTS },
    },
    {
      name: "only-shared-api-calls-the-shell",
      comment: "the Tauri commands give the engine's port and secret: shared/api is the only door",
      severity: "error",
      from: { pathNot: "^src/shared/api/" },
      to: { path: "@tauri-apps/api" },
    },
    { name: "no-circular", severity: "error", from: {}, to: { circular: true } },
    {
      name: "not-to-unresolvable",
      comment: "an import that cannot be resolved would escape every other rule",
      severity: "error",
      from: {},
      to: { couldNotResolve: true },
    },
  ],
  options: {
    doNotFollow: { path: "node_modules" },
    tsPreCompilationDeps: true, // type-only imports count too
    tsConfig: { fileName: "tsconfig.json" },
    enhancedResolveOptions: {
      exportsFields: ["exports"],
      conditionNames: ["import", "require", "node", "default", "types"],
    },
  },
};
