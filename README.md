# OpenBikeFit

**Bike fitting gratuit et open source, à partir d'une simple vidéo de téléphone.**
*Free, privacy-first bike fitting from your phone video.*

> Statut : phase de conception. Aucun code pour l'instant ; voir la [recherche](docs/RECHERCHE.md) qui guide le projet.

## Pourquoi

Un bike fit professionnel coûte environ 200 $ et dure deux heures. Les apps d'IA existantes (MyVeloFit, Bike Fast Fit, BikeFit IA…) sont payantes ou limitées, et les cyclistes leur reprochent surtout :

- des recommandations qui **changent d'une vidéo à l'autre** ;
- des conseils **vagues** (« baissez la selle », sans dire de combien de mm) ;
- **un seul côté et une seule vue** : pas d'asymétrie, pas de genou de face, pas de cales ;
- un **paywall** pour voir ses propres résultats.

Les projets open source qui existent sont surtout des scripts ou des projets étudiants, sans app grand public maintenue.

## Ce qu'OpenBikeFit veut faire différemment

1. **Fiabilité d'abord** : indice de confiance affiché, assistant de cadrage, aucune recommandation si la mesure n'est pas stable, données de validation publiées.
2. **Des millimètres, pas seulement des degrés** : calibration avec un objet connu, puis conversion en réglage de selle.
3. **Plusieurs vues** : gauche, droite et face (suivi du genou), puis les cales.
4. **Mode en direct et suivi avant/après** : on ajuste, on voit l'effet tout de suite et on garde l'historique de chaque vélo, analyse après analyse.
5. **Gratuit, sans compte, rien ne quitte l'appareil** : l'analyse tourne dans le navigateur, avec export JSON/PDF pour partager avec un fitter ou un physio.
6. **Fourchettes ouvertes** : profils route, CLM/triathlon, VTT et gravel, modifiables et sourcés par la communauté.

## Documentation

- [Recherche : projets existants, commentaires de la communauté et différenciation](docs/RECHERCHE.md)
- [Architecture : conteneurs, dépendances, décisions, spikes et jalons](docs/ARCHITECTURE.md)
- [Design : thème visuel et maquettes des écrans](docs/design/README.md)
- [Bike fitting : écoles, symptômes et niveaux de preuve](docs/BIKEFITTING.md)
- [Consultation avec un agent IA (MCP)](docs/AGENT.md)

## Contribuer

Le projet démarre : les idées, retours de cyclistes et de fitters sont les bienvenus dans les *Issues*.

## Avertissement

OpenBikeFit donne des valeurs indicatives. Il ne remplace ni un avis médical ni un fitter professionnel en cas de douleur.

## Licence

[MIT](LICENSE)
