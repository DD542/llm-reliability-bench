# llm-reliability-bench

Une IA qui répond juste une fois n'est pas forcément fiable. Ce banc d'essai pose chaque question
cinq fois à un assistant documentaire et mesure s'il répond juste de façon constante, s'il prouve ce
qu'il avance et s'il sait dire « je ne sais pas ».

Cas d'usage : répondre à des questions sur le règlement européen sur l'IA (AI Act), à partir du
texte officiel dans sa version consolidée au 27 juillet 2026.

## Méthode

| Mesure | Définition |
|---|---|
| Exactitude | Part des réponses qui contiennent les faits essentiels fixés à l'avance, sans contradiction |
| Constance | Part des questions réussies cinq fois sur cinq |
| Fondement | Part des affirmations appuyées par un extrait retrouvé mot pour mot dans le texte, coupures « ... » admises, et suffisant pour les prouver |
| Abstention correcte | Part des questions sans réponse auxquelles l'assistant refuse de répondre |
| Coût et latence | Par réponse, d'après les tokens facturés et la durée des appels sans nouvelle tentative |

Le jeu compte 60 questions, dont 18 pièges : 8 sans réponse dans le texte, 5 ambiguës et
5 contradictoires. Le corpus contient volontairement quelques articles dans leur version de 2024,
modifiée depuis : l'assistant doit repérer que leurs dates ne s'appliquent plus.

Trois versions de l'assistant sont comparées :

- `baseline` cherche les passages avec BM25, puis répond avec des citations.
- `verified` relit ensuite sa réponse : elle retire les affirmations dont l'extrait est introuvable
  ou ne les justifie pas, et s'abstient s'il ne reste rien.
- `repaired` relit avec le passage entier : si celui-ci prouve l'affirmation, elle remplace un extrait
  trop court au lieu de retirer l'affirmation. Elle a été conçue après un essai de `verified` sur
  quatre questions, avant toute évaluation complète.

Un second modèle juge l'exactitude et le fondement. Les pannes techniques sont comptées à part et
jamais notées comme des erreurs de l'IA. Les intervalles de confiance sont calculés en
rééchantillonnant les questions.

## Résultats

**Aucune des deux améliorations testées ne bat la version simple.** `verified` fait nettement moins
bien. L'avance apparente de `repaired` vient de réponses vides du fournisseur, pas de sa méthode.

| Version | Exactitude | Constance | Fondement | Abstention correcte | Abstention à tort | Coût par réponse |
|---|---|---|---|---|---|---|
| `baseline` | 76 % (67 à 84) | 47 % (33 à 58) | 80 % (72 à 88) | 90 % (80 à 98) | 2 % (0 à 6) | 0,0010 $ |
| `verified` | 69 % (59 à 78) | 40 % (28 à 53) | 84 % (76 à 91) | 95 % (88 à 100) | 15 % (7 à 24) | 0,0014 $ |
| `repaired` | 79 % (70 à 87) | 62 % (48 à 73) | 78 % (70 à 86) | 92 % (85 à 98) | 5 % (1 à 10) | 0,0016 $ |

Entre parenthèses, l'intervalle de confiance à 95 %. Évaluation des 28 et 29 décembre 2026 avec
`gpt-oss-120b`, noté par `qwen3.8-27b`. Chaque version a ses 300 réponses notées.

Le modèle a renvoyé 62 réponses inexploitables sur 900, presque toutes vides : 29 pour `baseline`, 20
pour `verified`, 13 pour `repaired`. Elles comptent comme des échecs. Sans elles, l'ordre change :

| Version | Exactitude | Constance |
|---|---|---|
| `baseline` | 85 % | 80 % |
| `verified` | 74 % | 55 % |
| `repaired` | 83 % | 70 % |

![Exactitude et constance des trois versions, avec et sans les formats invalides](docs/resultats.svg)

- **La constance révèle ce que l'exactitude cache.** `baseline` a raison 76 % du temps, mais ne répond
  juste cinq fois sur cinq qu'à 47 % des questions.
- **Vérifier peut nuire.** `verified` retire des réponses justes dont la citation est trop courte :
  8 points d'exactitude en moins par question (IC 95 % : 1 à 14).
- **Les pièges restent difficiles.** `baseline` réussit 28 % des réponses sur les questions ambiguës
  et 32 % sur les contradictoires, contre 85 % sur les questions simples.

Exemples et causes : [analyse des échecs](docs/analyse-echecs.md). Écarts testés question par
question : [comparaison](results/comparison.md).

La recherche, mesurable sans IA, retrouve toutes les preuves attendues pour 47 des 52 questions qui en
ont (90 %).

## Utilisation

Python 3.11 ou plus récent.

```bash
python -m venv .venv
.venv\Scripts\activate            # Linux et macOS : source .venv/bin/activate
pip install -e ".[dev]"

pytest
reliability-bench validate                 # contrôle les données, gratuit
reliability-bench run --variant oracle     # vérifie le banc avec des réponses parfaites, gratuit
reliability-bench run --limit 8 --name essai   # clé API, 40 réponses, 2 questions par type
reliability-bench run                      # clé API, 300 réponses
reliability-bench run --variant verified   # clé API, 300 réponses, avec relecture
reliability-bench run --variant repaired   # clé API, 300 réponses, avec réparation des extraits
reliability-bench compare baseline verified repaired   # tableaux d'écarts, gratuit
python scripts/sensitivity.py              # scores avec des règles plus souples, gratuit
python scripts/plot_results.py             # graphique des résultats, gratuit
```

Les commandes payantes lisent la clé dans la variable d'environnement `GROQ_API_KEY`. Par
défaut, `gpt-oss-120b` répond et `qwen3.8-27b` note, tous deux chez Groq. L'offre gratuite limite le
nombre de requêtes par jour : quand le quota est atteint, l'outil s'arrête et la même commande,
relancée plus tard, reprend là où elle en était.

`reliability-bench regrade --name essai --to essai-2` note à nouveau des réponses déjà obtenues, par
exemple après un changement du juge ou pour vérifier sa stabilité.

Pour utiliser Claude : `reliability-bench --config config.claude.yaml run --name claude`, avec
`ANTHROPIC_API_KEY` ou `ant auth login`
([installation](https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart)).

```
config.yaml               modèles, prix, nombre de passages (Groq)
config.claude.yaml        même réglage avec Claude
data/aiact/               corpus et questions
scripts/                  corpus, graphique, effet des règles de notation
src/reliability_bench/    recherche, assistant, notation, mesures
tests/
docs/                     analyse des échecs, graphique
evaluation-humaine/       30 réponses notées à la main
second-avis-ia/           les mêmes 30 réponses notées par une autre IA
results/                  réponses, notes et rapport de chaque évaluation
```

## Lien avec l'AI Act

Le règlement n'impose ces exigences qu'aux systèmes à haut risque, ce que cet assistant n'est pas.
Le banc d'essai montre à quoi peut ressembler l'évaluation qu'elles demandent.

| Exigence | Ce que fournit le dépôt |
|---|---|
| Fonctionner de façon constante (art. 15, § 1) | Mesure de constance sur cinq passages |
| Tester avec des indicateurs définis à l'avance (art. 9, § 8) | Mesures fixées dans le code avant l'évaluation ; seuils d'acceptation à définir |
| Documenter les essais et conserver leurs journaux (annexe IV, point 2 g) | Réponses, notes et configuration enregistrées pour chaque évaluation |

Ce dépôt n'établit pas la conformité d'un système.

## Limites

- Les questions et réponses attendues n'ont pas été relues par un juriste.
- 60 questions donnent des intervalles larges : un écart de quelques points ne prouve rien.
- Chaque version a été évaluée une seule fois, à des moments différents, chez un seul fournisseur. Le
  nombre de réponses vides a varié entre les versions sans que leur méthode l'explique.
- 14 appels sans réponse finale ont été relancés au lieu d'être comptés en échec. Les compter ne change
  pas les conclusions.
- Certaines règles de notation sont discutables : trois corrigés exigent un détail que la question ne
  demande pas, et une réponse juste qui ne signale pas l'erreur contenue dans la question est comptée
  fausse. Elles n'ont pas été assouplies après lecture des résultats. Avec des règles plus souples,
  l'exactitude gagnerait 3 à 5 points et les conclusions resteraient les mêmes
  ([détail](docs/analyse-echecs.md#6-les-règles-de-notation-discutables)).
- Améliorer l'assistant après avoir vu ses échecs sur ces 60 questions rend le gain mesuré
  optimiste. Il faudrait de nouvelles questions pour le confirmer.
- `verified` et `repaired` appliquent un contrôle proche de celui du juge : un
  meilleur fondement ne serait un gain que si l'exactitude et la constance se maintenaient.
- Le juge est lui-même une IA. Le rapport affiche son accord avec un contrôle automatique par
  mots-clés, limité à la présence des faits essentiels. J'ai aussi noté 30 réponses à la main, sans
  voir ses notes : **même note d'exactitude dans les 30 cas**. Ce contrôle est modeste : un seul
  noteur, non juriste et auteur du projet, qui avait déjà lu des avis d'IA sur au moins 5 de ces cas.
  Claude a présenté les cas, avec les règles, sans proposer de note. Le contrôle ne porte ni sur le
  fondement ni sur la justesse juridique des corrigés
  ([détail](docs/analyse-echecs.md#5-le-juge)).
- Les modèles peuvent connaître l'AI Act par leur entraînement. Le fondement et les pièges limitent
  cet effet sans l'annuler.

## Source et licences

Le code est sous licence [MIT](LICENSE). Elle ne couvre pas le corpus.

Le corpus reprend le règlement (UE) 2024/1689, © Union européenne, 1998-2026, source : EUR-Lex.

- [Version consolidée au 27 juillet 2026](https://eur-lex.europa.eu/legal-content/FR/TXT/?uri=CELEX%3A02024R1689-20260727),
  sous licence [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/deed.fr).
- [Version initiale de 2024](https://eur-lex.europa.eu/legal-content/FR/TXT/?uri=OJ%3AL_202401689)
  pour les articles 4, 57, 111 et 113, réutilisable selon la
  [notice juridique d'EUR-Lex](https://eur-lex.europa.eu/content/legal-notice/legal-notice.html).

Modifications apportées : texte découpé en passages avec identifiants et titres, mise en page,
considérants, appels de note et marques de modification retirés, exposants notés avec `^`.

Seul le Journal officiel de l'Union européenne fait foi.
