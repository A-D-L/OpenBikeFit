# Banc d'essai des modèles de pose (spike S7)

Mesure la justesse, la stabilité et la vitesse des modèles de pose sur des cyclistes de profil. Protocole et résultats : [docs/spikes/S7-modeles-de-pose.md](../docs/spikes/S7-modeles-de-pose.md).

Le paquet est autonome pour le spike ; le code du domaine (angles, coups de pédale) passera dans `engine` à M1.

## Installer

Deux environnements, car les variantes d'onnxruntime ne s'installent pas ensemble :

```powershell
cd bench
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[mediapipe,dev]"
python -m venv .venv-dml
.venv-dml\Scripts\python -m pip install numpy scipy opencv-python-headless onnxruntime-directml psutil
.venv-dml\Scripts\python -m pip install --no-deps -e .
```

## Télécharger les données

Hôtes autorisés seulement (OpenMMLab, Hugging Face, Google Storage, Zenodo), HTTPS, archives extraites sans chemin dangereux, empreintes sha256 consignées dans `datasets/downloads.json`. Tout va dans `bench/data/`, ignoré par git.

```powershell
.venv\Scripts\python -m openbikefit_bench.fetch models
```

```powershell
.venv\Scripts\python -m openbikefit_bench.fetch zenodo
```

## Lancer

```powershell
.venv\Scripts\python -m pytest
```

```powershell
.venv\Scripts\python -m openbikefit_bench.zenodo --model rtmpose-m-halpe26 --perturb
```

```powershell
.venv\Scripts\python -m openbikefit_bench.zenodo --model rtmpose-m-halpe26 --limit 120 --speed
```

```powershell
.venv-dml\Scripts\python -m openbikefit_bench.zenodo --model rtmpose-m-halpe26 --device dml --limit 120 --speed
```

```powershell
.venv\Scripts\python -m openbikefit_bench.report
```

Sur une vidéo continue (tremblement, coups de pédale) :

```powershell
.venv\Scripts\python -m openbikefit_bench.cli run --video bench\data\videos\own\clip.mp4 --model rtmpose-m-halpe26
```

- CPU limité à 2 threads, processus en priorité basse.
- Une mesure GPU (`--device dml` ou `cuda`) est refusée tant que Zwift est ouvert.
- Modèles disponibles : `models/manifest.json` (licence, URL, empreinte de chaque modèle).

## Parité GPU/CPU de l'analyse de référence (issue #47)

L'analyse qui produit les recommandations ne passe sur un GPU que pour un couple (accélérateur, modèle) mesuré par ce banc, avec un résultat réussi commité dans `results/`. Le banc fait tourner **les processeurs du moteur** (`engine/src`) sur les images publiques Zenodo, en FP32, le détecteur sur chaque image :

- le CPU avec 2 threads (référence), puis avec le nombre de threads de l'analyse : leur écart est le **bruit de fond** du CPU ;
- le GPU, deux fois (déterminisme).

Il compare la détection du cycliste, les points (en fraction de la longueur de cuisse, seulement ceux de confiance ≥ 0,5 des deux côtés) et les angles image par image (genou, hanche, dos, coude, cheville). Seuils : détection identique sur ≥ 99,5 % des images, points ≤ 0,02 cuisse au 99ᵉ centile, angles ≤ 0,3° au 95ᵉ centile et ≤ 1° au 99ᵉ ; un seuil n'est jamais sous deux fois le bruit de fond du CPU. Le résultat donne aussi les temps par étape (décodage, détecteur, modèle de pose, pré- et post-traitement), l'accélération obtenue et la mémoire vidéo utilisée.

**Zwift fermé**, depuis la racine du dépôt, dans PowerShell (environ 10 minutes) :

```powershell
$env:PYTHONPATH = "engine\src"; bench\.venv-dml\Scripts\python -m openbikefit_bench.parity --device dml
```

- Il écrit `bench/results/parity__rtmpose-m-halpe26__dml.json` et affiche « ÉQUIVALENT » ou « ÉCART TROP GRAND ».
- S'il est équivalent : commiter ce fichier et ajouter `(DIRECTML, "rtmpose-m-halpe26")` à `REFERENCE_VALIDATED` dans `engine/src/openbikefit/adapters/inference/providers.py` ; un test refuse tout couple sans résultat réussi.
- Avec `--video <votre vidéo>`, il compare aussi l'analyse complète (métriques et conseils). La vidéo reste sur l'ordinateur ; le résultat (`…__video.json`) ne garde que son empreinte, pas son nom.
- Ce résultat vaut pour ce GPU, ce pilote et cette version d'onnxruntime-directml (1.24.4, celle de l'installateur) : il ne dit rien des pilotes AMD ou Intel.

## Vitesse de l'analyse (issue #64)

Compare les façons de placer le recadrage (détecteur à chaque image, suivi, boîte fixe, boîte interpolée) et les réglages de l'encodeur de la vidéo à rejouer, sur les images Zenodo :

```powershell
.venv\Scripts\python -m openbikefit_bench.speedup --out bench\results\speedup__rtmpose-m-halpe26__cpu.json
```

Les écarts d'angle ne dépendent pas de la machine ; les temps, si. Le résultat commité vient d'un CPU 4 cœurs de GitHub.

## Données utilisées

- *Cycling Pose Estimation Dataset*, M. Vella et K. Guillaumier, Université de Malte, 2026, DOI [10.5281/zenodo.20800829](https://doi.org/10.5281/zenodo.20800829), CC BY 4.0. Les fichiers de `results/` contiennent des angles et des erreurs calculés à partir de ses annotations, aucune image.
