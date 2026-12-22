### Justesse (480 images, côté filmé, points visibles)

| Modèle | PCK@0,1 cuisse | Genou | Genou, biais retiré | Genou au PMB | Hanche | Dos | Coude | Cheville |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| rtmpose-m-halpe26 | 88 % | 7.7° | 3.0° | 8.4° (biais 8.2°) | 4.5° | 2.2° | 3.3° | 7.3° |
| rtmpose-x-halpe26 | 88 % | 7.5° | 2.7° | 8.6° (biais 8.3°) | 4.8° | 2.1° | 3.6° | 6.0° |
| rtmo-m | 89 % | 9.9° | 3.4° | 9.6° (biais 9.5°) | 6.3° | 2.2° | 4.4° | –° |
| mediapipe-full | 66 % | 11.6° | 7.4° | 11.3° (biais 11.2°) | 6.5° | 8.1° | 8.6° | 19.9° |
| mediapipe-heavy | 75 % | 10.2° | 6.5° | 11.1° (biais 9.5°) | 7.8° | 8.2° | 8.1° | 18.0° |

Erreur absolue moyenne d'angle. PMB = point mort bas (image la plus proche).

### Stabilité

| Modèle | Écart-type du genou sous perturbation (médiane / 90ᵉ c.) | Variation en trop d'un tour à l'autre : genou / hanche / dos | Genou non trouvé |
| --- | --- | --- | --- |
| rtmpose-m-halpe26 | 0.6° / 1.1° | 0.2° / 0.2° / 0.4° | 0.0 % |
| rtmpose-x-halpe26 | 0.4° / 0.8° | 0.2° / 0.3° / 0.5° | 0.0 % |
| rtmo-m | 0.7° / 1.5° | 0.1° / 0.1° / 0.5° | 0.0 % |
| mediapipe-full | 2.0° / 4.8° | 2.4° / 2.1° / 3.7° | 1.2 % |
| mediapipe-heavy | 1.2° / 3.4° | 3.2° / 2.6° / 3.9° | 0.6 % |

### Vitesse

| Modèle | CPU 2 threads, pose seule | CPU, avec détecteur | GPU DirectML, pose seule |
| --- | --- | --- | --- |
| rtmpose-m-halpe26 | 26 ms (37 img/s) | 426 ms (2 img/s) | – |
| rtmpose-x-halpe26 | 185 ms (5 img/s) | 556 ms (2 img/s) | – |
| rtmo-m | 320 ms (3 img/s) | 320 ms (3 img/s) | – |
| mediapipe-full | 43 ms (24 img/s) | 43 ms (24 img/s) | – |
| mediapipe-heavy | 80 ms (13 img/s) | 80 ms (13 img/s) | – |