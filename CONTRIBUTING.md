# Contribuer à OpenBikeFit

Merci de votre intérêt ! Ce guide explique comment installer le projet, le vérifier et proposer un changement. Les règles de conception sont dans [CLAUDE.md](CLAUDE.md) et [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Installer

Outils : [uv](https://docs.astral.sh/uv/) (Python 3.12), [just](https://just.systems), Node 22 avec [pnpm](https://pnpm.io) 9, et [Rust](https://rustup.rs) pour l'application de bureau (avec les [prérequis Tauri](https://v2.tauri.app/start/prerequisites/)).

```sh
just setup        # uv sync --all-packages + pnpm install
```

## Lancer en développement

Sans poids de modèle ni caméra, le moteur peut tourner en **mode simulé** : un cycliste de synthèse remplace la vidéo et le modèle.

```sh
just engine       # moteur simulé ; il affiche son port et un secret
just ui           # interface sur http://localhost:1420
```

Copiez le port et le secret affichés par le moteur dans `apps/desktop/.env.local` :

```sh
VITE_ENGINE_PORT=…
VITE_ENGINE_SECRET=…
```

Ou lancez tout dans la coquille Tauri, qui démarre le moteur elle-même : `just desktop` (ajoutez `OBF_SIMULATED=1` pour le mode simulé).

### Téléphone comme caméra

Rien à configurer : la page caméra (`apps/phone-camera`) est publiée sur GitHub Pages par le workflow « Camera page », depuis `main`, et la mise en relation passe par des relais publics Nostr. Pour essayer une autre page ou d'autres relais :

```sh
OBF_CAMERA_PAGE_URL=https://camera.exemple/v1/camera/
OBF_PAIRING_RELAYS=wss://relais-a.exemple,wss://relais-b.exemple
```

La page doit être servie en HTTPS pour que le téléphone accepte d'ouvrir la caméra. En mode simulé, un faux téléphone se connecte sans relais.

## Tester l'installateur Windows

Sans Node ni Rust sur sa machine : la CI construit l'installateur. Lancez le workflow « Windows installer (test build) » (onglet *Actions*), ou ajoutez l'étiquette `installer` à une pull request. Le fichier `openbikefit-windows-installer` se télécharge depuis la page du run. Rien n'est publié.

L'installateur embarque le moteur Python et `onnxruntime-directml` : rien d'autre à installer. Le direct tourne sur le GPU s'il y en a un (DirectX 12), sinon sur le CPU ; l'écran d'accueil indique l'accélérateur utilisé.

L'application installée garde ses données dans `%LOCALAPPDATA%\org.openbikefit.desktop`, à part du dossier d'installation ; au premier lancement, elle propose de télécharger le modèle de pose. Pour réutiliser des poids déjà téléchargés, définissez `OBF_MODELS_DIR` (variable d'utilisateur Windows, vue par les programmes démarrés après elle). `OBF_ENGINE` remplace le moteur embarqué par un autre exécutable ; `OBF_ACCELERATOR=cpu` force le CPU.

## Vérifier

```sh
just check        # lint + typage + tests + contrats : ce que fait la CI
```

| Partie | Outils |
| --- | --- |
| Moteur Python | ruff, pyright strict, import-linter (couches hexagonales), pytest + hypothesis |
| Interface, page caméra, relais | ESLint, tsc strict, Vitest |
| Coquille Tauri | rustfmt, clippy, cargo test |
| Contrats d'API | `just gen-contracts`, puis la CI vérifie que `contracts/` est à jour |

## Branches et pull requests

- `main` : versions publiées. `dev` : intégration. On travaille sur des branches courtes (`feat/…`, `fix/…`, `docs/…`) ouvertes vers `dev`.
- Une PR par sujet ; titre et commits au format [Conventional Commits](https://www.conventionalcommits.org/fr/) (`feat(engine): …`, `fix(desktop): …`). La CI vérifie les sujets de commit.
- Une correction de bogue commence par un test qui échoue.
- Jamais de poids de modèle, de vidéo ni de secret dans le dépôt.
- Licences acceptées pour les dépendances et les modèles : MIT, BSD, Apache-2.0.

## Protection des branches (pour les mainteneurs)

Réglages conseillés dans GitHub → Settings → Branches, pour `main` et `dev` :

- exiger une pull request avant de fusionner, avec au moins une approbation ;
- exiger le statut **CI ok** (le job qui résume toute la CI) ;
- exiger des branches à jour avant la fusion ;
- interdire les force-push et la suppression ;
- pour `main` : fusion par « squash » ou « merge commit », depuis `dev` seulement.

## Publier une version

1. PR de `dev` vers `main`, avec le numéro de version mis à jour (`engine/pyproject.toml`, `apps/desktop/package.json`, `apps/desktop/src-tauri/tauri.conf.json` et `Cargo.toml`).
2. Après la fusion, créer le tag `vX.Y.Z` : le workflow *Release (draft)* construit les installeurs et prépare une version **brouillon**, publiée à la main.
