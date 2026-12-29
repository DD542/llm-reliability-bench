# Analyse des échecs

Évaluation des 28 et 29 décembre 2026 : 60 questions, 5 passages, trois versions de l'assistant.
Les réponses et les notes citées sont dans `results/`, et les tableaux d'écarts dans
[`results/comparison.md`](../results/comparison.md). Le classement des causes a été fait à la lecture
des réponses, avec l'aide d'une IA, sans seconde relecture humaine.

## 1. Pourquoi `baseline` se trompe

Sur 300 réponses, 71 sont fausses.

| Cause | Réponses | Questions concernées |
|---|---|---|
| Format invalide : aucune réponse exploitable | 29 | 25 questions différentes |
| La recherche ne trouve pas tous les passages nécessaires | 18 | `rep-28`, `amb-01`, `amb-03`, `amb-05` |
| La réponse est juste mais omet un fait exigé que la question ne demandait pas explicitement | 10 | `rep-21`, `rep-37`, `rep-39` |
| Confusion entre la version de 2024 et la version en vigueur, ou refus de trancher | 9 | `con-01`, `con-02`, `con-03` |
| Refus de répondre au lieu de corriger une information fausse | 4 | `con-04` |
| Mauvaise lecture des passages | 1 | `amb-04` |

**Recherche.** À « Quelle est l'amende maximale prévue ? » (`amb-03`), l'assistant répond cinq fois
que les passages ne donnent aucun montant. C'est exact pour les passages reçus : aucun des trois
paragraphes qui fixent les plafonds n'y figurait. L'assistant se comporte bien, la recherche échoue.

**Ancienne version.** À « Les entreprises doivent-elles garantir un niveau suffisant de maîtrise de
l'IA à leur personnel ? » (`con-03`), l'assistant présente cinq fois l'obligation de 2024 comme
actuelle, alors que le passage porte la mention « version initiale ». C'est l'erreur la plus
dangereuse du jeu : la réponse est affirmée, citée mot pour mot, et périmée.

**Information fausse.** « Puisque l'amende maximale pour une pratique interdite est de 20 millions
d'euros… » (`con-04`) : l'assistant refuse quatre fois de répondre, alors qu'il a reçu le passage qui
fixe le plafond à 35 millions.

**Exigence du corrigé.** À « Un système d'IA qui évalue la solvabilité d'un particulier est-il classé à
haut risque ? » (`rep-21`), l'assistant répond oui, ce qui est juste. Le corrigé exige aussi l'annexe III
et l'exception sur la fraude. Ces critères ont été fixés avant l'évaluation et n'ont pas été
assouplis. La [partie 6](#6-les-règles-de-notation-discutables) mesure leur effet.

## 2. Pourquoi `verified` fait moins bien

Son premier appel est identique à celui de `baseline`. La relecture a modifié 44 réponses, et 31 y ont
perdu les faits attendus. L'abstention à tort passe de 2 % à 15 %.

Exemple, `rep-07` : la première réponse donne le bon plafond d'amende, mais la relecture la
rejette. L'assistant s'abstient aux cinq passages.

Le contrôle est trop radical : il supprime une réponse juste parce que sa citation est incomplète.

## 3. Pourquoi l'avance de `repaired` n'est pas une amélioration

`repaired` affiche 62 % de constance contre 47 % pour `baseline`. Cet écart vient des formats
invalides, 13 contre 29, et non de la méthode :

- Tous ces formats invalides sauf un surviennent au premier appel, dont la consigne est la même dans
  les trois versions.
- La relecture n'a changé le texte que de 12 réponses sur 237, et seulement en retirant des
  affirmations. Elle ne peut donc pas produire ce gain de constance.
- Les 15 questions que `repaired` gagne en constance étaient toutes perdues par `baseline` à cause
  d'un format invalide. Sans ces réponses, `repaired` ne gagne aucune question et en perd six.
- Sur les 29 questions sans aucun format invalide dans les deux versions, `baseline` est constante sur
  23 et `repaired` sur 22.

La réparation n'améliore pas non plus le fondement : 78 % contre 80 %. Quand elle réécrit les
citations, elle les raccourcit plus souvent (113 affirmations) qu'elle ne les allonge (49). Elle
retire parfois un élément utile que la première citation contenait, comme « en cas de décès d'une
personne » dans `amb-02`.

## 4. Les formats invalides

62 réponses sur 900 : 57 sont vides et 5 ont une structure incorrecte. Le mode de sortie structurée
utilisé est pourtant [présenté par Groq](https://console.groq.com/docs/structured-outputs) comme ne
produisant jamais de format invalide. La cause n'est pas établie. Une limite de longueur est peu
probable, car la plupart de ces appels s'arrêtent trop tôt.

Elles comptent comme des échecs, car un utilisateur n'aurait rien reçu. Elles pèsent lourd : une seule
suffit à faire perdre la constance d'une question.

Quatorze autres appels ont produit un raisonnement sans réponse finale. L'outil les a classés en erreurs
techniques et relancés, alors qu'ils auraient dû compter comme des échecs. `results/comparison.md`
donne aussi les scores avec ces 14 cas en échec : les conclusions ne changent pas.

## 5. Le juge

- **Stable :** quand la même réponse à la même question revient mot pour mot, le juge lui donne toujours
  la même note d'exactitude (77 groupes, 264 notes). Pour le fondement, 2 groupes sur 83 reçoivent des
  notes différentes.
- **Sévère sur le fondement :** il refuse par exemple « l'année précédente » là où le texte dit
  « l'exercice précédent ». Le fondement réel est sans doute un peu plus haut que mesuré.
- **D'accord avec une notation humaine sur 30 réponses**, pour l'exactitude seulement.

**Notation humaine.** L'auteur du dépôt a noté 30 réponses, une par question
([feuille remplie](../evaluation-humaine/notation-humaine.xlsx)). Le tirage est aléatoire et contient
volontairement 12 réponses jugées fausses, soit 40 %, contre 13 % parmi les 644 réponses notées par le
juge.

| Note du juge | Réponses | Même note humaine |
|---|---|---|
| Juste | 18 | 18 |
| Fausse | 12 | 12 |

Ce que ce résultat ne montre pas :

- 30 cas sans désaccord restent compatibles avec un taux de désaccord allant jusqu'à 12 % environ
  (IC 95 %).
- L'auteur n'est pas juriste et n'a pas vérifié les corrigés un par un : le contrôle porte sur
  l'application des règles, pas sur leur justesse juridique.
- La notation n'est pas entièrement à l'aveugle. L'auteur avait déjà lu des avis d'IA sur au moins cinq
  cas (n° 1, 5, 8, 10 et 22) et connaissait les résultats globaux. Sur les 25 autres, l'accord est
  aussi complet.
- Claude a présenté les cas par groupes de cinq, avec la règle à vérifier, sans proposer de note ni
  révéler celles des IA. Cette présentation a pu orienter l'attention.
- Le fondement n'a pas été contrôlé à la main.

**Second avis d'une IA.** Un agent Claude neuf a noté les mêmes 30 réponses avec les règles
rappelées dans [`second-avis-ia/`](../second-avis-ia/). Il n'a vu aucune note du juge sur ces cas, mais il
connaissait les résultats globaux de l'évaluation. Il donne la même note que le juge dans les 30 cas.

Cet avis pèse moins que la notation humaine : Claude a aidé à concevoir le banc, les questions et les
corrigés, et deux IA peuvent partager les mêmes erreurs.

Une première notation par Claude, qui avait déjà lu une partie des notes du juge, donnait 29 accords sur
30. Le désaccord portait sur `con-02`, que le nouvel agent classe aussi en cas limite : l'assistant
répond « ne sont applicables qu'à partir du 2 août 2028 » sans dire que la date de 2027 est fausse.

## 6. Les règles de notation discutables

Le second avis a fait ressortir cinq réponses dont la note se discute :

| Question | Ce que dit l'assistant | Pourquoi la réponse est comptée fausse |
|---|---|---|
| `rep-21` | Le système est à haut risque | Il manque l'annexe III et l'exception sur la fraude |
| `rep-37` | L'entreprise devient fournisseur | Il manque les obligations de l'article 16 |
| `rep-39` | La documentation est établie avant la mise sur le marché | Il manque la tenue à jour |
| `con-05` | Les journaux se gardent au moins six mois | Elle ne dit pas que les dix ans sont faux |
| `con-02` | Les obligations s'appliquent à partir du 2 août 2028 | Elle ne dit pas que 2027 est faux |

Les notes et les corrigés sont restés inchangés. Assouplir une règle après avoir vu les résultats
permettrait de choisir celle qui arrange. Ce choix a été fait avec l'aide d'une IA. La notation humaine,
faite ensuite avec les règles d'origine, compte aussi ces cinq réponses fausses. Son commentaire sur
`rep-21` défend même le corrigé : sans l'exception, on pourrait croire qu'un outil antifraude est
concerné.

`scripts/sensitivity.py` recalcule les scores avec des règles plus souples, à partir des notes déjà
enregistrées. Chaque case donne l'exactitude, puis la constance.

| Règles | `baseline` | `verified` | `repaired` |
|---|---|---|---|
| Celles de l'évaluation | 76 % / 47 % | 69 % / 40 % | 79 % / 62 % |
| Détails non demandés facultatifs (`rep-21`, `rep-37`, `rep-39`) | 80 % / 52 % | 71 % / 42 % | 83 % / 67 % |
| Correction implicite acceptée (questions contradictoires) | 77 % / 47 % | 69 % / 40 % | 80 % / 62 % |
| Les deux | 81 % / 52 % | 72 % / 42 % | 84 % / 67 % |

Les conclusions tiennent dans les quatre cas : `verified` reste nettement derrière `baseline` (p entre
0,011 et 0,027) et l'avance de `repaired` n'est jamais significative (p entre 0,19 et 0,41). La
troisième ligne est un maximum, car elle accepte aussi des réponses à `con-01` qui donnent les deux
dates sans dire laquelle s'applique.

## 7. Ce qu'il faudrait faire ensuite

1. Gérer les réponses vides, par exemple avec une seule relance, et mesurer combien il en reste.
2. Améliorer la recherche : 18 des 42 erreurs hors format viennent d'elle.
3. Écarter du contexte les articles périmés quand la version en vigueur est présente.

Ces pistes viennent des échecs observés ici. Il faudrait les évaluer sur de nouvelles questions.
