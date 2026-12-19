# Recherche : marché, communauté et différenciation

*Compilé en décembre 2026 à partir de forums (TrainerRoad), de tests publiés (Cycling Weekly, Triathlete, road.cc) et de GitHub. Les citations sont paraphrasées.*

## 1. Ce qui existe

### Open source (GitHub)

Une dizaine de projets, surtout des scripts ou des projets étudiants. Aucun n'est une app grand public maintenue. Licences et activité à vérifier projet par projet.

| Projet | Techno | Notes |
|---|---|---|
| [philippwirtz/BikeFit](https://github.com/philippwirtz/BikeFit) | MediaPipe, RTMPose, YOLO | Le plus sérieux : vues de face et de dos, script de répétabilité, comparaison Bland-Altman avec capture de mouvement |
| [Bartosz-Wiacek/bike-fit](https://github.com/Bartosz-Wiacek/bike-fit) | Next.js + FastAPI + MediaPipe | Web app, vidéo de profil, règles déterministes |
| [zpowrozek/bike_fit_analyzer](https://github.com/zpowrozek/bike_fit_analyzer) | YOLO11 pose | Angles au bas du coup de pédale, note vert/orange/rouge |
| [doniwirawan/bike-fit-analyzer](https://github.com/doniwirawan/bike-fit-analyzer) | YOLO11 pose, ffmpeg | CLI, vidéo de profil |
| [guzlz/ai-bike-fit](https://github.com/guzlz/ai-bike-fit) | YOLO11 pose (MIT) | Annotation des images |
| [pgeedh/NintAi](https://github.com/pgeedh/NintAi-The-AI-Powered-Bike-Fit-Studio) | MediaPipe + Gemini | Rapport rédigé par IA, dépend d'une API payante |
| [YD1RUH/BikeFit](https://github.com/YD1RUH/BikeFit) | MediaPipe, DearPyGui | App de bureau, vidéo ou webcam (README en indonésien) |
| [williamsaether/BikeFit](https://github.com/williamsaether/BikeFit) | TensorFlow, OpenCV | Web app, temps réel prévu |
| [andrewkorotkoW/bike_fit](https://github.com/andrewkorotkoW/bike_fit) | Streamlit | Photo et vidéo (en russe) |
| [DylanKite/computer-vision-bike-fit](https://github.com/DylanKite/computer-vision-bike-fit) | OpenCV (GPL-3.0) | Suivi par marqueurs de couleur, ancien |
| [AndreaBe99/computer-vision-project](https://github.com/AndreaBe99/computer-vision-project) | Flask + MediaPipe | Module bike fitting d'un projet universitaire |

Pistes académiques : une thèse tchèque sur une web app de réglage ergonomique avec RTMPose dans le navigateur (TensorFlow.js), sans dépôt public trouvé.

### Commercial / fermé

- **MyVeloFit** : web app, de gratuit (très basique) à environ 35 $ par fit ou 75 $/an.
- **Bike Fast Fit** (iOS, Double Dog Studios) : versions EZ et Elite, suivi sans marqueurs.
- **MyBikeFitting** : gratuit, dans le navigateur, sur l'appareil.
- **BikeFit IA**, **RoadFitter** (iOS, en direct), **Bike Fit Pro**.

## 2. Ce que dit la communauté

### Plaintes

- **Recommandations instables** : un utilisateur de MyVeloFit s'est vu conseiller un reach plus long de 10 mm, puis 20 mm, puis encore 20 mm. Un autre voyait la selle monter à chaque essai et a abandonné.
- **Très sensible au placement de la caméra** : un utilisateur a dû utiliser un niveau laser et marquer le trépied au sol pour obtenir des résultats cohérents.
- **Déformation de l'objectif et angle de vue** : principales sources d'erreur. Les angles du poste de pilotage (dos, bras) sont plus difficiles que la hauteur de selle.
- **Conseils vagues** : pas de fourchette en mm pour la selle ou le cintre, liens d'information génériques.
- **Une seule vue, un seul côté** : asymétrie gauche/droite manquée (un fitter humain l'avait détectée), pas de vue arrière, rien sur les cales, impossible de juger la largeur du cintre ou la position des cocottes.
- **Une position à la fois** : un triathlète doit faire deux analyses (prolongateurs et cintre de base).
- **Paywall** : résultats floutés dans la version gratuite de MyVeloFit ; aucun réglage précis dans la version gratuite de BikeFit IA.
- **Ergonomie** : fonctions cachées derrière de petites icônes ; résultats visibles seulement sur l'appareil d'origine et difficiles à retrouver.
- **Processus fastidieux** : cycles filmer, envoyer, ajuster ; il faut beaucoup d'espace ; déroutant pour un débutant.
- **Prix** : 75 $/an jugé cher pour ce qui est offert.

### Souhaits

- Des fourchettes **en mm** pour la selle et le cintre.
- Vues **de face et de dos**, **les deux côtés**, détection d'**asymétrie**.
- Analyse des **pieds et des cales**.
- **Plusieurs positions** par vélo (aéro et cintre de base) dans une même analyse.
- Pouvoir **refaire un fit souvent** (tous les deux mois) sans payer environ 200 $ à chaque fois.
- Consulter les résultats **sur ordinateur aussi**.
- Plus de **types de vélos** et de styles (aéro ou confort).
- Explications de ce qui est **bon ou mauvais**, même en version gratuite.
- Ajustement **en temps réel**, voire cartographie de pression.

### Ce qui plaît

- **Beaucoup moins cher** qu'un fit pro, et plusieurs vélos couverts par un seul abonnement.
- **Résultats proches des fits pro** : à quelques mm d'un fit Frame Finder ; proches d'un fit Retul ; presque identiques à un fitter humain dans le test de Cycling Weekly.
- **Idéal pour les bricoleurs** qui ajustent par petites étapes et vérifient.
- **Explications pas à pas** du pourquoi de chaque mesure.
- **Rapidité** : résultats en 2 à 3 minutes.
- **Rapport** qui ressemble à celui d'un vrai fitter ; rapport PDF gratuit apprécié.
- **Gratuit et sur l'appareil** (MyBikeFitting), avec un guide basé sur les douleurs.
- Cas concret : douleur au genou réglée après avoir découvert une selle environ 2 cm trop basse.

## 3. Comment se démarquer

1. **La fiabilité comme argument n°1**
   - Indice de confiance affiché (visibilité des articulations, nombre de coups de pédale, écart-type d'un coup à l'autre).
   - Assistant de cadrage : niveau, distance, alerte grand-angle, repère pour replacer la caméra au même endroit.
   - Pas de recommandation si la mesure n'est pas stable ; conseils par petits paliers (3 à 5 mm), puis on refilme.
   - Validation publique : tests de répétabilité et comparaison avec des fits pro, comme philippwirtz/BikeFit.
2. **Des mm, pas seulement des angles** : calibration avec un objet connu (jante 700c ≈ 622 mm, ruban sur le cadre), conversion de l'angle du genou en hauteur de selle par la géométrie de la jambe.
3. **Multi-vues et asymétrie** : gauche, droite et face (suivi du genou) ; puis cales et pieds. Aucun outil gratuit ne le fait bien.
4. **Mode en direct et historique avant/après** : ajuster sur le home-trainer et voir l'effet aussitôt ; historique par vélo et par position, avec les écarts.
5. **Plusieurs positions par vélo** : cocottes, bas du cintre, prolongateurs.
6. **Gratuit, sans compte, privé** : traitement dans le navigateur, aucune vidéo envoyée ; export JSON/PDF à partager avec un fitter ou un physio.
7. **Fourchettes ouvertes et sourcées** : profils route endurance/performance, CLM/triathlon, VTT/gravel ; modifiables, avec contributions de la communauté et des fitters.
8. **Plus tard**
   - Import de la géométrie du cadre (stack/reach) pour traduire les conseils en potence et entretoises.
   - Guide basé sur les douleurs (genou avant ou arrière, lombaires, nuque, mains).
   - Lien avec les données d'entraînement (puissance, cadence) ou un journal de confort.

## 4. Périmètre de MVP envisagé

- Web app statique (sans serveur), MediaPipe Pose dans le navigateur.
- Vidéo de profil importée **et** caméra en direct.
- Mesures : genou en bas (extension) et en haut du coup de pédale, hanche, dos, coude, épaule, amplitude de cheville, cadence.
- Détection automatique du côté filmé ; indice de confiance.
- Calibration en mm, recommandation de hauteur de selle chiffrée.
- Historique local avant/après, export JSON et impression PDF.

## Sources

- [Triathlete – AI bike fit apps review](https://www.triathlete.com/gear/tech-wearables/ai-bike-fit-apps-review-for-triathletes/?scope=anon)
- [Triathlete – MyVeloFit review](https://www.triathlete.com/gear/bike/my-velo-fit-review/?scope=anon)
- [Cycling Weekly – IA vs fit en boutique](https://www.cyclingweekly.com/fitness/bike-fit/is-ai-tech-good-enough-for-bike-fitting-i-had-both-an-ai-and-an-in-person-bike-fit-at-my-local-shop-heres-how-they-differed)
- [TrainerRoad – Opinions on MyVeloFit](https://trainerroad.com/forum/t/opinions-on-myvelofit/100943)
- [TrainerRoad – Bike fit apps to recommend](https://www.trainerroad.com/forum/t/bike-fit-apps-to-recommend/83251)
- [TrainerRoad – Bike fit using apps?](https://www.trainerroad.com/forum/t/bike-fit-using-apps/84689)
- [TrainerRoad – MyVeloFit, Online AI Powered Bike Fit](https://www.trainerroad.com/forum/t/myvelofit-online-ai-powered-bike-fit/57283)
- [dev.to – I had knee pain for months cycling, so I built a free AI bike fitting tool](https://dev.to/elouan_/i-had-knee-pain-for-months-cycling-so-i-built-a-free-ai-bike-fitting-tool-586h)
- [road.cc](https://road.cc/?p=86306)
- [JOIN – Best bike fit app](https://join.cc/cycling-tips/best-bike-fit-app)
- [Anders Torger – Do-It-Yourself Bike Fit](https://ludd.ltu.se/~torger/bikefit)
