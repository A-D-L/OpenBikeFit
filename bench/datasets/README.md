# Données du banc d'essai

Les médias (vidéos, images, poids) vont dans `bench/data/`, **ignoré par git**. Ici, on ne versionne que les **fiches** : d'où vient chaque fichier, sous quelle licence, et son empreinte sha256 pour vérifier qu'on mesure bien la même chose.

Règles :
- Téléchargement seulement depuis la source officielle, après accord du responsable du projet.
- Vérifier sha256, taille et type réel (en-tête du fichier) ; ne jamais exécuter un fichier téléchargé.
- Aucune vidéo où une personne est identifiable n'est publiée. Un jeu de données construit par nous reste privé tant que le consentement et la licence ne sont pas réglés.

## Sources retenues

| Id | Source | Contenu | Licence | Usage dans S7 |
| --- | --- | --- | --- | --- |
| `zenodo-cycling-pose` | [Vella & Guillaumier, Zenodo 20800829](https://zenodo.org/records/20800829), DOI 10.5281/zenodo.20800829 | 480 images annotées (14 points, CVAT XML) tirées de 20 vidéos r/bikefit, 24 images sur 2 tours de pédale, visages anonymisés | CC BY 4.0 | Justesse : erreur d'angle et de position contre annotation manuelle |
| `own-trainer` | Nos enregistrements sur home-trainer | Vidéos de profil, ≥ 30 s, 30 et 60 fps | Privé, non publié | Stabilité, répétabilité, robustesse |
| `mixkit-50984`, `mixkit-50961` | Mixkit | Vélo d'appartement, 10-12 s, 1080p, 24 fps | Mixkit Free License | Stabilité, complément (pas un home-trainer) |

Limites connues :
- Aucun jeu de données public trouvé avec capture de mouvement sur vélo de profil.
- Le point « pied » du jeu Zenodo ne distingue ni talon ni pointe : l'angle de cheville n'y est pas évaluable.
