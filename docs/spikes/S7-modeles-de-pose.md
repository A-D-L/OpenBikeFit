# Spike S7 – Comparer les modèles de pose sur vue de profil à vélo

*Issue #7 · ARCHITECTURE.md §14, D16 · statut : première passe faite (CPU), GPU et vidéos continues à faire*

## Question

Quel modèle de pose, sous licence permissive, donne des angles **justes et stables** sur un cycliste filmé de profil sur home-trainer, à une vitesse acceptable sur CPU ?

## Contraintes

- Licences : MIT, BSD, Apache-2.0 pour le code **et** les poids. AGPL (Ultralytics) et non commercial (Sapiens) exclus.
- **CPU d'abord**, 2 threads onnxruntime, priorité basse. Le **GPU** (GTX 970, 4 Go, architecture Maxwell) est mesuré aussi, avec DirectML puis CUDA si la version d'onnxruntime le prend encore en charge ; TensorRT ne prend probablement plus cette carte. Le banc refuse de lancer une mesure GPU si Zwift est ouvert.
- Aucune vidéo identifiable n'est commitée ni publiée. Les vidéos restent dans `bench/data/` (ignoré par git) ; seules leurs **fiches** (source, licence, empreinte sha256, durée, fps) sont versionnées dans `bench/datasets/`.
- Téléchargements : seulement depuis la source officielle (site du jeu de données, Pexels, Pixabay, Wikimedia Commons, dépôt officiel des poids), après accord. Chaque fichier est vérifié par sha256 et son type réel (en-tête), et ouvert sans être exécuté.

## Modèles candidats

Liste à confirmer par la recherche de licences (fichier `models/manifest.json`).

| Modèle | Points | Talon / pointe | Type |
| --- | --- | --- | --- |
| RTMPose-m body7, Halpe-26 | 26 | oui | top-down (détecteur + pose) |
| RTMPose-m body7, COCO-17 | 17 | non | top-down |
| RTMO-m | 17 | non | une étape |
| MediaPipe Pose Landmarker (full, heavy) | 33 | oui | une étape + suivi |
| RTMW / DWPose (wholebody) | 133 | oui | top-down, plus lent |

Sans talon ni pointe, l'angle de cheville est impossible : c'est noté, pas pénalisé sur les autres angles.

## Données

1. **Avec vérité terrain** (si on en trouve sous licence compatible) : jeu de données public de cyclistes annotés ou mesurés par capture de mouvement.
2. **Notre jeu annoté** : 30 à 50 images extraites des vidéos ci-dessous, annotées à la main (hanche, genou, cheville, talon, pointe, épaule, coude, poignet du côté filmé). Deux passes d'annotation pour estimer l'erreur de l'annotateur.
3. **Vidéos sans vérité terrain** pour la stabilité : vidéos sous licence libre de personnes qui pédalent, de profil, idéalement ≥ 30 s et ≥ 30 fps.

## Mesures

### Justesse (avec vérité terrain ou annotations)
- Erreur absolue d'angle : genou au point mort bas, hanche fermée, dos / horizontale, coude, cheville.
- Erreur en pixels normalisée par la longueur du tibia (PCK@0,1 tibia) : en second.

### Stabilité (sans vérité terrain)
- **Tremblement** : résidu de l'angle du genou après lissage (Savitzky-Golay, fenêtre ≈ 1/6 de coup de pédale), écart-type en degrés. Même chose pour la position de la cheville, en % de la longueur du tibia.
- **Répétabilité d'un coup à l'autre** : écart-type de l'extension maximale du genou (point mort bas) et de la flexion minimale sur tous les coups de pédale détectés.
- **Taux de détection** : part des images où chaque point du côté filmé a une confiance ≥ 0,5.
- **Inversions gauche / droite** : images où la jambe du fond est prise pour celle du premier plan (saut brusque de la chaîne hanche-genou-cheville).
- **Robustesse** : même vidéo réduite (1080p → 720p → 480p), assombrie (−40 %), recompressée (JPEG qualité 40). Écart sur l'angle au point mort bas.
- **Accord entre modèles** : écart d'angle au point mort bas entre modèles, vidéo par vidéo.

### Vitesse (CPU, 2 threads)
- Latence prétraitement et post-traitement compris : 20 itérations d'échauffement, puis médiane, 95ᵉ centile, images par seconde soutenues.
- Empreinte du matériel et versions enregistrées avec chaque résultat (`bench/results/*.json`).

## Critère de sortie

Un modèle est retenu pour M1 s'il donne, sur les vidéos de référence :
- erreur du genou au point mort bas ≤ 3° (quand la vérité terrain existe) ;
- répétabilité d'un coup à l'autre ≤ 2° ;
- talon et pointe disponibles, ou un second modèle pour la cheville ;
- ≥ 10 images/s sur CPU 2 threads en mode direct (le mode enregistrement peut être plus lent).

## Résultats – première passe (19 décembre 2026)

**Données** : jeu Zenodo *Cycling Pose Estimation Dataset* (480 images de 20 vidéos r/bikefit, CC BY 4.0), côté filmé seulement, points visibles. Pas de vidéo continue ni d'enregistrement maison dans cette passe : le tremblement image par image n'est pas encore mesuré, il est remplacé par deux mesures de stabilité ci-dessous.
**Machine** : CPU 6 cœurs, onnxruntime 1.32 limité à 2 threads, priorité basse. GPU (GTX 970, DirectML) : **pas mesuré**, le banc a refusé de démarrer car Zwift était ouvert.
**Reproduire** : `bench/README.md`. Résultats bruts : `bench/results/`.

### Justesse

| Modèle | PCK@0,1 cuisse | Genou | Genou, biais retiré | Genou au PMB | Hanche | Dos | Coude | Cheville |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| RTMPose-m Halpe-26 | 88 % | 7,7° | **3,0°** | 8,4° (biais +8,2°) | 4,5° | 2,2° | 3,3° | 7,3° |
| RTMPose-x Halpe-26 | 88 % | 7,5° | **2,7°** | 8,6° (biais +8,3°) | 4,8° | 2,1° | 3,6° | 6,0° |
| RTMO-m | 89 % | 9,9° | 3,4° | 9,6° (biais +9,5°) | 6,3° | 2,2° | 4,4° | – |
| MediaPipe full | 66 % | 11,6° | 7,4° | 11,3° (biais +11,2°) | 6,5° | 8,1° | 8,6° | 19,9° |
| MediaPipe heavy | 75 % | 10,2° | 6,5° | 11,1° (biais +9,5°) | 7,8° | 8,2° | 8,1° | 18,0° |

Erreur absolue moyenne d'angle contre l'annotation. PMB = image la plus proche du point mort bas (images espacées d'environ 30° de manivelle). PCK@0,1 = part des points à moins de 10 % de la longueur de la cuisse.

**Biais systématique du genou (+7 à +10° pour tous les modèles)**. Il est le même pour tous les modèles, toutes les vidéos et toutes les flexions. En décomposant les écarts, les modèles placent le genou environ 3 % de cuisse plus en arrière que l'annotation, et la hanche environ 6 % plus en avant. Les annotateurs ont visé des repères de surface (avant du genou, arrière de la hanche) ; les modèles visent le centre articulaire. Ce n'est donc pas une erreur de modèle, mais une **différence de définition** qu'il faudra régler par rapport aux repères du bike fitting (grand trochanter, épicondyle latéral, malléole latérale), avec une capture de mouvement ou un goniomètre. Une fois ce décalage constant retiré, RTMPose atteint 2,7 à 3,0° sur le genou.

### Stabilité

| Modèle | Écart-type du genou sous perturbation (médiane / 90ᵉ centile) | Variation en trop d'un tour à l'autre : genou / hanche / dos | Genou non trouvé |
| --- | --- | --- | --- |
| RTMPose-m Halpe-26 | 0,6° / 1,1° | 0,2° / 0,2° / 0,4° | 0 % |
| RTMPose-x Halpe-26 | **0,4° / 0,8°** | 0,2° / 0,3° / 0,5° | 0 % |
| RTMO-m | 0,7° / 1,5° | 0,1° / 0,1° / 0,5° | 0 % |
| MediaPipe full | 2,0° / 4,8° | 2,4° / 2,1° / 3,7° | 1,2 % |
| MediaPipe heavy | 1,2° / 3,4° | 3,2° / 2,6° / 3,9° | 0,6 % |

- *Perturbation* : même image décalée de 3 %, réduite à 85 %, recompressée (JPEG 40) et assombrie (−40 %) ; écart-type de l'angle du genou sur les 5 versions. C'est l'équivalent, image par image, du tremblement.
- *D'un tour à l'autre* : l'image *i* et l'image *i* + 12 sont à la même position de manivelle. On compare la différence prédite à la différence annotée ; l'excès est la variation ajoutée par le modèle.

### Vitesse (CPU, 2 threads)

| Modèle | Pose seule | Avec détecteur YOLOX-m à chaque image | Estimé en vidéo (détecteur 1 image sur 15) |
| --- | --- | --- | --- |
| RTMPose-m Halpe-26 | 26 ms | 426 ms | ≈ 53 ms (≈ 19 img/s) |
| RTMPose-x Halpe-26 | 185 ms | 556 ms | ≈ 210 ms (≈ 5 img/s) |
| RTMO-m | 320 ms | (une étape) | 320 ms (3 img/s) |
| MediaPipe full | 43 ms | (inclus) | 43 ms (24 img/s) |
| MediaPipe heavy | 80 ms | (inclus) | 80 ms (13 img/s) |

Le détecteur YOLOX-m coûte environ 400 ms sur CPU : en direct, il faut un détecteur plus léger (YOLOX-tiny ou nano) ou le suivi de la boîte, déjà en place.

### Lecture

1. **RTMPose-m Halpe-26 est le meilleur compromis** : justesse égale à la version x à 0,3° près, stable, talon et pointe du pied, 26 ms de pose sur CPU. Candidat pour le direct **et** pour M1.
2. **RTMPose-x** est un peu plus stable (0,4° contre 0,6°) et meilleur à la cheville (6,0° contre 7,3°), mais 7 fois plus lent : candidat pour l'analyse de référence hors direct, à confirmer sur GPU.
3. **MediaPipe** est nettement derrière ici (PCK 66-75 %, sensibilité 2 à 3 fois plus forte, cheville à 18-20°), sur des vidéos amateurs souvent verticales et mal éclairées. C'est pourtant le seul modèle dont les poids sont explicitement sous Apache-2.0.
4. **RTMO** n'a ni talon ni pointe et reste lent sur CPU : écarté.

### D'où viennent les 3° restants

Écart moyen de l'angle du genou entre deux sources, décalage constant retiré (475 images communes) :

| Comparaison | Écart |
| --- | --- |
| RTMPose-m contre RTMPose-x | 1,7° |
| RTMPose contre RTMO | 2,4-2,5° |
| Chaque modèle contre l'annotation | 2,7-3,4° |
| Moyenne des 3 modèles RTM contre l'annotation | 2,7° |

La moyenne de trois modèles indépendants ne se rapproche pas de l'annotation : il y a un plancher qui vient du clic à la main. Déplacer le genou de 3 % de cuisse (environ 1,5 cm) change déjà l'angle d'environ 3°. **Ce jeu de données ne permet pas de mesurer mieux que 2 à 3°**, et entraîner un modèle dessus ne ferait qu'apprendre la convention de ses annotateurs. Pas d'entraînement maison pour l'instant.

### Ce que valent 3° pour un fit

- Géométrie (cuisse 42 cm, tibia 41 cm, genou à 145°) : 1° au point mort bas ≈ 2 mm de distance hanche-cheville, donc 3° ≈ 6-7 mm de selle, un peu moins en réalité car la cheville compense.
- Plage visée au point mort bas : environ 10° de large (25-35° de flexion en statique, 30-40° ou 33-43° en dynamique selon l'intensité).
- L'erreur aléatoire baisse avec la moyenne sur 20-30 coups de pédale (stabilité déjà à 0,4-0,6°) ; l'erreur **systématique** ne baisse pas : c'est elle qu'il faut corriger.

Ordres de grandeur trouvés dans la littérature (résumés et extraits seulement, pas les articles complets) :

| Méthode | Erreur typique sur le genou |
| --- | --- |
| Capture 3D de labo (référence) | < 1° |
| Retül (marqueurs actifs, 3D) | Corrélation modérée à très élevée avec le 3D de labo, 18 Hz |
| Vidéo 2D avec marqueurs (Kinovea, Dartfish) | Sous-estime le genou d'environ 2-3° par rapport au 3D (correction proposée : +2,2°) |
| Goniomètre en statique | Plusieurs degrés selon l'opérateur ; l'angle statique diffère d'environ 10° de l'angle en pédalant |
| Pose 2D sans marqueurs, en général | 3-12°, jusqu'à 22° pour OpenPose |

Sources : [PubMed 24499342](https://pubmed.ncbi.nlm.nih.gov/24499342/), [García-López et al.](https://core.ac.uk/download/235627529.pdf), [Waikato](https://researchcommons.waikato.ac.nz/handle/10289/12633), [Retül, UFMG](https://repositorio.ufmg.br/bitstream/1843/65097/2/Does%20the%20Ret%c3%bcl%20System%20provide%20reliable%20kinematics%20information%20for%20cycling%20analysis_.pdf), [Sports Engineering 2023](https://link.springer.com/article/10.1007/s11332-023-01075-7), [thèse RTMPose bike fit](https://theses.cz/id/e5vdij/dp_odevzdani.pdf?lang=sk), [Cycling Weekly](https://www.cyclingweekly.com/fitness/bike-fit/set-saddle-height-how-to-25379).

**Conclusion** : RTMPose est déjà au niveau d'un fit vidéo 2D fait par un professionnel, pas encore à celui de Retül. Conséquences pour le produit :

1. Corriger les erreurs systématiques par calibration (décalage de définition par articulation, caméra perpendiculaire, distorsion).
2. Afficher un indice de confiance avec chaque mesure.
3. Présenter les conseils en plages (« dans la plage, à 1-2° du bord ») plutôt qu'au degré près.
4. Prévoir un mode « pastilles » optionnel (repères osseux marqués) pour approcher la précision des systèmes à marqueurs.

### Vérité terrain prévue

Pastilles contrastées sur le grand trochanter, l'épicondyle latéral et la malléole latérale (plus talon et 5ᵉ métatarse), filmées de profil sur home-trainer, 60 s par réglage, deux réglages de selle à ±5 mm. La détection des pastilles par vision classique sert de référence (précision sous le degré). On en tire le décalage par articulation, l'erreur réelle de chaque modèle en vidéo continue et la sensibilité aux changements de selle. Affiner RTMPose-m seulement si l'erreur reste variable après correction du décalage.

### Critère de sortie

| Critère | État |
| --- | --- |
| Erreur du genou au PMB ≤ 3° | **Non tranché** : 2,7-3,0° une fois le décalage de définition retiré ; il faut une vérité terrain biomécanique pour fixer ce décalage |
| Répétabilité ≤ 2° | Atteint par RTMPose et RTMO (perturbation ≤ 1,5° au 90ᵉ centile, excès d'un tour à l'autre ≤ 0,5°) |
| Talon et pointe disponibles | RTMPose Halpe-26 et MediaPipe |
| ≥ 10 img/s sur CPU 2 threads | RTMPose-m avec suivi de boîte (≈ 19 img/s estimé), MediaPipe full et heavy |

### Limites et suite

- **GPU** : relancer `python -m openbikefit_bench.zenodo --device dml --speed` (environnement `.venv-dml`) quand Zwift est fermé.
- **Vidéo continue** : le tremblement réel et le comptage des coups de pédale ne sont pas mesurés ; il faut des vidéos de profil sur home-trainer de 30 s ou plus.
- **Vérité terrain biomécanique** : le décalage de +8° montre que « où est le genou » dépend de la convention. À régler avec une capture de mouvement, des marqueurs posés sur les repères osseux et filmés, ou un goniomètre.
- **Licence des données d'entraînement** de RTMPose (body7) : à trancher avant M1 si RTMPose est retenu.
- Détecteur plus léger à évaluer pour le direct.
