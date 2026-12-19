# OpenBikeFit — système de design

OpenBikeFit est un outil de bike fitting open source qui mesure la position d'un cycliste à partir de vidéo. L'interface doit inspirer **confiance par la précision** : peu de décor, des mesures lisibles de loin, et toujours une explication honnête de ce que la mesure vaut.

*Première version, créée sans charte existante : palette, typographie et règles sont des propositions à faire évoluer.*

## Principes

1. **Les données parlent, l'interface se tait.** Fond graphite, chrome discret, et la couleur réservée à ce qui compte : l'angle mesuré, son statut, l'action principale.
2. **Lisible depuis le vélo.** Le cycliste regarde l'écran à 1,5–3 m, en pédalant. Les chiffres clés utilisent `metric-xl` ou `metric`, en police à chasse fixe (les chiffres ne « dansent » pas quand ils changent).
3. **Honnête sur la fiabilité.** Toute mesure est accompagnée de son indice de confiance. En dessous du seuil, on montre pourquoi et quoi corriger, jamais une recommandation.
4. **Toujours le pourquoi.** Chaque mesure a un lien « Pourquoi ? » (couleur `info`) qui explique ce qu'elle mesure et pourquoi la plage compte.
5. **Pensé pour le garage.** Thème sombre par défaut (pièces peu éclairées, vidéo au centre), thème clair disponible.

## Voix

- Français d'abord, phrases courtes, tutoiement évité : on s'adresse au cycliste avec « vous ».
- Des chiffres avec leur unité et leur incertitude : « Montez la selle de **6 mm** (± 2 mm) », jamais « montez un peu la selle ».
- Pas d'alarmisme ni de superlatifs. Pas d'emoji. Sentence case pour les boutons : « Démarrer l'enregistrement ».
- Rappeler, quand il le faut, que l'outil ne remplace pas un avis médical.

## Couleurs

Jetons sémantiques avec un thème **sombre (défaut)** et un thème **clair**.

| Rôle | Jetons |
|---|---|
| Fonds | `surface` (page), `surface-raised` (cartes, barre latérale), `surface-sunken` (vidéo, graphiques, champs) |
| Traits | `line` (séparateurs), `line-strong` (bordures de contrôles) |
| Texte | `ink`, `ink-muted` |
| Signature | `accent` (fond du bouton principal, arc de l'angle mesuré), `on-accent` (texte dessus), `accent-ink` (accent en texte), `accent-soft` (sélection, plage cible) |
| Squelette | `pose` |
| Statuts | `ok` / `ok-soft`, `warn` / `warn-soft`, `bad` / `bad-soft`, `info` |
| Focus | `focus-ring` |

Règles :
- **Un seul élément `accent` fort par vue** : l'action principale ou la mesure en cours.
- **Les statuts ne reposent jamais sur la couleur seule** : toujours une icône (✓, triangle, cercle barré) ou un mot (« Dans la plage », « Trop bas »). `ok`, `warn` et `bad` diffèrent aussi en clarté.
- Texte sur `accent` : `on-accent`, jamais du blanc.
- Séparer par des bordures `line`, pas par des ombres.

## Superposition sur la vidéo

La vidéo est toujours un fond sombre, dans les deux thèmes.
- Squelette : traits `pose` (valeur sombre) de 3 px, points de 6 px à contour `surface-sunken`.
- Angle mesuré : arc `accent` de 2 px, valeur en `metric-sm` sur une pastille `surface-sunken` à 80 % d'opacité.
- Points peu fiables (confiance < 0,5) : 35 % d'opacité, jamais masqués sans le dire.

## Graphiques

- La plage cible est une bande `accent-soft` ; la série principale est en `ink`, les coups de pédale détectés en points `accent`.
- Axes et grilles en `line`, libellés en `caption` `ink-muted`.
- Avant/après : « avant » en `ink-muted` pointillé, « après » en `ink` plein.

## Typographie

- **Inter** (Google Fonts) pour l'interface : `display`, `title`, `heading`, `body`, `label`, `caption`.
- **JetBrains Mono** (Google Fonts) pour toutes les mesures : `metric-xl` (écran en direct), `metric` (cartes), `metric-sm` (tableaux, superposition). Chiffres tabulaires.
- Une valeur et son unité sont séparées par `space-1` ; l'unité est en `ink-muted`.

## Espacement et formes

- Grille de 4 px : `space-1` à `space-12`.
- Rayons : `radius-sm` (badges), `radius-md` (boutons, champs, cartes), `radius-lg` (panneaux, puits vidéo, modales).
- Mise en page desktop : barre latérale de 232 px en `surface-raised`, contenu avec marges `space-8`.

## Iconographie

Icônes au trait (style Lucide, livré avec shadcn/ui), 20 px dans l'interface, trait de 1,75 px, couleur `currentColor`. Pas d'illustrations ni de mascottes : le seul visuel « riche » est la vidéo du cycliste.

## Mouvement

Transitions de 120–180 ms sur l'opacité et la couleur seulement. Les chiffres en direct changent sans animation. Tout s'arrête sous `prefers-reduced-motion: reduce`.

## Accessibilité

- Texte à 4.5:1 minimum dans les deux thèmes (3:1 pour les chiffres ≥ 24 px, les bordures de contrôles et les icônes).
- Anneau de focus visible sur tout élément interactif : 2 px d'écart couleur `surface`, puis 2 px `focus-ring`.
- Navigation complète au clavier ; raccourci espace pour démarrer/arrêter l'enregistrement.

## Pour l'implémentation

L'application desktop utilise React + TypeScript, Tailwind et shadcn/ui : les jetons deviennent des variables CSS (`--surface`, `--accent`…) branchées sur le thème shadcn.
