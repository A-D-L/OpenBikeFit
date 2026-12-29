# Consultation avec un agent IA (MCP)

OpenBikeFit peut être branché à un agent IA (Claude, ChatGPT, un autre) pour une **consultation de bike fitting** : l'agent lit vos mesures, vous pose les questions qu'un fitter poserait, et vous propose un changement à la fois. Il s'appuie sur la synthèse de la littérature ([BIKEFITTING.md](BIKEFITTING.md)) et sur les règles du moteur.

Le branchement passe par **MCP** (Model Context Protocol), le protocole standard pour connecter un agent à une application. Le serveur MCP tourne **sur votre ordinateur** et lit les mêmes données que l'application. Celle-ci n'a pas besoin d'être ouverte.

## Ce qui sort, ce qui ne sort jamais

| L'agent peut lire | Ne sort jamais |
| --- | --- |
| Les analyses : date, titre, vélo, réglages, vues filmées | Les vidéos |
| Les angles mesurés et leur fiabilité | Aucune image, aucune capture, aucun squelette dessiné |
| Le questionnaire de symptômes (et l'enregistrer) | Aucun chemin de fichier |
| Les approches de fit, le conseil du moteur, l'historique avant/après | |

Ce que l'agent lit est envoyé au **fournisseur de l'agent** (Anthropic, OpenAI…). Ce sont des données de santé : ne branchez un agent que si vous l'acceptez. Un test du moteur vérifie que rien ne mentionne une vidéo ou un fichier (`engine/tests/integration/test_mcp.py`) ; tout nouvel outil doit y être ajouté.

## Ce n'est pas un avis médical

L'agent aide à **affiner la position sur le vélo**. Il ne pose pas de diagnostic. Ses consignes, envoyées par le serveur au début de chaque connexion :

- la mesure décide du sens, le symptôme choisit quoi vérifier ; jamais un réglage que la mesure contredit ;
- un signal d'alerte : aucun conseil de position, orientation vers un professionnel de santé ;
- un changement à la fois, au plus 10 mm de selle par analyse, puis rouler 1 à 2 semaines, refilmer avec le même vélo et noter le réglage changé dans la nouvelle analyse ;
- chaque hypothèse avec son niveau de preuve (S étude, CR revue clinique, PL pratique de terrain) ;
- pas de recommandation de selle si la mesure n'est pas fiable.

Ces règles sont appliquées **par le moteur** (`get_advice`), pas seulement demandées à l'agent.

## Brancher un agent

Le questionnaire d'inconfort et le conseil complet ne sont plus dans l'interface : c'est l'agent qui les mène (issue #71).

Dans l'application : page **Agent IA**, bouton « Copier » (bloc JSON, ou commande pour Claude Code). Le bloc ressemble à ceci :

```json
{
  "mcpServers": {
    "openbikefit": {
      "command": "C:/…/python.exe",
      "args": ["-m", "openbikefit.mcp", "--data-dir", "C:/Users/…/OpenBikeFit"]
    }
  }
}
```

- **Claude Desktop** : Réglages › Développeur › Modifier la configuration, coller le bloc dans `claude_desktop_config.json`, redémarrer.
- **Claude Code** : `claude mcp add openbikefit -- <command> <args…>`.
- **Autres clients MCP locaux** (Cursor, VS Code, Gemini CLI…) : même commande, dans leur fichier de configuration MCP.
- **ChatGPT sur le web** ne se connecte qu'à des serveurs MCP joignables depuis Internet. Ce n'est pas pris en charge : il faudrait exposer vos données hors de votre ordinateur.

En développement : `uv run python -m openbikefit.mcp --data-dir <dossier>`.

## Exemple

> « Va voir les données de mon bike fit. Je veux une position confortable et j'ai de l'inconfort au bas du dos. Qu'est-ce que tu me proposes ? »

L'agent lit la dernière séance, dit si la mesure est fiable, choisit l'approche « Confort / physio », pose les questions (signaux d'alerte d'abord, puis où, quand, depuis quand, changements récents), enregistre vos réponses, demande le conseil au moteur et vous l'explique.

Le client peut aussi proposer le modèle de conversation **fitting_consultation** (objectif, inconfort).

## Outils exposés

| Outil | Rôle |
| --- | --- |
| `list_sessions` | Analyses, de la plus récente à la plus ancienne, avec titre, vélo, réglages, qualité et questionnaire rempli ou non |
| `get_session` | Une analyse en détail (la plus récente par défaut) : angles, qualité, constats, réglages du vélo, comparaison avec l'analyse précédente du vélo, asymétrie |
| `list_approaches` | Les approches (écoles) : philosophie, niveau de preuve, plages et sources |
| `get_symptoms` / `save_symptoms` | Lire ou enregistrer le questionnaire |
| `get_advice` | Le conseil complet selon une approche |
| `get_bike_history` | Avant/après : les analyses d'un vélo, réglages modifiés et effet sur les angles (même côté, même profil) |
| `read_knowledge` | La synthèse de la littérature, ou les règles symptôme → cause → mesure |

Ressources : `openbikefit://knowledge/literature` et `openbikefit://knowledge/rules`.
