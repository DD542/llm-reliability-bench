# Comparaison des versions

Fichier produit par `reliability-bench compare` à partir des réponses et des notes brutes.

| Version | Réponses notées | Formats invalides | Réponses jamais terminées, relancées |
|---|---|---|---|
| `baseline` | 300 | 29 | 4 |
| `verified` | 300 | 20 | 6 |
| `repaired` | 300 | 13 | 4 |

## Mesure principale

| Version | Exactitude | Constance |
|---|---|---|
| `baseline` | 76 % (229/300) | 47 % (28/60) |
| `verified` | 69 % (206/300) | 40 % (24/60) |
| `repaired` | 79 % (237/300) | 62 % (37/60) |

| Écart par question | Exactitude, en points (IC 95 %) | p | Questions devenues constantes / perdues | p |
|---|---|---|---|---|
| `baseline` → `verified` | -7,7 (-14,0 à -1,3) | 0,027 | +10 / -14 | 0,541 |
| `baseline` → `repaired` | +2,7 (-2,7 à +7,7) | 0,405 | +15 / -6 | 0,078 |
| `verified` → `repaired` | +10,3 (+4,0 à +16,7) | 0,003 | +18 / -5 | 0,011 |

## Réponses jamais terminées comptées en échec

| Version | Exactitude | Constance |
|---|---|---|
| `baseline` | 76 % (227/300) | 47 % (28/60) |
| `verified` | 67 % (200/300) | 35 % (21/60) |
| `repaired` | 78 % (234/300) | 58 % (35/60) |

| Écart par question | Exactitude, en points (IC 95 %) | p | Questions devenues constantes / perdues | p |
|---|---|---|---|---|
| `baseline` → `verified` | -9,0 (-15,7 à -2,3) | 0,011 | +9 / -16 | 0,230 |
| `baseline` → `repaired` | +2,3 (-3,3 à +7,7) | 0,510 | +14 / -7 | 0,189 |
| `verified` → `repaired` | +11,3 (+4,7 à +18,0) | 0,002 | +19 / -5 | 0,007 |

## Sans les formats invalides

| Version | Exactitude | Constance |
|---|---|---|
| `baseline` | 85 % (229/271) | 80 % (48/60) |
| `verified` | 74 % (206/280) | 55 % (33/60) |
| `repaired` | 83 % (237/287) | 70 % (42/60) |

| Écart par question | Exactitude, en points (IC 95 %) | p | Questions devenues constantes / perdues | p |
|---|---|---|---|---|
| `baseline` → `verified` | -10,7 (-16,9 à -5,1) | < 0,001 | +0 / -15 | < 0,001 |
| `baseline` → `repaired` | -3,1 (-7,1 à +0,3) | 0,134 | +0 / -6 | 0,031 |
| `verified` → `repaired` | +7,6 (+2,1 à +13,5) | 0,010 | +10 / -1 | 0,012 |

## Effet de la relecture sur le texte affiché

| Version | Réponses relues | Texte modifié | Faits attendus retirés |
|---|---|---|---|
| `verified` | 227 | 44 | 31 |
| `repaired` | 237 | 12 | 7 |

La constance exige cinq passages justes. Sans les formats invalides, elle porte sur les seules réponses exploitables, donc parfois sur moins de cinq passages : le critère est plus facile à remplir pour une version qui a eu plus de formats invalides.
Les valeurs de p ne sont pas corrigées pour le nombre de comparaisons.
