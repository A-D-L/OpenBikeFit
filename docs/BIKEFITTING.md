# Connaissances de bike fitting : écoles, symptômes, preuves

Synthèse de la littérature pour OpenBikeFit (décembre 2026). Elle sert de base aux **approches de fit** (profils) et au **conseil selon les symptômes** du moteur. Tout ce qui est ici est paraphrasé ; les références complètes sont à la fin.

Niveaux de preuve utilisés partout (dans ce document, le code et l'interface) :

| Code | Sens |
| --- | --- |
| **S** | Étude ou revue systématique avec des données sur le lien en question |
| **CR** | Revue clinique ou consensus d'experts publié dans une revue à comité de lecture |
| **PL** | Pratique de terrain : fitters, physiothérapeutes, presse cycliste. Le plus faible |

## 1. Ce que la littérature soutient vraiment

- **La hauteur de selle se règle mieux sur l'angle du genou mesuré en pédalant** (dynamique) que par une formule (S : Bini & Priego-Quesada 2022, revue systématique de 41 études). C'est exactement ce que mesure l'appli.
- **Statique et dynamique ne donnent pas le même angle.** En pédalant, on lit environ 5 à 8° de flexion de plus qu'au goniomètre à l'arrêt (S : Millour 2019, +8° ; Ferrer-Roca 2012). Les 25-35° de Holmes (statique) correspondent donc à environ 30-43° en dynamique.
- **Plages dynamiques au point mort bas** : environ **33-43° à faible intensité** et **30-40° à haute intensité** (S : Swart & Holliday 2019 ; Millour 2019). On tend le genou davantage quand l'effort monte (S : Holliday 2023). Il faut donc noter l'intensité de chaque enregistrement.
- **L'angle lu dépend des repères.** Trochanter, condyle et malléole au goniomètre, marqueurs Retül, ou centres articulaires d'un modèle de pose : le même genou peut varier de 2 à 10° (Zinn 2013 ; Fonda 2014 : la vidéo 2D sous-estime d'environ 2°). Nos plages devront être recalées sur notre modèle par le banc d'essai.
- **Petits changements, effets réels.** 5 % de hauteur de selle changent la cinématique du genou d'environ 35 % (S : Bini 2011). Sous 4 % de la longueur de jambe, l'effet sur les charges reste faible.
- **Le lien symptôme → réglage est faible et rarement testé de façon prospective.**
  - Les cyclistes qui ont mal au genou n'ont pas une selle plus basse que les autres (S : Bini & Flores Bini 2018, études rétrospectives).
  - En revanche, ils montrent **plus d'adduction du genou** : le genou rentre vers l'intérieur pendant la poussée. Ceci plaide pour la vue de face (#24).
  - Un fit est associé à moins de douleur et plus de confort, pas à moins de blessures (S : Priego Quesada 2019, 849 cyclistes).
- **La souplesse compte et la vidéo ne la voit pas.** La souplesse des ischio-jambiers et de la région lombaire prédit la hauteur de selle et le drop du guidon (S : Holliday & Swart 2021).
- **Aéro** : un buste plus bas coûte de la puissance et du rendement. L'aéro ne l'emporte qu'au-dessus d'environ 46 km/h, et un buste à 0° n'est jamais optimal (S : Fintelman 2014-2016).
- **Recul de selle** : il change les charges, mais aucune étude ne justifie une cible unique. Plus de recul veut dire plus de compression fémoro-tibiale et plus de pression pubienne, et moins de confort (S : Ménard 2020 ; Rizo-Albero 2023).
- **Taquets** : déplacer le taquet de ±15 mm ne change pas la performance (S : Chartogne 2023). Les cales biseautées n'ont que de petits effets variables (FitzGibbon 2016).
- **Consensus Delphi 2024** (Priego-Quesada et al., Sports Med) : il standardise **comment mesurer** le vélo et la cinématique, pas les valeurs cibles. À lire en entier avant de figer notre protocole de mesure.

**Conséquence pour l'appli.** Un conseil tiré des symptômes est une **hypothèse** : « mécanisme probable → essayez ceci → remesurez ». Ce n'est jamais un diagnostic. On fait un seul changement à la fois, par petits pas, puis on refait une mesure vidéo. Le suivi avant/après de l'appli sert exactement à ça.

## 2. Les écoles de pensée

| Approche | Cible du genou au PMB | Recul | Buste / reach | Taquets | Preuve | Encodable en vidéo ? |
| --- | --- | --- | --- | --- | --- | --- |
| Formules (109 % d'entrejambe, LeMond 0,883) | aucune : hauteur = ratio de l'entrejambe | souvent KOPS | – | balle du pied sur l'axe | Historique ; 56 à 73 % des cyclistes tombent hors plage (S) | Non (contrôle seulement, si l'entrejambe est saisi) |
| Méthode du talon | jambe tendue, talon sur la pédale ; statique | – | – | – | Pratique (PL) | En partie |
| Holmes (Holmes, Pruitt & Whalen 1994) | **25-35° statique**, au goniomètre ; ≈ 30-43° dynamique | non précisé | – | – | Comité de lecture, petits échantillons (S) | Oui, après conversion (+5 à 8°) |
| Dynamique « recherche » (Swart & Holliday 2019) | **33-43° faible intensité, 30-40° haute** | – | – | – | Revue + revue systématique (S) | **Oui** : c'est notre référence |
| Retül / Specialized | ≈ 37 ± 3° (S secondaire), 3D | relation genou-pied, hanche | plages internes non publiées | bilatéral : cales, wedges | Base de données propriétaire | Oui, avec décalage de repères |
| BG Fit / Andy Pruitt | 30-35° | soutien du bassin, choix de selle | guidé par la souplesse | semelles, wedges ; cale de jambe dès ~3 mm avec symptômes (S non vérifié) | Clinique (CR) | En partie |
| Steve Hogg (stabilité du bassin) | pas de chiffre : la plus haute selle **sans bascule de hanche** ni cheville forcée | **test d'équilibre** (mains levées dans le bas du guidon) | recul minimal qui soutient le buste | **taquets reculés** vers le milieu du pied pour l'effort régulier ; pied d'abord | Pratique experte (PL) | En partie : vue de dos ; le test d'équilibre est un test à faire soi-même |
| Paul Swift / BikeFit (le pied d'abord) | – | – | – | wedges pour avant-pied varus (~1°/wedge), cales de 3 mm, trajectoire du genou de face | Fabricant / expert (PL) ; appui partiel (S : adduction du genou) | En partie (vue de face) |
| Phil Burt (physiothérapie, British Cycling) | dynamique, « fenêtre de fit » | évite trop de recul | fenêtre par articulation, choix selon symptômes | individuel | Clinique (PL/CR) | En partie |
| KOPS / critique de Bontrager | – | genou au-dessus de l'axe à 3 h / équilibre du centre de gravité | – | – | KOPS : aucune preuve | Oui, **descriptif seulement** |
| Guru, F.I.S.T. (« le fit avant le vélo ») | ressenti + puissance | essais d'angles de selle | stack et reach | – | Expert / marketing | En partie (comparaison A/B d'enregistrements) |
| Aéro d'abord (CLM, triathlon) | ~38-42° (forums, S faible) | selle avancée (UCI ≥ 5 cm derrière le pédalier, exception 0) | buste selon la vitesse ; UCI 800/830/850 mm | souvent un peu reculés | Comité de lecture pour le buste ; règles UCI vérifiées | En partie (pas de CdA) |
| Confort / physiothérapie | moitié « fléchie » de la plage sûre | confort, pression | buste redressé, limité par la souplesse | selon les symptômes | Faible à modérée | En partie (+ questionnaire) |
| IBFI | neutre (organisme de certification) | | | | | sans objet |

### Ce qui distingue vraiment les écoles pour l'appli

1. **Où viser dans la plage.** Confort : genou un peu plus fléchi, donc selle plus basse. Performance : genou un peu plus tendu. Hogg : le plus haut possible sans bascule du bassin.
2. **Ordre des réglages.**
   - Hogg et Swift : le pied et les taquets d'abord.
   - Approches dynamiques et Holmes : la hauteur de selle d'abord.
   - Confort et physio : poste de pilotage (cockpit) et selle d'abord.
   - Aéro : buste et appuis d'abord.
3. **Base de mesure.** Dynamique (notre vidéo) ou statique convertie (Holmes, avec l'offset affiché).
4. **Ce qu'elles exigent en plus de la vidéo.**
   - Vue de dos pour Hogg (bascule du bassin).
   - Vue de face pour Swift (genou).
   - Intensité ou vitesse pour l'aéro et les plages dynamiques.
   - Tests de souplesse pour l'approche physio.

## 3. Symptômes → causes → vérification vidéo → premier réglage

**Règle centrale : la mesure avant le symptôme.**
- Le **sens** d'un changement (monter ou baisser) vient de l'angle mesuré.
- Le symptôme sert à choisir **quoi** changer en premier.

Exemple : une douleur à l'avant du genou avec un genou à 28° au point mort bas, c'est-à-dire une selle déjà haute, n'est **pas** un cas « monter la selle ». On regarde alors la longueur des manivelles, le recul, les braquets et la trajectoire du genou, et on signale que la cause n'est peut-être pas le vélo.

| Symptôme | Causes probables (fit) | Vérification vidéo | Premier réglage | Preuve |
| --- | --- | --- | --- | --- |
| Avant du genou | selle basse ou avancée ; manivelles longues ; gros braquets / cadence basse ; genou qui rentre | genou PMB > plage ; flexion au PMH élevée ; (face) genou vers l'intérieur | monter 5 mm ou reculer 5 mm ; manivelles −2,5 à 5 mm ; braquet plus petit | CR (Thompson 2001, Asplund 2004), PL ; S contradictoire (Bini 2018) |
| Arrière du genou | selle haute ou reculée ; sur-extension | genou PMB < plage ; cheville en extension au PMB ; bascule | baisser 5 mm (10 si nettement sous la plage) ; avancer 5 mm si très reculée | S/CR (Johnston 2017), PL |
| Intérieur du genou | rotation des taquets, liberté (float) insuffisante, largeur d'appui, chaussures neuves | (face) trajectoire du genou ; talon qui balaie ; asymétrie G/D | taquet à l'angle naturel du pied, pas de 1-2° ; plus de float | S biomécanique (float), PL |
| Extérieur du genou (bandelette ilio-tibiale) | selle haute ou reculée ; pointes de pied vers l'intérieur ; hausse brutale du volume | genou PMB < ~32° ; (face) adduction ; pied tourné vers l'intérieur | baisser 3-5 mm ; moins de pointe vers l'intérieur (1-2°) ; avancer si très reculée | CR (Johnston 2017), PL |
| Achille / mollet | selle trop basse **ou** trop haute ; taquet trop avancé | angle et amplitude de la cheville au PMB, avec le genou | hauteur dans le sens mesuré (5 mm) ; taquet reculé de 2-5 mm | CR (Thompson), prépublication, PL |
| Pied engourdi / « pied chaud » | taquet avancé ; chaussures serrées ou étroites ; gonflement ; gros braquet | limitée (pression invisible) | desserrer ; taquet reculé de 3-5 mm ; pastille métatarsienne | CR (Wanich, Thompson), PL |
| Hanche / aine | hanche trop fermée en haut (manivelles longues, gros drop, reach long) ; selle haute → bascule | angle de hanche fermé ; buste ; bascule | guidon +5-10 mm ; potence −10 mm ; manivelles −2,5-5 mm | CR (Thompson), PL |
| Bas du dos | poste de pilotage bas ou long → flexion lombaire ; bascule ; inclinaison de selle ; fatigue | angle du dos ; coudes verrouillés ; dérive du buste au fil de l'enregistrement | guidon +5-10 mm ou potence −10 mm ; selle à plat à légèrement nez bas ; gainage | S (Streisfeld 2017, Van Hoof 2012), CR |
| Cou / trapèzes | reach long, gros drop → cou en hyperextension | angle du dos ; coudes | guidon +10 mm ; potence −10 à −20 mm | CR (Thompson), PL |
| Mains engourdies / poignets | trop de poids sur les mains ; poignets en extension ; selle nez trop bas ; reach long | coudes ; buste ; (inclinaison de selle : questionnaire) | selle à plat ; cockpit plus haut ou plus court ; cocottes pour poignet neutre ; changer de prise | S (Patterson 2003), CR (Sirisena 2021) |
| Selle : irritations, engourdissement du périnée | selle haute (bascule) ; guidon sous la selle ; nez relevé ; largeur ; durée | genou PMB ; bascule ; drop ; glissement vers l'avant | selle à plat ; corriger la hauteur ; monter le guidon ; selle échancrée ou de bonne largeur ; se lever souvent | S (Napier 2022, Vicari 2023), CR |
| D'un seul côté / jambes inégales | inégalité structurelle ou fonctionnelle ; taquets asymétriques | asymétrie G/D du genou et de la cheville au PMB, au-delà du bruit de mesure et répétée | régler pour la jambe courte ; cale 2-3 mm ou taquet ; **mesure clinique** avant plus de 5 mm | PL seulement |
| Impression de chercher les pédales / hanches qui basculent | selle trop haute | genou PMB < plage ; cheville en extension ; bascule (dos) | baisser par pas de 5 mm | PL, S indirect |
| Glissement vers l'avant sur la selle | nez trop bas ; reach long ; selle haute ou reculée | hanche qui avance pendant l'enregistrement ; coudes | selle à plat ; potence −10 mm ; revérifier la hauteur | PL |

**Conflits connus, à ne pas trancher sans mesure :**
- Inclinaison de selle pour le dos : Thompson 2001 dit nez relevé, l'étude de Salai 1999 est citée pour le nez baissé. Aucune règle d'inclinaison ne sort du moteur avant résolution.
- Largeur d'appui pour la bandelette ilio-tibiale : conseils contradictoires.

**Pas de réglage par séance** (conventions de terrain, PL) :

| Réglage | Pas |
| --- | --- |
| Hauteur de selle | 5 mm, au plus 10 mm par séance |
| Recul | 5 mm |
| Potence | 10 mm |
| Hauteur du guidon | 5-10 mm |
| Rotation des taquets | 1-2° |
| Taquets avant/arrière | 2-3 mm |
| Manivelles | 2,5-5 mm |

Remesurer après 1 à 2 semaines de sorties.

**Toujours rappeler les causes hors vélo** : hausse brutale du volume, braquets trop gros ou cadence trop basse, force et souplesse.

## 4. Signaux d'alerte : pas de conseil de position, avis médical

Si l'un de ces signaux est présent, l'appli ne donne **aucun** conseil de réglage pour ce symptôme. Elle affiche seulement l'orientation vers un professionnel de santé.

- Début traumatique : chute, « pop », gonflement immédiat.
- Articulation gonflée, qui se bloque ou se dérobe, ou appui impossible.
- Douleur au repos ou la nuit, ou qui s'aggrave malgré le repos.
- Fièvre ; rougeur ou chaleur qui s'étend ; abcès ; irritations de selle à répétition.
- Engourdissement ou fourmillements qui persistent après la sortie (au-delà de quelques heures).
- Faiblesse, maladresse ou fonte musculaire de la main ou du pied.
- Engourdissement génital persistant ; trouble de l'érection, urinaire ou intestinal ; engourdissement de la zone de selle hors du vélo.
- Mal de dos avec douleur sous le genou, engourdissement ou faiblesse de la jambe.
- Mollet gonflé, chaud ou rouge (possible phlébite).
- Douleur thoracique, malaise ou essoufflement anormal sur le vélo.
- Pied ou main froids, pâles ou décolorés ; diabète avec pieds engourdis.
- Boule derrière le genou.
- Enfant ou adolescent avec une douleur articulaire persistante.
- Symptômes depuis plus de 6 semaines, ou aucun mieux après 2 changements de position (orientation recommandée, sans bloquer le conseil).

**Texte de sécurité** (montré avec tout conseil tiré des symptômes) : OpenBikeFit ne pose pas de diagnostic. Ces suggestions décrivent des liens fréquents entre la position et l'inconfort, appuyés sur des preuves limitées. Faites un seul changement à la fois et remesurez. Si la douleur persiste ou s'aggrave après deux réglages ou 2 à 4 semaines, ou si un signal d'alerte apparaît, consultez un professionnel de santé.

## 5. Comment l'appli l'encode

- **Approches = profils de fit.** Chaque profil porte :
  - ses plages ;
  - sa base de mesure (dynamique, ou statique convertie avec l'offset affiché) ;
  - où viser dans la plage ;
  - l'ordre des réglages ;
  - les vues ou données dont elle a besoin ;
  - sa philosophie et son niveau de preuve.
- **Profils livrés (v1)** :
  - Route endurance et Route performance : dynamiques, faible ou haute intensité ;
  - Holmes, converti en dynamique ;
  - Confort / physiothérapie ;
  - Stabilité du bassin (Hogg) ;
  - Aéro CLM / triathlon.
  - On change d'approche en un clic, sur le même enregistrement : c'est la ré-analyse.
- **Questionnaire de symptômes**, enregistré avec la séance pour le suivi avant/après :
  1. signaux d'alerte d'abord ;
  2. puis, pour chaque symptôme : zone, côté, nature, intensité de 0 à 10, moment d'apparition, déclencheurs, phase du coup de pédale, durée ;
  3. puis les changements récents de matériel.
- **Conseil complet** : pour chaque symptôme,
  - les causes candidates, chacune **appuyée, écartée ou non vérifiable** par la mesure, avec son niveau de preuve ;
  - puis un **plan** : un seul changement « maintenant », les suivants « ensuite », dans l'ordre de l'approche ;
  - le sens d'un réglage de selle vient toujours de la mesure, et les causes hors vélo et le texte de sécurité sont toujours affichés.
- **Hors de portée de la vidéo**, à demander ou à ajouter plus tard :
  - inclinaison de selle, inclinaison du bassin, poignet, tête ;
  - pression de selle ;
  - souplesse ;
  - pied (varus, voûte) ;
  - longueur de jambe réelle.

## 6. Mesures sans cible

Ajoutées par l'issue #74 après une recherche et une contre-vérification. Elles servent à **comparer avant / après** (même caméra, mêmes mains), jamais à juger une valeur ni à proposer un réglage.

| Mesure | Définition | À ne pas en conclure |
| --- | --- | --- |
| Angle de l'épaule | hanche-épaule-poignet, médiane | « portée trop longue ou trop courte » : il suit l'angle du dos et la position des mains |
| Cheville, mini et maxi | tibia contre semelle (talon → pointe), par coup de pédale | que la technique est mauvaise ; ne se compare pas à l'angle genou-cheville-pointe |
| Hanche ouverte, amplitude de la hanche | maximum, et maximum moins minimum, de tronc-cuisse | un manque de souplesse |
| Mouvement vertical de la hanche | crête à crête du cycle moyen, dérive retirée, au moins 15 coups | que le bassin bascule ou que la selle est trop haute |

**Pourquoi aucune plage.** Les plages courantes (épaule 65-75°, genou en haut 107-113°, cheville 65-75° et 90-100°, hanche ouverte 110-120°) viennent d'un seul tableau, attribué au fabricant du système Retül (Scoz et coll. 2021) : ce sont des usages de fitters, pas des seuils de santé, et le type de vélo n'est pas précisé. Elles font 5 à 10° de large, alors que nos points ont un décalage de 4 à 7° selon l'articulation (spike S7).

**Mouvement de la hanche.** Un marqueur sur la peau bouge d'environ 40 mm quand l'articulation en bouge de 13 à 18 (Neptune et Hull 1996). Un simple maximum moins minimum gonfle avec le bruit : on ajuste donc le cycle moyen.

**Écartées pour l'instant** : genou par rapport au pied (position de l'axe de pédale inconnue, erreur de placement d'environ 12 mm), glissement sur la selle (se confond avec un téléphone déplacé), dérive du dos (demande au moins 60 s, l'enregistrement en dure 30), amplitude du genou (déjà donnée par ses deux extrêmes).

**Impossibles avec une vue de côté** : genou qui rentre, bascule latérale du bassin (vues de face ou de dos) ; pressions, force aux pédales (capteurs) ; rotation du bassin et du pied, souplesse, longueur des jambes (examen).

**À revoir** : les seuils `KNEE_TDC_HIGH` (115°) et `HIP_CLOSED_LOW` (45°) d'`advice.py` souffrent du même décalage ; ils se déclenchent sans doute trop rarement. Il faut une vérité terrain par marqueurs avant de les changer.

Sources : Branco et coll. 2022 (fiabilité et usage du système Retül) ; Scoz et coll. 2021, *BMJ Open SEM*, PMC8407214 ; Neptune et Hull 1996.

## Références

**Comité de lecture (résumé ou texte lu) :**
- Bini R, Hume P, Croft J (2011). *Sports Med* 41(6):463-476.
- Bini RR, Flores Bini A (2018). *Open Access J Sports Med* 9:99-106. doi:10.2147/OAJSM.S136653
- Bini R, Priego-Quesada JI (2022). *J Sports Sci* 40(4):386-400. doi:10.1080/02640414.2021.1994727
- Chartogne M et al. (2023). *Sports Biomech* 22(4):510-521.
- Clarsen B, Krosshaug T, Bahr R (2010). *Am J Sports Med* 38(12):2494-2501.
- Ferrer-Roca V et al. (2012). *J Strength Cond Res* 26(11):3025-3029.
- Fintelman DM et al. (2014). *J Biomech* 47(8):1894-1898 ; (2015) *J Sports Sci* 33(16) ; (2016) *Scand J Med Sci Sports* 26(5).
- FitzGibbon S, Vicenzino B, Sisto SA (2016). *Int J Sports Phys Ther* 11(4):637-650.
- Fonda B, Šarabon N, Li FX (2014). *J Sports Sci* 32(10):940-946.
- Holliday W, Swart J (2021). *Sports Med Health Sci* 3(2):93-100 ; Holliday W et al. (2017) *Eur J Sport Sci* 17(9) ; (2019) *J Sci Med Sport* 22(10) ; (2023) *Sports Biomech* 22(5).
- Husband SP et al. (2024). *J Sports Sci* 42(15):1477-1490.
- Johnston TE et al. (2017). *Int J Sports Phys Ther* 12(7):1023-1033.
- Ménard M et al. (2016, 2020). *Sports Biomech* ; *Int J Sports Phys Ther* 15(6).
- Millour G et al. (2019). *Acta Bioeng Biomech* 21(4):93-99.
- Napier D, Heron N (2022). *IJERPH* 19(13):8073.
- Patterson JMM et al. (2003). *Am J Sports Med*.
- Peveler WW et al. (2007, 2008, 2011). *J Strength Cond Res*.
- Priego Quesada JI et al. (2019). *Eur J Sport Sci* 19(6):842-849 ; Priego-Quesada JI et al. (2024), consensus Delphi, *Sports Med* 54(11):2701-2715.
- Rizo-Albero J et al. (2023). *J Sports Sci* 41(10):999-1007.
- Sirisena DC et al. (2021). *Biomedicine (Taipei)* 11(4).
- Streisfeld GM et al. (2017). *Sports Health* 9(1):75-79.
- Swart J, Holliday W (2019). *Curr Sports Med Rep* 18(12):490-496.
- Thompson MJ, Rivara FP (2001). *Am Fam Physician* 63(10):2007-2015.
- Van Hoof W et al. (2012). *Man Ther*.
- Vicari DSS et al. (2023). *J Funct Morphol Kinesiol* 8(2):71.

**Citées via d'autres sources :**
- Asplund & St Pierre 2004
- Holmes, Pruitt & Whalen 1994
- Salai 1999
- Hamley & Thomas 1967
- LeMond 1987
- Pruitt 2006

**Pratique de terrain :**
- Zinn, *Velo* 2013 (Pruitt, Van Atta, Bailey)
- Bontrager, « The Myth of KOPS »
- Steve Hogg (cycling-inform.com, Cyclingnews 2007)
- BikeFit (wedges)
- BikeRadar (Dinsdale, Broadbent)
- Phil Burt, *Bike Fit* (2014, 2022)
- Slowtwitch (F.I.S.T., Retül)
- UCI 2023 via BikeRadar
