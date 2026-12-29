# Design de l'interface

Référence visuelle de l'application de bureau (Tauri + React). Ces fichiers sont des **maquettes**, pas du code de production : ils servent de cible pour `apps/desktop`.

## Où les voir

| Quoi | Version interactive | Source dans le dépôt |
| --- | --- | --- |
| Thème visuel (couleurs, typographie, espacements, charte) | [Système de design](https://claude.ai/artifact/888sBsXLRs6exwVV8GNAtZ) | [theme/](theme/) |
| Maquettes des écrans (prototype cliquable) | [Maquettes de l'interface](https://claude.ai/artifact/6Kb1eB5cm1f36UXSyeyHcB) | [maquettes/](maquettes/) |

Les liens claude.ai sont privés tant qu'ils ne sont pas partagés. Les fichiers `.dc.html` utilisent un petit format de gabarit (`{{valeur}}`, `<sc-for>`, `<sc-if>`, `<dc-import>`) et ne s'ouvrent pas seuls dans un navigateur ; ils restent lisibles comme HTML et servent de référence pour la structure, les textes et les styles.

## Thème

- [theme/tokens.json](theme/tokens.json) : jetons de design, thème sombre (défaut) et clair. À convertir en variables CSS + config Tailwind / shadcn/ui au début de `apps/desktop`.
- [theme/CHARTE.md](theme/CHARTE.md) : principes, voix, règles de couleur, superposition vidéo, accessibilité.

En bref : fond graphite `#0F1215`, un seul accent fort lime `#C8F03C`, squelette cyan `#3DD6F5`, états ok / attention / problème toujours doublés d'un texte ou d'un symbole. Inter pour le texte, JetBrains Mono pour les chiffres.

## Écrans

| # | Écran | Fichier |
| --- | --- | --- |
| 1 | Accueil | [Main.dc.html](maquettes/Main.dc.html) |
| 2 | Nouvelle session – cadrage | [Session.dc.html](maquettes/Session.dc.html) |
| 3 | Appairer le téléphone (QR) | [Pairing.dc.html](maquettes/Pairing.dc.html) |
| 4 | En direct : téléphone à jumeler | [Live.dc.html](maquettes/Live.dc.html) |
| 4 b | En direct : téléphone connecté | [LiveConnected.dc.html](maquettes/LiveConnected.dc.html) |
| 5 | Rapport d'analyse | [Report.dc.html](maquettes/Report.dc.html) |
| 6 | Historique avant / après | [History.dc.html](maquettes/History.dc.html) |
| 7 | Réglages et matériel | [Settings.dc.html](maquettes/Settings.dc.html) |
| 8 | Calibration | [Calibration.dc.html](maquettes/Calibration.dc.html) |
| 9 | Enregistrement et analyse | [Recording.dc.html](maquettes/Recording.dc.html) |
| 10 | Rapport – fiabilité insuffisante | [ReportLow.dc.html](maquettes/ReportLow.dc.html) |
| 11 | Asymétrie gauche / droite | [Asymmetry.dc.html](maquettes/Asymmetry.dc.html) |
| 12 | Noter le réglage | [Adjust.dc.html](maquettes/Adjust.dc.html) |
| 13 | Mode vélo (lisible à 3 m) | [BikeMode.dc.html](maquettes/BikeMode.dc.html) |
| 14 | Premier lancement | [FirstRun.dc.html](maquettes/FirstRun.dc.html) |
| 15 | États d'erreur | [Errors.dc.html](maquettes/Errors.dc.html) |
| 16 | Profils de fit | [Profiles.dc.html](maquettes/Profiles.dc.html) |
| – | Composant : barre latérale | [Sidebar.dc.html](maquettes/Sidebar.dc.html) |
| – | Composant : scène vidéo + squelette | [VideoStage.dc.html](maquettes/VideoStage.dc.html) |

Parcours principal : premier lancement → cadrage → calibration → direct (ou mode vélo) → enregistrement → rapport (ou rapport à fiabilité insuffisante) → noter le réglage → refilmer → historique avant / après.

## Règles tirées des maquettes

- Les tailles sont en `rem` et la taille de base suit la largeur de la fenêtre ; les pages s'adaptent à la place qu'elles reçoivent (requêtes de conteneur), pas à la fenêtre.
- En direct et en plein écran, réglages, vidéo, courbe et mesures sont visibles ensemble, sans défiler.
- Le direct affiche des valeurs **indicatives** ; les recommandations en mm viennent seulement du rapport de référence (ARCHITECTURE.md, D11).
- Sous le seuil de fiabilité (70 % dans les maquettes, à calibrer), **pas de recommandation** : causes et correction à la place.
- Toute recommandation en mm affiche sa plage (ex. « environ 10 mm, 5 à 15 mm »).
- Un écart avant / après ou gauche / droite est comparé à la dispersion de la mesure avant d'être signalé.
- Cibles tactiles ≥ 44 px, ordre de tabulation = ordre visuel, état jamais signalé par la couleur seule.

## À faire

- Écran « Vélos » (description du vélo, étape 1 de la session) : liens morts dans la barre latérale et l'accueil.
- Page caméra du téléphone (`apps/phone-camera`).
- Thème clair : jetons définis, écrans non maquettés.
- Toutes les valeurs affichées (angles, plages cibles, seuils) sont des exemples ; les vraies plages viennent des profils de fit.
