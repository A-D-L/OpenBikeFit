# CLAUDE.md – OpenBikeFit

Guide de développement pour Claude et les contributeurs. Version 0.1, à ajuster au fil du projet.

## Le projet en bref

Bike fitting open source (MIT) à partir de vidéo. Les choix qui comptent, tirés de [docs/RECHERCHE.md](docs/RECHERCHE.md) :
**fiabilité mesurée d'abord**, conseils en **mm**, **multi-vues / asymétrie**, **mode en direct + suivi avant/après**, **gratuit et privé** (la vidéo reste sur les machines de l'utilisateur).

## Décisions d'architecture (prises)

- **Moteur local en Python (« option B »)** : un programme sur le PC fait la capture, l'inférence et l'analyse. Pas de serveur cloud pour l'inférence.
- **Inférence avec ONNX Runtime**, environnement d'exécution choisi selon le matériel détecté (TensorRT > CUDA pour NVIDIA, OpenVINO pour Intel, DirectML pour AMD/Intel sous Windows, CoreML sur Apple, CPU en dernier recours).
- **Interface web** servie par le moteur local (`localhost`) ; le framework UI n'est pas encore choisi.
- **Le cellulaire comme caméra** : appairage par code QR, flux WebRTC sur le réseau local ; seule la mise en relation passe par Internet.
- **Modèles de pose choisis par banc d'essai** (latence + précision sur nos angles), pas par popularité.

## Décisions ouvertes (ne pas trancher sans l'utilisateur)

- Framework UI (React, Svelte, NiceGUI…) et façon d'empaqueter l'application (PyInstaller, Tauri + Python en sidecar…).
- Service de mise en relation WebRTC (Cloudflare Worker, PeerJS…).
- Modèle(s) de pose retenu(s) : en attente des résultats du banc d'essai.

## Architecture du code : Clean Architecture / hexagonale

La dépendance va toujours vers l'intérieur : `adapters → application → domain`. Le domaine n'importe **jamais** OpenCV, onnxruntime, FastAPI ni rien d'I/O.

```
src/openbikefit/
  domain/        Entités et règles pures : Keypoints, JointAngles, PedalStroke, FitProfile, Recommendation.
                 Calculs biomécaniques (angles, détection des coups de pédale, conversion px → mm).
  application/   Cas d'usage (AnalyzeVideo, LiveSession, CalibrateScale, CompareSessions) et ports (interfaces).
  adapters/      Implémentations des ports : inference/ (onnxruntime + EPs), capture/ (OpenCV, WebRTC),
                 storage/ (SQLite/fichiers), api/ (FastAPI + WebSocket), hardware/ (détection du matériel).
  bootstrap.py   Composition root : le seul endroit qui assemble les implémentations concrètes.
bench/           Banc d'essai et évaluation des modèles (scripts, configs, notebooks, résultats JSON).
web/             Interface (à venir).
tests/           Miroir de src/ : unit/, integration/, golden/ (cas de référence en JSON).
models/          Poids téléchargés par script, jamais commités.
```

Ports principaux (Protocol Python) : `PoseEstimator`, `PersonDetector`, `FrameSource`, `SessionRepository`, `HardwareProbe`, `Clock`.

## Principes SOLID appliqués ici

- **S** : un module = une raison de changer. Le calcul d'angle ne sait pas d'où viennent les points.
- **O** : ajouter un modèle ou un environnement d'exécution = ajouter un adaptateur enregistré dans un registre, sans modifier le pipeline.
- **L** : tout `PoseEstimator` renvoie le même schéma de points (voir Conventions vision), quel que soit le modèle.
- **I** : petits ports ciblés plutôt qu'une grosse interface « Engine ».
- **D** : les cas d'usage reçoivent leurs dépendances par le constructeur ; aucun singleton global, aucune instanciation cachée.

## Style Python

- Python 3.12, gestion avec **uv** (`pyproject.toml`), options d'installation pour le matériel : `[nvidia]`, `[openvino]`, `[directml]`, `[cpu]`.
  Attention : `onnxruntime`, `onnxruntime-gpu`, `onnxruntime-openvino` et `onnxruntime-directml` **ne s'installent pas ensemble**.
- **ruff** (lint + format), **pyright en mode strict**, **pytest** (+ hypothesis pour les fonctions géométriques).
- Typage complet ; `numpy.typing.NDArray` avec le dtype ; `@dataclass(frozen=True, slots=True)` pour les valeurs du domaine.
- Fonctions courtes, noms explicites, pas de nombres magiques : les seuils vont dans des constantes nommées ou dans la config des profils.
- Erreurs : exceptions du domaine typées ; ne jamais avaler une exception en silence.
- Code, identifiants et commentaires en **anglais** ; docs utilisateur et README en **français** (version anglaise plus tard).
- Logs structurés (`logging`), pas de `print` hors scripts de bench.

## Conventions vision numérique

- Coordonnées des points en **pixels de l'image source**, origine en haut à gauche, y vers le bas. Les modèles qui produisent des coordonnées normalisées ou recadrées sont reconvertis dans l'adaptateur.
- Schéma interne unique de points (`Keypoint`: x, y, confidence), avec un mapping par modèle (COCO-17, Halpe-26, BlazePose-33, WholeBody-133). **Talon et pointe du pied sont nécessaires** à l'angle de cheville : un modèle qui ne les a pas est signalé comme tel.
- Angles en **degrés** dans le domaine, distances en **mm** après calibration (px avant), temps en **secondes** (float, horloge monotone).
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
