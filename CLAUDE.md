# CLAUDE.md – OpenBikeFit

Guide de développement pour Claude et les contributeurs. Version 0.1, à ajuster au fil du projet.

## Le projet en bref

Bike fitting open source (MIT) à partir de vidéo. Les choix qui comptent, tirés de [docs/RECHERCHE.md](docs/RECHERCHE.md) :
**fiabilité mesurée d'abord**, conseils en **mm**, **multi-vues / asymétrie**, **mode en direct + suivi avant/après**, **gratuit et privé** (la vidéo reste sur les machines de l'utilisateur).

## Référence

**[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) fait foi** : décisions (§17), signatures des ports (§5), schéma des points (§6), protocoles (§11), spikes et jalons (§14-15). En cas de conflit avec ce fichier, c'est ARCHITECTURE.md qui gagne ; mettre ce fichier à jour.

## Décisions clés (résumé)

- Moteur Python local (onnxruntime, accélérateur choisi selon le matériel, packs téléchargés) ; interface **React + TypeScript dans Tauri v2** ; Windows, Linux, macOS.
- Le moteur possède toutes les sources vidéo ; l'interface n'a aucune logique métier.
- Téléphone : QR + WebRTC ; page caméra sur GitHub Pages, signalisation chiffrée par relais publics Nostr (sans compte) ; repli « importer le fichier ».
- Direct = valeurs indicatives ; recommandations seulement depuis l'enregistrement, en FP32 de référence (sur un GPU validé par le banc `parity`, sinon sur le CPU).
- Modèles de pose choisis par banc d'essai.
- Agent IA : serveur MCP local ([docs/AGENT.md](docs/AGENT.md)). **Jamais de vidéo, d'image ni de chemin de fichier vers un fournisseur d'IA** ; un test le vérifie.

## Décisions ouvertes (ne pas trancher sans l'utilisateur)

Voir ARCHITECTURE.md §18. Les décisions marquées « à valider par un spike » ne doivent pas être considérées comme définitives avant ce spike.

## Organisation du dépôt

```
apps/desktop/         Tauri v2 (src-tauri/ en Rust, src/ en React + TS)
apps/phone-camera/    Page caméra (Vite + TS)
engine/               Paquet Python openbikefit
  src/openbikefit/
    domain/           Pur : skeleton, camera, geometry, kinematics, quality, fit, entités
    application/      Cas d'usage, étape de pipeline pure, ports (Protocols)
    adapters/         api/, mcp/, inference/, capture/, phone_link/, profiles/, storage/
    bootstrap.py      Seul endroit qui assemble les implémentations concrètes
  tests/              unit/, integration/, golden/
bench/                Paquet openbikefit_bench (dépend d'engine, jamais l'inverse)
services/relay/       Ancien relais Cloudflare (remplacé, à retirer)
models/manifest.json  Registre des modèles ; poids jamais commités
```

Ports (v1) : `FrameSource`, `PoseFrameProcessor`, `PairingService`, `SessionRepository`, `TrackStore`, `VideoStore`, `FrameRecorder`, `PlaybackEncoder`. Ne pas créer de port sans au moins deux implémentations réelles ou une fausse implémentation de test.

## Principes SOLID appliqués ici

- **S** : un module = une raison de changer. Le calcul d'angle ne sait pas d'où viennent les points.
- **O** : ajouter un modèle ou un environnement d'exécution = ajouter un adaptateur enregistré dans un registre, sans modifier le pipeline.
- **L** : tout `PoseFrameProcessor` renvoie le même schéma canonique de points, quel que soit le modèle.
- **I** : petits ports ciblés plutôt qu'une grosse interface « Engine ».
- **D** : les cas d'usage reçoivent leurs dépendances par le constructeur ; aucun singleton global, aucune instanciation cachée.

## Style Python

- Python 3.12, espace de travail **uv** ; tâches communes avec **`just`** ; TypeScript avec **pnpm**.
  Attention : `onnxruntime`, `onnxruntime-gpu`, `onnxruntime-openvino` et `onnxruntime-directml` **ne s'installent pas ensemble** : d'où les packs d'accélération (ARCHITECTURE.md §13).
- **ruff** (lint + format), **pyright en mode strict**, **pytest** (+ hypothesis pour les fonctions géométriques).
- Typage complet ; `numpy.typing.NDArray` avec le dtype ; `@dataclass(frozen=True, slots=True)` pour les valeurs du domaine.
- Fonctions courtes, noms explicites, pas de nombres magiques : les seuils vont dans des constantes nommées ou dans la config des profils.
- Erreurs : exceptions du domaine typées ; ne jamais avaler une exception en silence.
- Code, identifiants et commentaires en **anglais** ; docs utilisateur et README en **français** (version anglaise plus tard).
- Logs structurés (`logging`), pas de `print` hors scripts de bench.

## Conventions vision numérique

- Coordonnées des points en **pixels de l'image source, après correction de la distorsion**, origine en haut à gauche, y vers le bas. Les modèles qui produisent des coordonnées normalisées ou recadrées sont reconvertis dans l'adaptateur.
- Schéma canonique de 19 points (ARCHITECTURE.md §6), avec une correspondance par modèle. **Talon et pointe du pied sont nécessaires** à l'angle de cheville : un point non fourni vaut `NaN` avec une confiance de 0.
- Angles en **degrés**, distances en **mm** après calibration (px avant), temps en **secondes**. La cinématique utilise `ts_source`, jamais l'indice de l'image ni un fps supposé.
- Une seule étape pure `process(frame) -> FrameResult`, partagée par le direct, l'enregistrement et le banc d'essai.
- Images en `uint8` BGR (convention OpenCV) jusqu'à l'adaptateur d'inférence, qui gère son propre prétraitement.
- Toute mesure renvoyée à l'utilisateur est accompagnée d'un **indice de confiance** ; en dessous du seuil, pas de recommandation.

## Banc d'essai des modèles

- Mesurer la latence **prétraitement et post-traitement compris** : échauffement (≥ 20 itérations), puis médiane, 95ᵉ centile et FPS soutenus.
- Chaque résultat enregistre l'empreinte du matériel (CPU, GPU, pilote, EP, versions) et la config exacte, en JSON dans `bench/results/`.
- Précision jugée sur **nos** métriques : erreur d'angle (genou en bas, hanche, dos), répétabilité entre sessions, tremblement temporel ; l'erreur en pixels vient en second.
- Reproductibilité : seeds fixées, versions figées, jeux de données décrits (aucune vidéo identifiable commitée).

## Licences : vérifier avant d'ajouter une dépendance ou un modèle

- Acceptées : MIT, BSD, Apache-2.0.
- **Refusées sans accord explicite de l'utilisateur** : AGPL/GPL (ex. Ultralytics YOLO), non commerciales (ex. Sapiens CC-BY-NC).
- Noter la licence de chaque modèle dans le registre des modèles.

## Tests

- Le domaine se teste sans I/O, sur des données synthétiques (jambe simulée qui pédale) et des cas de référence en JSON dans `tests/golden/`.
- Les adaptateurs ont des tests d'intégration marqués (`@pytest.mark.gpu`, `@pytest.mark.openvino`…) ignorés si le matériel est absent.
- Une correction de bug commence par un test qui échoue.

## Git

- Branche `main` protégée par l'usage : travailler sur des branches courtes, une PR par sujet.
- Messages de commit au format Conventional Commits (`feat:`, `fix:`, `bench:`, `docs:`…).
- Jamais de poids de modèles, de vidéos ni de secrets dans le dépôt.

## Comment travailler avec Claude sur ce projet

- Proposer un plan court avant un changement structurant ; demander avant d'ajouter une dépendance lourde ou de trancher une décision ouverte.
- Garder les commandes de vérification à jour ici dès qu'elles existent (lint, typage, tests, bench).

## Commandes de vérification

| Quoi | Commande |
| --- | --- |
| Tout ce que fait la CI | `just check` |
| Lint et format Python | `uv run ruff check .` · `uv run ruff format --check .` |
| Typage Python (strict) | `uv run pyright` |
| Couches hexagonales | `uv run lint-imports` |
| Architecture de l'interface | `pnpm --filter @openbikefit/desktop arch` |
| Tests du moteur | `uv run pytest engine` (sans modèles : `-m "not models and not gpu and not dml"`) |
| Contrats d'API | `just gen-contracts` ; la CI échoue si `contracts/` n'est pas à jour |
| TypeScript (interface, page caméra, relais) | `pnpm -r lint` · `pnpm -r typecheck` · `pnpm -r test` |
| Coquille Tauri | `cargo fmt --check` · `cargo clippy --all-targets -- -D warnings` · `cargo test` (dans `apps/desktop/src-tauri`) |
| Données de test de l'interface | `just ui-fixtures` |
| Moteur sans modèle ni caméra | `uv run python -m openbikefit.engine --simulated` |
| Serveur MCP (agent IA) | `uv run python -m openbikefit.mcp --data-dir <dossier>` |
| Parité GPU/CPU de l'analyse (Zwift fermé) | `$env:PYTHONPATH = "engine\src"; bench\.venv-dml\Scripts\python -m openbikefit_bench.parity --device dml` (voir `bench/README.md`) |

Branches : `main` (versions), `dev` (intégration) ; les PR vont vers `dev`. Le job **CI ok** résume toute la CI.
