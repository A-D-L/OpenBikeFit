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

## Données utilisées

- *Cycling Pose Estimation Dataset*, M. Vella et K. Guillaumier, Université de Malte, 2026, DOI [10.5281/zenodo.20800829](https://doi.org/10.5281/zenodo.20800829), CC BY 4.0. Les fichiers de `results/` contiennent des angles et des erreurs calculés à partir de ses annotations, aucune image.
