# Application de bureau

Interface React + TypeScript dans une coquille Tauri v2. Toute la logique d'analyse est dans le moteur Python (`engine/`) ; la coquille Rust ne fait que :

1. générer un secret de session ;
2. lancer le moteur avec ce secret dans la variable `OBF_SESSION_SECRET` ;
3. lire la ligne `{"event":"ready","port":…}` que le moteur écrit au démarrage ;
4. donner le port et le secret à l'interface par la commande IPC `engine_info` ;
5. arrêter le moteur à la fermeture.

## Développement

- `pnpm dev` : interface seule sur http://localhost:1420. Le moteur se lance à part (`just engine`) ; son port et son secret vont dans `.env.local` (`VITE_ENGINE_PORT`, `VITE_ENGINE_SECRET`).
- `pnpm tauri dev` : application complète. Par défaut la coquille lance `uv run python -m openbikefit.engine` depuis la racine du dépôt ; `OBF_SIMULATED=1` active le mode simulé ; `OBF_ENGINE=<exécutable>` lance un moteur empaqueté.
- `pnpm gen:api` : régénère `src/shared/api/schema.gen.ts` depuis `contracts/openapi.json` (fait automatiquement avant lint, typage, tests et build).

## Organisation

```
src/
  shared/api/        client REST, WebSockets, connexion au moteur, types générés
  shared/overlay/    dessin du squelette (19 points canoniques)
  features/          un dossier par écran : sessions, analyze, session, live, settings
  i18n/              textes (français d'abord)
  test/              faux moteur et données de test produites par le vrai moteur
src-tauri/           coquille Rust
```

Les données de `src/test/fixtures/` viennent du moteur en mode simulé : si le format de l'API change, régénérez-les avec `just ui-fixtures` et relancez `pnpm test`.
