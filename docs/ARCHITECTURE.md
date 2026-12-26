# Architecture d'OpenBikeFit

*Version 0.2 – décembre 2026. Révisée après trois relectures critiques (conception, simplicité, prêt à coder) et les réponses du responsable produit. Rien n'est encore codé : les **spikes** du §13 valident les hypothèses risquées avant les fonctionnalités.*

## 1. Objectifs, contraintes et cibles chiffrées

| Exigence | Conséquence sur l'architecture |
|---|---|
| Précision et **répétabilité** (argument n°1) | Pistes de points immuables et versionnées ; analyse finale en **FP32 de référence** (sur un GPU validé s'il y en a un, écart GPU/CPU mesuré et borné) ; modèle de caméra et correction de distorsion |
| **Temps réel** ≥ 15 fps sans trop réduire l'image | Pose sur recadrage en pleine résolution ; accélérateur adapté au matériel |
| **Vie privée** | Tout le calcul est local ; les relais publics ne voient que des messages de connexion chiffrés, jamais la vidéo |
| Téléphone comme caméra | Appairage par QR, WebRTC sur le réseau local, repli « enregistrer puis importer » |
| Windows x64, Linux x64/ARM64, macOS Apple Silicon/Intel | Tauri + Python autonome, packs d'accélération téléchargés |
| Cyclistes chez eux en v1 | Un profil local, plusieurs vélos ; pas de comptes ni de cloud |

### Cibles non fonctionnelles (à confirmer par le banc d'essai)

| Cible | Valeur v1 |
|---|---|
| Matériel de référence « bas » | Portable 4 cœurs récent sans GPU dédié |
| Matériel de référence « haut » | PC avec GPU NVIDIA série RTX 3000 ou plus |
| Débit en direct | ≥ 15 fps (bas), ≥ 30 fps (haut), de l'image capturée aux points affichés |
| Latence aperçu + squelette | ≤ 150 ms au 95ᵉ centile (webcam locale) |
| Précision (mode enregistrement) | Erreur absolue moyenne de l'angle du genou au point mort bas ≤ 3° par rapport à la vérité terrain |
| Répétabilité | Recommandation de hauteur de selle stable à ± 3 mm entre deux enregistrements identiques |
| Taille de l'installateur de base | ≤ 250 Mo (packs d'accélération en plus) |
| Démarrage à froid | ≤ 10 s jusqu'à l'écran d'accueil |
| Mémoire | ≤ 2 Go en direct |

**Hors périmètre v1** : comptes et synchronisation, gestion multi-clients pour fitters, app mobile native, inférence dans le navigateur, signature du code (v1 non signée, voir D14).

## 2. Contexte (C4 niveau 1)

```mermaid
flowchart LR
  rider([Cycliste])
  subgraph pc[PC de l'utilisateur]
    app[OpenBikeFit Desktop]
  end
  phone[Cellulaire<br/>page caméra web]
  relay[(Relais publics Nostr<br/>Internet, sans compte)]
  releases[(GitHub Releases<br/>installateurs, packs, modèles)]

  rider -- utilise --> app
  rider -- place sur trépied --> phone
  phone -- vidéo WebRTC<br/>réseau local --> app
  phone -. connexion chiffrée .-> relay
  app -. connexion chiffrée .-> relay
  app -. télécharge pack + modèles<br/>vérifiés sha256 .-> releases
```

## 3. Conteneurs (C4 niveau 2)

```mermaid
flowchart TB
  subgraph desktop[OpenBikeFit Desktop - installé]
    shell[Coquille Tauri v2 - Rust<br/>fenêtre, démarre/arrête le moteur,<br/>transmet le secret de session]
    ui[Interface React + TS<br/>webview Tauri]
    engine[Moteur Python<br/>Python autonome + venv verrouillé]
    packs[(Pack d'accélération<br/>onnxruntime-gpu / openvino / directml)]
    data[(Données locales<br/>SQLite + fichiers)]
  end
  cam[Page caméra<br/>Vite + TS, GitHub Pages]
  relay[Relais publics Nostr<br/>événements éphémères]
  page[Page caméra<br/>GitHub Pages, statique]

  shell -- lance, surveille, arrête l'arbre de processus --> engine
  shell -- IPC Tauri : port + secret --> ui
  ui -- REST + 2 WebSockets<br/>127.0.0.1 --> engine
  engine -- importe --> packs
  engine --> data
  cam -- WebRTC média + data channel --> engine
  cam -. signalisation .-> relay
  engine -. signalisation .-> relay
```

- **Coquille Tauri** : le moins de Rust possible. Elle lance `python -m openbikefit.engine` depuis ses ressources. Le moteur se lie au port 0 et annonce le vrai port sur sa sortie standard, ce qui évite une course sur le port. La coquille transmet le port et un **secret de session** à l'interface par IPC (jamais dans une URL). Elle place le moteur dans un groupe de processus (Job Object sous Windows) pour qu'aucun processus orphelin ne survive à un plantage.
- **Interface** : aucune logique métier.
- **Moteur** : **seul propriétaire** des sources vidéo, de l'inférence, des calculs et des données.
- **Page caméra** : une page minimale (Vite + TypeScript, sans React) qui capture et envoie la vidéo. Son URL est **versionnée** (`/v1/`) et c'est le QR qui fixe la version : une mise à jour de la page ne casse pas les moteurs déjà installés.
- **Relais** : il a besoin d'un état (des salles qui expirent), d'où le Durable Object. Il ne voit que des messages chiffrés.

## 4. Organisation du dépôt et outillage

```
apps/
  desktop/            Tauri v2 : src-tauri/ (Rust) + src/ (React + TS)
  phone-camera/       Page caméra (Vite + TS)
engine/               Paquet Python openbikefit (src/openbikefit/…)
bench/                Paquet Python openbikefit_bench (dépend d'engine)
services/relay/       Ancien relais Cloudflare (remplacé par D5 révisée, à retirer)
models/manifest.json  Registre des modèles (version, sha256, licence, points fournis)
docs/                 RECHERCHE, ARCHITECTURE, adr/
justfile              Tâches communes : setup, dev, lint, test, gen-contracts, bench
```

- **Python 3.12** géré par **uv** (espace de travail uv : `engine`, `bench`) ; **Node 22 + pnpm** (espace de travail : `apps/*`, `services/relay`) ; **Rust stable** pour Tauri. Versions fixées dans `.python-version`, `.nvmrc` et `rust-toolchain.toml`.
- **`just`** comme lanceur de tâches multiplateforme.
- En développement, `just dev` lance le moteur via `uv run` et l'interface via Vite ; la coquille Tauri pointe vers ce moteur au lieu de l'embarquer.

## 5. Composants du moteur et règles de dépendance

Les flèches signifient « dépend de ».

```mermaid
flowchart TB
  bootstrap[bootstrap<br/>composition root, config, chemins par OS]

  subgraph adapters
    api[api<br/>FastAPI, WebSockets, schémas pydantic]
    mcp[mcp<br/>consultation par un agent IA,<br/>stdio, jamais de vidéo]
    inference[inference<br/>sessions ONNX, choix de l'accélérateur,<br/>registre et cache des modèles,<br/>pré/post-traitement par modèle]
    capture[capture<br/>webcam OpenCV, fichier vidéo]
    phonelink[phone_link<br/>relais publics + aiortc]
    storage[storage<br/>SQLite, pistes de points, vidéos]
  end

  subgraph application
    usecases[cas d'usage<br/>RecordAndAnalyze, LivePreview,<br/>Calibrate, PairPhone, Sessions]
    pipeline[étape de pipeline pure<br/>process frame → FrameResult<br/>+ exécuteur en thread]
    ports[[ports<br/>FrameSource, PoseFrameProcessor,<br/>PairingService, SessionRepository,<br/>TrackStore, VideoStore,<br/>FrameRecorder, PlaybackEncoder]]
  end

  subgraph domain[domain - pur]
    skeleton[skeleton<br/>schéma canonique de points]
    camera[camera<br/>intrinsèques, distorsion, plan, échelle]
    geometry[geometry<br/>angles, distances]
    kinematics[kinematics<br/>lissage, coups de pédale,<br/>point mort bas, synchro multi-vues]
    quality[quality<br/>indice de confiance]
    fit[fit<br/>profils, recommandations]
    model[entités<br/>Session, Capture, Analysis…]
  end

  bootstrap --> adapters
  bootstrap --> application
  api --> usecases
  inference --> ports
  capture --> ports
  phonelink --> ports
  storage --> ports
  usecases --> pipeline
  usecases --> ports
  usecases --> domain
  pipeline --> ports
  pipeline --> domain
  ports --> model
  fit --> kinematics
  fit --> quality
  kinematics --> geometry
  geometry --> camera
  camera --> skeleton
  quality --> skeleton
```

**Règles vérifiées en CI (import-linter)** :
1. `domain` n'importe que la bibliothèque standard, `numpy` et `scipy`.
2. `application` n'importe que `domain`.
3. `bench` dépend d'`engine`, jamais l'inverse : le banc d'essai réutilise le code de production.
4. Les adaptateurs sont indépendants entre eux, sauf les liens déclarés dans `pyproject.toml`.
5. Le serveur MCP n'atteint jamais le code qui lit des images ou des fichiers vidéo.

**Règles de l'interface vérifiées en CI (dependency-cruiser, `apps/desktop/.dependency-cruiser.mjs`)** :
1. `App` → `features/*` → `shared/*`, jamais l'inverse, et aucun cycle.
2. Une page n'importe une autre page que si le lien est déclaré.
3. Seul `shared/api` parle au moteur et à la coquille Tauri (ESLint interdit `fetch` et `WebSocket` ailleurs).

Les ports n'existent que là où il y a au moins deux implémentations réelles ou une fausse implémentation pour les tests. Le reste (détection du matériel, cache des modèles, publication d'événements, horloge) reste en classes concrètes à l'intérieur des adaptateurs, assemblées par `bootstrap`.

### Signatures des ports (v1)

```python
@dataclass(frozen=True, slots=True)
class Frame:
    image: NDArray[np.uint8]   # H×W×3, BGR
    ts_source: float           # secondes, horloge de la source (RTP, horodatage du fichier, caméra)
    ts_arrival: float          # secondes, horloge monotone du moteur
    source_id: str
    frame_id: int

class FrameSource(Protocol):
    def frames(self) -> Iterator[Frame]: ...            # tire les images ; s'arrête en fin de flux
    def close(self) -> None: ...

class PoseFrameProcessor(Protocol):                     # gère en interne détection, suivi et recadrage
    capabilities: SkeletonCapabilities                  # points réellement fournis par le modèle
    def process(self, frame: Frame) -> Pose | None: ... # Pose = points canoniques + confiances

class PairingService(Protocol):
    def start(self) -> PairingTicket: ...               # URL + clé pour le QR, expiration
    def source(self, ticket: PairingTicket) -> FrameSource: ...

class FrameRecorder(Protocol):                          # enregistrement du mode direct (#19)
    def write(self, frame: Frame) -> bool: ...
    def close(self) -> None: ...

class PlaybackEncoder(Protocol):                        # copie de lecture (#42)
    def write(self, image: NDArray[np.uint8], matrix: NDArray[np.float64]) -> None: ...
    def finish(self) -> Path: ...                       # fichier temporaire, importé dans VideoStore
    def abort(self) -> None: ...
```

`PoseFrameProcessor` remplace le duo détecteur + estimateur : un modèle en une étape (RTMO) et un modèle top-down (RTMPose + suivi de la boîte englobante) respectent tous les deux le même contrat.

## 6. Schéma canonique des points

| id | nom | | id | nom |
|---|---|---|---|---|
| 0 | nose | | 9 | left_hip |
| 1 | left_shoulder | | 10 | right_hip |
| 2 | right_shoulder | | 11 | left_knee |
| 3 | left_elbow | | 12 | right_knee |
| 4 | right_elbow | | 13 | left_ankle |
| 5 | left_wrist | | 14 | right_ankle |
| 6 | right_wrist | | 15 | left_heel / 16 right_heel |
| 7 | left_ear | | 17 | left_toe / 18 right_toe |
| 8 | right_ear | | | |

- Coordonnées en **pixels de l'image source, après correction de la distorsion**.
- `confidence` ∈ [0, 1] est le score du modèle. Un point **non fourni** par le modèle vaut `NaN` avec `confidence = 0`, et il est absent de `capabilities` (par exemple, COCO-17 n'a ni talon ni pointe de pied).
- Les correspondances par modèle (COCO-17, Halpe-26, BlazePose-33, WholeBody-133) vivent dans l'adaptateur `inference`, à côté de chaque modèle.

## 7. Pipeline, temps et concurrence

```mermaid
sequenceDiagram
  participant Src as FrameSource (thread)
  participant Run as Exécuteur (thread)
  participant P as process(frame) pur
  participant Ev as Canal événements (fiable)
  participant Pv as Canal aperçu (peut sauter)
  participant UI as Interface

  loop
    Src->>Run: Frame (file bornée, dernière image gagne)
    Run->>P: process(frame)
    P-->>Run: FrameResult (pose, angles, qualité)
    Run->>Pv: binaire {frame_id, ts, points} + JPEG réduit
    Run->>Ev: métriques à chaque coup de pédale, alertes, images sautées
    Pv-->>UI: canvas : image + squelette synchronisés
    Ev-->>UI: cartes, graphiques
  end
```

- **Une seule étape pure** `process(frame) -> FrameResult`, réutilisée par le direct, le mode enregistrement et le banc d'essai : les chiffres sont cohérents partout.
- **Aperçu = WebSocket binaire** : chaque message contient l'en-tête (identifiant, horodatage, points) suivi de l'image JPEG réduite. L'interface décode avec `createImageBitmap` et dessine image et squelette sur le même canvas : la synchronisation est garantie par construction. On n'utilise ni MJPEG (aucun horodatage par image) ni WebRTC vers la webview (absent de WebKitGTK sous Linux).
- **Deux canaux** : l'aperçu peut sauter des images (une file bornée par client) ; les événements et métriques ne sont **jamais** perdus.
- **Temps** : chaque image garde `ts_source` et `ts_arrival`. La cinématique utilise uniquement `ts_source`, jamais l'indice de l'image ni un fps supposé (les vidéos de téléphone ont souvent une cadence variable).
- **Concurrence** : threads en v1. Le décodage vidéo d'aiortc, l'encodage JPEG et numpy se disputent le GIL. Le **spike S5** le mesure. Si le seuil n'est pas tenu, l'exécuteur passe dans un **processus séparé** avec un tampon circulaire en mémoire partagée. L'interface `PipelineHost` isole ce choix.
- **Direct = valeurs indicatives** (D11) ; les **recommandations** ne viennent que du mode enregistrement : 60 fps, chaque image analysée, en **FP32 de référence** (D12), sur un GPU validé quand il y en a un, sinon sur le CPU.
- **Un calcul à la fois sur le GPU** (issue #67) : les sessions du direct et de l'analyse passent chacune leur tour, et le direct s'efface tant que l'analyse utilise la carte (l'image continue, sans squelette). Les deux ensemble ont fait planter un pilote NVIDIA. La coquille Tauri signale un moteur arrêté et peut le redémarrer.
- **Analyse rapide d'un enregistrement** (issue #64) : un premier passage trouve l'orientation sur les premières images et le cycliste sur une quinzaine d'images réparties. Cycliste et caméra en place : **un seul recadrage** (boîte médiane) pour toutes les images (`steady`). Sinon, la boîte est interpolée entre des détections plus rapprochées (`following`). Sans plan possible (modèle à une étape, orientation incertaine), le détecteur tourne sur chaque image (`every-frame`). La méthode est notée avec les points et dans le rapport. Mesures : `bench/results/speedup__*.json`.
- **Côté filmé** : trouvé sur le cycliste (la jambe la mieux vue sur tout l'enregistrement ; juste sur les 20 clips publics) sauf choix explicite. Le rapport signale une analyse faite sur la jambe cachée, et la refait à partir des points déjà mesurés.
- **Vidéo à rejouer** : préparée par une tâche à part, après l'analyse ; le rapport n'attend pas. Encodée en VP8 temps réel par PyAV, avec OpenCV en repli.
- **Analyses en arrière-plan** : une à la fois, les autres attendent. `GET /jobs` donne celles qui ne sont pas finies ; `POST /jobs/{id}/pause`, `/resume` et `/cancel` agissent entre deux images. Un arrêt ne garde rien : la copie de la vidéo est supprimée (jamais le fichier d'origine de l'utilisateur, ni une vidéo déjà utilisée par une autre analyse). L'interface l'affiche en haut de toutes les pages, et dans la section « En cours » de la page Analyse (qui réunit la liste des analyses et les sous-pages « En direct » et « D'un fichier »).
- **Enregistrement de référence depuis le direct** : un **délai de départ** configurable (10 s par défaut, 0 à 60 s, état `countdown`) laisse le temps de s'installer sur le vélo. Il est compté sur l'horloge de la source, en additionnant les écarts entre images (un écart négatif ou de plus de 1 s, après une reconnexion du téléphone, ne compte pas ou est plafonné). Ensuite l'enregistrement attend 5 s de cadence stable (la cadence est déjà suivie pendant le délai) ou démarre aussitôt.

## 8. Caméra, calibration et multi-vues

- `CameraSetup`, enregistré avec chaque capture : appareil, résolution, fps, focale ou champ de vision, coefficients de distorsion (profil connu, ou calibration avec une mire ChArUco), distance et hauteur approximatives.
- **Correction de la distorsion appliquée aux points**, pas aux images (c'est moins coûteux).
- **Échelle px → mm** : un objet de longueur connue **dans le plan du vélo**. Si l'objet de calibration est dans un autre plan, on corrige avec la distance mesurée.
- **Multi-vues, séquentielles ou simultanées** (D13) : une session contient plusieurs captures (gauche, droite, face, arrière). En mode simultané, les flux sont **synchronisés par la phase du coup de pédale**, en alignant les signaux de cheville par corrélation croisée. Cela évite de synchroniser les horloges, et le décalage est enregistré dans la capture.

## 9. Données

```mermaid
erDiagram
  BIKE ||--o{ SESSION : "analyses faites avec ce vélo"
  SESSION ||--o| ADJUSTMENT : "réglages modifiés depuis l'analyse précédente du vélo"
  SESSION ||--o{ CAPTURE : "vue gauche, droite, face, arrière"
  CAPTURE ||--o| VIDEO : "fichier + sha256 (gardé par défaut, supprimable)"
  CAPTURE ||--o| PLAYBACK : "copie de lecture (une VIDEO WebM)"
  CAPTURE ||--|| CAMERA_SETUP : utilise
  CAPTURE ||--o{ KEYPOINT_TRACK : "une piste par (modèle, précision, réglages)"
  KEYPOINT_TRACK ||--o{ ANALYSIS : "analysée par"
  ANALYSIS ||--o{ RECOMMENDATION : propose
```

- Le cycliste est implicite (un seul profil local en v1).
- Une `SESSION` est ce que l'interface appelle une **analyse** (#41) : les vues filmées ensemble, rattachées à un vélo ou à aucun. Elle porte un titre facultatif (vide : l'interface affiche « Analyse aaaa-mm-jj hh:mm » à l'heure locale), son vélo et un instantané des réglages (hauteur de selle, recul, entretoises, potence…), repris de l'analyse précédente du vélo à sa création puis modifiable. Pas de positions ni de révisions : un autre montage (prolongateurs, bas du cintre) est une autre analyse, avec son titre et son profil de fit. Une analyse peut être rattachée à un vélo, déplacée ou détachée après coup ; supprimer un vélo garde ses analyses, sans vélo.
- **Avant/après** : chaque analyse est comparée à l'analyse précédente du même vélo qui a filmé le même côté avec le même profil de fit (un autre profil, c'est une autre posture). Un `ADJUSTMENT` est la différence de réglages entre les deux ; comme les réglages sont repris d'une analyse à l'autre, un `ADJUSTMENT` vide veut dire « aucun changement noté », pas « aucun changement fait ». L'ordre est celui de la fin de l'analyse, pas celui du tournage : une vidéo ancienne importée tard se place mal.
- **Reproductibilité** : une piste de points est **immuable** et identifiée par (capture, sha256 du modèle, accélérateur, précision, paramètres de prétraitement). Une analyse référence la piste qu'elle a utilisée, ainsi que la version de l'algorithme et du profil.
- **Vidéos gardées par défaut** et supprimables (D10), avec un indicateur d'espace disque.
- **Copie de lecture** (#42) : chaque capture dont la vidéo est gardée a une copie WebM VP8, redressée et mise à niveau comme les points, à la taille de la piste réduite (960 px de côté au plus). Une image de la copie par image source, à cadence constante ; la table `playbacks` garde l'horodatage source de chaque image : l'image k de la copie montre la ligne de la piste prise à `ts[k]`. L'interface ne lit que cette copie (repli sur la vidéo d'origine pour les captures plus anciennes, avec un bouton « Préparer la vidéo ») ; la vidéo d'origine reste la source des nouvelles analyses. Supprimer la vidéo supprime aussi sa copie. Le `CAMERA_SETUP` garde les quarts de tour et le roulis appliqués aux points (`turns`, `roll_deg`) ; pour les captures antérieures, ils sont retrouvés en détectant de nouveau les premières images et en les alignant sur la piste.
- Stockage : SQLite pour les métadonnées, pistes en **Parquet**, vidéos en fichiers. Migrations avec `PRAGMA user_version` et des scripts SQL, **sauvegarde automatique de la base avant chaque migration**. Chaque migration tourne dans sa propre transaction, clés étrangères désactivées, et `PRAGMA foreign_key_check` est vérifié avant la validation (la procédure documentée par SQLite pour reconstruire une table) : sinon, supprimer l'ancienne table `sessions` effacerait en cascade les captures et les questionnaires.

## 10. Interface (React + TypeScript)

- Vite, **React Router**, **TanStack Query** (données du moteur), **shadcn/ui** (Radix + Tailwind), **uPlot** pour les graphiques.
- Un dossier par fonctionnalité (`live`, `record`, `report`, `history`, `calibration`, `pairing`, `settings`) plus un dossier `shared/` (client API, canvas de superposition, composants). On ajoutera une gestion d'état globale et des règles de frontière si le besoin apparaît.
- **i18next dès le départ** : tous les textes passent par `t()`. Français d'abord, anglais ensuite.
- Tests : Vitest + Testing Library. Playwright plus tard, contre un moteur en mode « fausse caméra ».

## 11. Contrats et protocoles

```mermaid
flowchart LR
  rest[routes FastAPI] --> oas[openapi.json] --> tsrest[types REST<br/>openapi-typescript]
  ws[messages WebSocket<br/>union pydantic discriminée] --> js[JSON Schema<br/>TypeAdapter.json_schema] --> tsws[types WS]
  dc[messages data channel<br/>union pydantic discriminée] --> js2[JSON Schema] --> tsdc[types page caméra]
  tsrest --> desk[apps/desktop]
  tsws --> desk
  tsdc --> camapp[apps/phone-camera]
```

- **Les schémas pydantic sont la source unique** ; le reste est généré (`just gen-contracts`). FastAPI n'exporte pas les messages WebSocket, d'où l'export séparé avec `TypeAdapter`.
- **Enveloppe des messages** : `{ "v": 1, "type": "...", "ts": 0.0, "payload": {...} }`. Erreurs REST au format `application/problem+json`. Endpoints `/health` et `/version`.
- **Compatibilité** : le moteur accepte la version N et N-1 du protocole de la page caméra ; l'interface refuse un moteur d'une version majeure différente.
- **Sécurité de l'API locale** : écoute sur 127.0.0.1 uniquement ; secret de session transmis par l'IPC Tauri ; WebSockets authentifiés par sous-protocole ; vérification des en-têtes `Origin` et `Host` (protection contre le DNS rebinding) ; CORS limité aux origines Tauri ; CSP `connect-src http://127.0.0.1:*`.

## 12. Téléphone

```mermaid
sequenceDiagram
  participant UI as Interface PC
  participant E as Moteur
  participant R as Relais
  participant P as Page caméra

  UI->>E: POST /pairing
  E->>E: salle aléatoire + clé (expire en 5 min)
  E->>R: s'abonne à la salle, sur 4 relais publics
  E-->>UI: https://a-d-l.github.io/OpenBikeFit/v1/camera/#room=…&key=…&relays=…
  P->>R: s'abonne (scan du QR) ; publie l'offre chiffrée avec la clé
  R->>E: offre
  E->>R: réponse chiffrée
  R->>P: réponse
  P-->>E: média WebRTC direct sur le réseau local
```

- **Sans compte ni serveur à nous** (D5 révisée) : la page caméra est statique sur GitHub Pages ; l'offre et la réponse passent par des **relais publics Nostr** (événements éphémères, que les relais transmettent sans les stocker), plusieurs à la fois pour qu'un relais en panne ne bloque pas le jumelage. Chaque jumelage tire une paire de clés Nostr jetable (signature BIP340) et une salle aléatoire : les relais ne peuvent pas relier deux séances.
- La clé du QR est **après le `#`** : elle n'est jamais envoyée à un serveur. Elle chiffre l'offre et la réponse (AES-256-GCM, la salle en données associées), ce qui empêche un relais de les lire ou de substituer l'empreinte DTLS. Un message qui ne s'ouvre pas avec la clé est ignoré ; **la première offre valide l'emporte** (un téléphone par code QR).
- Côté téléphone : `contentHint = "detail"` et `degradationPreference = "maintain-resolution"` (en cas de congestion, on perd des images plutôt que de la résolution) ; Wake Lock pour garder l'écran allumé ; avertissement si l'écran se verrouille (iOS coupe la caméra).
- Sans Internet, ou si WebRTC échoue (Wi-Fi invité, isolation entre appareils) : **enregistrer avec l'app caméra du téléphone, puis importer le fichier**. Envoyer le fichier enregistré par le data channel viendra plus tard (spike S4), car le SCTP d'aiortc est lent.
- Windows affichera une demande du pare-feu pour UDP au premier appairage ; l'interface l'explique.
- **Côté moteur** (`adapters/phone_link`) : aiortc tourne dans sa propre boucle asyncio ; les images passent au pipeline par une file de 2 qui jette la plus ancienne. Les horodatages RTP deviennent `ts_source`. Un message chiffré avec une autre clé est ignoré, sans négociation. La page et les relais ont des valeurs par défaut ; `OBF_CAMERA_PAGE_URL` et `OBF_PAIRING_RELAYS` (liste séparée par des virgules) les remplacent. Si aucun relais n'est joignable, l'état devient `failed` (`relay_unreachable`) et l'interface propose l'import de fichier. En mode simulé, un faux téléphone se connecte au bout de 1,5 s et filme le cycliste de synthèse.
- **Cadence avant résolution** (test réel du 2026-12-20 : 1080p reçu à 3,7 images/s) : la page demande du 720p (le modèle travaille sur un recadrage de 256×192), garde la cadence en cas de congestion (`maintain-framerate`) et lève le plafond de débit ; la réponse du moteur fixe un débit minimal pour le réseau local (`x-google-min-bitrate`). Le PC et le téléphone affichent les images/s réellement reçues ; sous 20 images/s, l'analyse signale `low_frame_rate` et ne donne pas de conseil.
- **Orientation et niveau** : un téléphone tenu à l'horizontale avec la rotation verrouillée envoie une image tournée de 90°. L'étape commune la redresse d'après la posture (épaules au-dessus des chevilles, 5 images concordantes). La page envoie aussi la verticale de l'accéléromètre sur un canal de données WebRTC `sensors` (`{"up": [x, y], "angle": a}` dans les axes de l'image, `a` = angle de l'écran utilisé pour passer des axes du téléphone à ceux de l'image ; 2 fois par seconde, le canal ne retransmet pas) : elle donne le quart de tour d'emblée (la posture peut la contredire) et le **roulis** de la caméra, retiré des points. Sans ce roulis, un téléphone penché de 5° fausse l'angle du dos de 5°. Le roulis est gardé quand la posture contredit le quart de tour : il se mesure depuis l'axe le plus proche, donc une erreur d'un quart ou d'un demi-tour du vecteur ne le change pas. Un enregistrement transmet la verticale médiane à l'analyse de référence. iOS demande l'autorisation au toucher de « Démarrer la caméra ». Les images suivent l'orientation de l'écran parce que le moteur ne négocie pas l'extension RTP `urn:3gpp:video-orientation` : le navigateur tourne alors les images lui-même.
- **Visibilité de la verticale** (#46) : si l'autorisation est refusée ou le capteur absent, la page n'envoie rien et le dit sur le téléphone. Le moteur expose `motion` (`pending`, `ok`, `missing` 5 s après la connexion sans mesure) et `roll_deg` dans l'état du jumelage ; la carte du PC affiche le niveau mesuré, ou l'absence de mesure. Le journal du moteur note l'ouverture et la fermeture du canal, chaque changement de quart de tour (avec l'angle d'écran) et « phone vertical overruled by posture » quand la posture l'emporte, en direct comme dans l'analyse.
- **Le téléphone reste jumelé** tant que la liaison tient : arrêter le direct, enregistrer ou changer de page ne le déconnecte pas, et `POST /pairing` avec un téléphone connecté (ou en connexion) le garde (pour en jumeler un autre : `DELETE /pairing` d'abord ; l'interface demande confirmation et bloque la déconnexion pendant un enregistrement). Une perte vient du téléphone (`closed`, `phone_disconnected`), du réseau ou de la négociation (`failed`, `connection_failed`) ou de l'utilisateur (`closed`, sans erreur) ; le moteur journalise chaque transition. L'interface vérifie l'état toutes les 2 s tant qu'un téléphone est connecté et arrête le direct s'il est perdu. La page caméra tolère une coupure passagère (`disconnected`) et libère la caméra dès que la liaison est finie, pour qu'un nouveau scan la retrouve libre.
- **Aperçu fluide** : toutes les images capturées sont affichées, avec un retard qui suit la latence du modèle (0,15 à 1,2 s) et un squelette interpolé entre les images analysées. Affichage seulement : les mesures viennent des images analysées.

## 13. Matériel, accélération et distribution

**Un installateur par OS et architecture**, contenant : Python autonome (python-build-standalone), le moteur et ses dépendances installés depuis un **lockfile uv** (`apps/desktop/scripts/bundle_engine.py`), onnxruntime et un modèle par défaut. **Sous Windows, l'installateur embarque `onnxruntime-directml`** : il tourne sur tout GPU DirectX 12 (NVIDIA, AMD, Intel) et sur le CPU sans GPU, donc le GPU est utilisé sans rien installer ni configurer. Sur macOS, onnxruntime CPU inclut CoreML. Au premier lancement, le moteur détecte le matériel et **propose de télécharger le pack d'accélération** adapté. Le pack est un ensemble de wheels vérifiés par sha256 et installés dans un environnement superposé ; le moteur redémarre ensuite dessus.

| Matériel détecté | Pack proposé | Ordre des accélérateurs |
|---|---|---|
| GPU NVIDIA (Windows, Linux x64) | `nvidia` : onnxruntime-gpu + wheels `nvidia-*-cu12` (> 1 Go) | TensorRT (moteur compilé en cache) → CUDA → CPU |
| CPU ou iGPU Intel | `intel` : onnxruntime-openvino | OpenVINO GPU → OpenVINO CPU → CPU |
| Windows, GPU AMD ou Intel | `directml` | DirectML → CPU (DirectML est en maintenance : évaluer Windows ML) |
| macOS | aucun (inclus) | CoreML → CPU |
| Linux ARM64, autres | aucun | CPU |

- **Choix automatique** (`auto_providers`) : le direct prend CUDA si son pack est installé, sinon DirectML s'il y a un vrai GPU (les cartes d'affichage logicielles, « Microsoft Basic Display », Bureau à distance, sont écartées), sinon CoreML, sinon le CPU. Si l'accélérateur échoue à l'ouverture du modèle (pilote absent ou trop ancien), le moteur repasse sur le CPU et le note dans le journal.
- La **politique est une donnée** (table versionnée), testable sans GPU. Si plusieurs lignes correspondent (CPU Intel + GPU NVIDIA), la première dans l'ordre de la table l'emporte. Un réglage manuel est possible.
- **Précision** : le direct utilise l'accélérateur le plus rapide (FP16 permis). L'analyse qui produit les recommandations reste en **FP32**, sur le GPU ou sur le CPU (D12, révisée 2026-12, issue #47).
- **Analyse de référence sur GPU** (`reference_providers`) : même choix que le direct, restreint aux accélérateurs qui calculent en FP32 (CUDA, TF32 désactivé par défaut ; DirectML) **et** validés pour le modèle : un couple (accélérateur, modèle) n'entre dans `REFERENCE_VALIDATED` qu'avec un résultat réussi du banc `parity` commité dans `bench/results/` (un test le vérifie). TensorRT et CoreML en sont exclus, car ils peuvent calculer en FP16. Le banc compare, avec les processeurs du moteur, le GPU au CPU : détection identique sur ≥ 99,5 % des images, points ≤ 0,02 longueur de cuisse (99ᵉ centile), angles par image ≤ 0,3° (95ᵉ c.) et ≤ 1° (99ᵉ c.), métriques de l'analyse ≤ 0,3° ou 1 mm ; un seuil n'est jamais sous deux fois le bruit de fond du CPU (2 threads contre le nombre de threads de l'analyse). **Portée validée** : le seul matériel mesuré est celui où le banc a tourné (une GTX 970 sous DirectML, pilote noté dans le résultat). Un pilote AMD ou Intel n'est pas couvert ; une vérification au premier usage, par appareil, reste à faire.
- **Un seul accélérateur par piste** : le détecteur et le modèle de pose tournent toujours sur le même ; s'ils diffèrent à l'ouverture, tout repasse sur le CPU. Si le GPU échoue pendant une analyse (appareil retiré, pilote réinitialisé, mémoire insuffisante), l'analyse **reprend depuis la première image sur le CPU** : une piste ne mélange jamais deux accélérateurs, et sa provenance note celui qui l'a vraiment produite. Les analyses suivantes restent sur le CPU jusqu'au redémarrage du moteur, ou jusqu'à ce que l'utilisateur demande de réessayer le GPU (accueil).
- **Plantage du pilote** : un plantage natif du GPU peut tuer le moteur sans exception Python. Un fichier témoin (`accelerator-run.json`, dans le dossier de données) est écrit avant chaque passage de l'analyse sur le GPU et effacé à la fin ; retrouvé au démarrage, il met l'analyse sur le CPU, le note dans le journal et l'affiche à l'accueil, avec un bouton « Réessayer le GPU » (`GET /acceleration`, `POST /acceleration/retry`) ; il reste en place tant qu'on n'a pas réessayé.
- **Réglage** : `OBF_ACCELERATOR=auto` (défaut : GPU pour le direct et, s'il est validé, pour l'analyse), `live` (GPU pour le direct seulement) ou `cpu` (tout sur le CPU). Sur le CPU, l'analyse de référence prend tous les cœurs logiques moins deux (entre 2 et 8) ; le direct garde 2 threads.
- **Build** : CI GitHub Actions avec une matrice Windows x64, Linux x64/ARM64 et macOS ARM64/x64 ; installateurs `.msi`, `.AppImage`, `.deb` et `.dmg`. Sur macOS, l'app déclare `NSCameraUsageDescription` et le droit d'accès à la caméra. **v1 non signée** (D14).

## 14. Spikes à faire avant les fonctionnalités (M0)

| Spike | Question | Critère de sortie |
|---|---|---|
| S1 Empaquetage | Tauri v2 + Python autonome + onnxruntime CPU sur les 5 cibles ? | Installateur fonctionnel ; port annoncé et `/health` OK ; aucun processus orphelin après fermeture, plantage ou arrêt forcé ; demande d'accès à la caméra sur macOS ; taille notée ; disponibilité d'onnxruntime vérifiée pour macOS Intel et Linux ARM64 |
| S2 Pack NVIDIA | Téléchargement et superposition fonctionnent ? | Taille, durée de compilation TensorRT, cache réutilisé, CUDA utilisé pendant la compilation |
| S3 Lien téléphone | aiortc reçoit iOS Safari et Android Chrome ? | 1080p30 reçu ; latence au 95ᵉ centile < 200 ms ; CPU de décodage noté ; adresses mDNS résolues sur les 3 OS ; verrouillage d'écran documenté |
| S4 Transfert data channel | Envoyer 60 s de 1080p60 ? | ≥ 5 Mo/s avec reprise, sinon repli « importer le fichier » confirmé |
| S5 Pipeline et GIL | Threads suffisants ? | ≥ 15 fps sur le matériel « bas » avec aperçu + décodage téléphone, sinon passage au processus séparé |
| S6 Aperçu synchronisé | WebSocket binaire + canvas ? | Décalage squelette/image ≤ 1 image |
| S7 Modèles | Quel modèle pour la vue de profil sur vélo ? | 2 à 3 modèles sous licence permissive, 30 à 50 images annotées : erreur d'angle, tremblement, fps |

Si S7 échoue (précision insuffisante), la promesse principale est en jeu. Si S3 échoue, on revoit le lien téléphone.

## 15. Jalons

```mermaid
flowchart LR
  M0[M0 Spikes S1-S7] --> M1[M1 Squelette ambulant<br/>import vidéo → genou au point mort bas<br/>→ superposition → SQLite, installateurs]
  M1 --> M2[M2 Fiabilité<br/>coups de pédale, confiance,<br/>calibration, selle en mm]
  M2 --> M3[M3 Direct webcam]
  M3 --> M4[M4 Téléphone par QR]
  M4 --> M5[M5 Multi-vues, asymétrie,<br/>avant/après, export]
  M5 --> M6[M6 Packs d'accélération,<br/>mises à jour, anglais]
```

## 16. Algorithmes du domaine (spécification initiale)

- **Lissage** : Savitzky-Golay en mode enregistrement ; filtre One-Euro en direct (latence faible).
- **Coups de pédale** : pics de l'angle du genou avec une proéminence minimale et une période contrainte entre 40 et 140 rpm, calculée à partir de `ts_source`.
- **Point mort bas** : ajustement local (parabole sur les points autour du pic) pour retrouver le maximum entre deux images ; médiane sur au moins 10 coups de pédale.
- **Indice de confiance** : combinaison de la confiance des points, de la stabilité d'un coup de pédale à l'autre (écart-type), du nombre de coups de pédale et de la qualité du cadrage. **Pas de recommandation sous le seuil.**
- **Hauteur de selle en mm** : géométrie de la jambe (loi des cosinus), à partir des longueurs de cuisse et de tibia, et de l'échelle calibrée.
Chaque algorithme est versionné ; la version est enregistrée dans `ANALYSIS`.

## 17. Journal des décisions

| # | Décision | Statut |
|---|---|---|
| D1 | Moteur Python local (option B), ONNX Runtime | Prise |
| D2 | Interface React + TypeScript dans Tauri v2 | Prise |
| D3 | Le moteur possède toutes les sources vidéo | Prise |
| D4 | Aperçu par WebSocket binaire + canvas ; événements sur un canal séparé | Prise, à valider par S6 |
| D5 | Téléphone : WebRTC sur le réseau local ; page caméra sur GitHub Pages ; signalisation par relais publics Nostr, sans compte (remplace le relais Cloudflare) ; clé dans le fragment du QR ; repli import de fichier | Prise (révisée 2026-12), à valider par S3 |
| D6 | Un installateur par OS ; DirectML inclus dans celui de Windows (GPU sans configuration) ; packs téléchargés pour CUDA et OpenVINO | Prise (révisée 2026-12), à valider par S1-S2 |
| D7 | Python autonome + lockfile uv (pas PyInstaller) | Prise : installateur Windows de test construit par la CI |
| D8 | Architecture hexagonale légère ; ports seulement où il y a ≥ 2 implémentations | Prise |
| D9 | Contrats générés depuis pydantic (REST, WebSocket, data channel) | Prise |
| D10 | Vidéos gardées par défaut, supprimables | Prise |
| D11 | Direct = valeurs indicatives ; recommandations seulement depuis l'enregistrement | Prise |
| D12 | Analyse finale en FP32 de référence, sur un GPU validé par le banc `parity` (CUDA, DirectML) s'il y en a un, sinon sur le CPU | Prise (révisée 2026-12, #47) ; DirectML validé pour RTMPose-m sur une GTX 970 (`bench/results/parity__rtmpose-m-halpe26__dml.json`) |
| D13 | Multi-vues séquentielles et simultanées ; synchronisation par phase de pédalage | Prise |
| D14 | v1 non signée ; SignPath (Windows) et compte Apple plus tard | Prise |
| D15 | Cibles : Windows x64, Linux x64/ARM64, macOS ARM64/x64 | Prise, disponibilité d'onnxruntime à vérifier en S1 |
| D16 | Modèles choisis par banc d'essai ; AGPL et licences non commerciales refusées | Prise |
| D17 | Agent IA branché par un serveur MCP local (stdio), lancé par le client de l'agent ; seulement des chiffres, jamais de vidéo, d'image ni de chemin de fichier ([AGENT.md](AGENT.md)) | Prise |
| D18 | Pas de positions : les analyses se rattachent au vélo, titre modifiable, réglages par analyse ; avant/après avec l'analyse précédente du vélo, même côté et même profil (#41) | Prise |

## 18. Questions ouvertes

- Relais publics Nostr (D5) : surveiller qu'au moins deux relais par défaut restent ouverts aux événements éphémères ; mettre à jour la liste au besoin.
- Quand le projet signera-t-il le code (coût Apple de 99 $/an) ?
- Faut-il intégrer Windows ML à la place de DirectML pour le pack Windows (à évaluer pendant S2) ?
- **FFmpeg de PyAV (dépendance d'aiortc)** : les roues `av` publiées sur PyPI embarquent les binaires de libx264 et libx265, sous licence **GPL**. Sans effet pour le développement ni pour le code du projet (MIT), mais à trancher avant de livrer les installeurs (#29) : construire `av` contre un FFmpeg LGPL sans x264/x265 (le moteur ne fait que **décoder** : VP8 par libvpx, H.264 par le décodeur natif de FFmpeg), ou accepter ces binaires GPL dans le paquet.

## 19. Risques principaux

| Risque | Impact | Mitigation |
|---|---|---|
| Empaquetage sur 5 cibles (taille, antivirus, macOS Intel/ARM Linux) | Élevé | S1 en premier, avant toute fonctionnalité |
| Précision des modèles sur vélo (occlusions, jambe opposée) | Élevé | S7 avec vérité terrain ; indice de confiance obligatoire |
| Contention du GIL en direct avec le téléphone | Moyen | S5 ; repli vers un processus séparé déjà prévu |
| WebRTC bloqué sur certains réseaux | Moyen | Diagnostic clair, repli « importer le fichier » |
| Écarts de mesure entre accélérateurs | Moyen | FP32 pour les recommandations sur tout accélérateur ; GPU admis pour l'analyse seulement avec un résultat `parity` réussi par (accélérateur, modèle) ; pilotes non mesurés (AMD, Intel) non couverts |
| Dérive des versions entre la page caméra, le moteur et l'interface | Moyen | URL versionnée dans le QR, politique N/N-1 |

## 20. Qualité et CI

- Python : ruff, pyright strict, pytest (+ hypothesis), import-linter, tests de référence du domaine en JSON.
- TypeScript : ESLint, dependency-cruiser (interface), tsc strict, Vitest.
- Rust : clippy, rustfmt.
- Banc d'essai lancé localement à la demande ; il passera dans la CI quand les vidéos de référence pourront être hébergées.
