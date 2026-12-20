# Moteur OpenBikeFit (`openbikefit`)

Moteur Python local : sources vidéo, inférence de pose, cinématique du pédalage, analyse et API locale. Architecture : [docs/ARCHITECTURE.md](../docs/ARCHITECTURE.md).

```
src/openbikefit/
  domain/        Pur (numpy, scipy) : squelette, géométrie, caméra, cinématique, qualité, fit, analyse
  application/   Ports, étape de pipeline pure, exécuteur, cas d'usage
  adapters/      api/ (FastAPI), inference/ (ONNX), capture/ (OpenCV), storage/ (SQLite, Parquet)
  bootstrap.py   Seul endroit qui assemble les implémentations
  simulation.py  Cycliste synthétique pour les tests et le mode « fausse caméra »
tests/           unit/, integration/, golden/
```

## Lancer

Depuis la racine du dépôt :

```powershell
uv sync --all-packages
```

```powershell
uv run python -m openbikefit.engine --fake-camera
```

Le moteur écoute sur `127.0.0.1`, sur un port libre, et annonce `{"event": "ready", "port": …}` sur sa sortie standard. Le secret de session est lu dans la variable d'environnement `OBF_SESSION_SECRET` (transmise par la coquille Tauri) ; sans elle, un secret aléatoire est généré et affiché.

## Vérifier

```powershell
just check
```
