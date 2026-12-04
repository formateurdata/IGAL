# Démo 1 · Un graphe extrait par un LLM

Jour 3, slide S10.

On donne six documents de maintenance à un modèle de langage, on lui demande d'en tirer un graphe, puis on vérifie ce graphe contre la GMAO.

**Ce n'est pas la méthode que le cours retient pour construire le graphe.** Le graphe des TP est construit par un programme, à partir des tables de la base, sans aucun appel à un modèle. Cette démonstration essaie l'autre méthode, celle qui fait appel à un LLM, pour voir ce qu'elle donne et ce qu'elle coûte : on saura ainsi dans quel cas elle se justifie.

## Matériel

| Fichier | Rôle |
|---|---|
| `graphe_llm.py` | le script de la démonstration : cinq étapes, une commande par étape |
| `../../../tps/j2-corpus/documents/` | les six documents donnés au modèle : deux rapports d'intervention (RI-2026-0871, RI-2026-0874), deux notes de sécurité (NS-2026-14, NS-2025-31), deux retours d'expérience (REX-2025-07, REX-2026-02) |
| `../charger_gmao.py` | charge la GMAO fictive dans Postgres : c'est la référence à laquelle on compare le graphe |
| service `neo4j-llm` de `../../docker-compose.yml` | une base Neo4j à part, qui reçoit le graphe produit par le modèle. Neo4j Browser : http://localhost:7475 (`neo4j` / `igal-demo`) ; connexion `bolt://localhost:7688` |
| `derniere-extraction.json` | écrit par l'étape `extraire`, relu par l'étape `cout` |

## À quoi sert cette démonstration

### Le problème

La question du jour est : « La rame 12 peut-elle reprendre le service ? » Sa réponse n'est dans aucun document pris seul. Il faut suivre des liens : la rame 12 a un ordre de travail, cet ordre renvoie à un rapport, le rapport parle d'un capteur, ce capteur vient d'un lot de fabrication, et ce lot est visé par une note de sécurité.

Un graphe range ces liens : des nœuds (la rame, l'ordre de travail, le capteur, le lot, la note) et des relations entre eux. Encore faut-il le construire. La slide S7c donne trois façons :

1. lire les tables du SI, où ces liens existent déjà ;
2. repérer les identifiants écrits dans les textes (« OT-2026-0871 », « NS-2026-14 ») ;
3. donner les documents à un LLM, qui rend les nœuds et les relations.

| Façon | Qui construit | Appels à un LLM | Où on la voit |
|---|---|---|---|
| 1. Les tables du SI | un programme, en SQL | aucun | TP 1 |
| 2. Les identifiants dans les textes | un programme, par une expression régulière | aucun | TP 1 |
| 3. Un LLM | le modèle, document par document | un par document | cette démonstration |

Le cours retient les deux premières. La troisième est pourtant la plus tentante : aucune table à connaître, aucune règle à écrire, le modèle lit le texte et fait le travail. Avant de s'en servir, un architecte doit savoir trois choses :

- le graphe rendu par le modèle est-il propre, ou la même rame y figure-t-elle sous plusieurs noms ?
- dit-il vrai, quand on le compare au SI ?
- combien coûte-t-il, en temps et en argent ?

### La démarche

On fait l'essai sur six documents, et on compare le résultat à la GMAO. La GMAO sert de référence : c'est elle qui sait quelle rame porte quel capteur, et depuis quand.

| Étape | Ce qu'on fait | La question à laquelle elle répond |
|---|---|---|
| 0. Préparer | on démarre les bases et on charge la GMAO | |
| 1. Extraire | le modèle lit les six documents et rend des entités et des relations ; on les charge dans Neo4j | que rend le modèle ? |
| 2. Regarder le graphe | on compte les nœuds et les relations, on affiche le graphe | à quoi ressemble le résultat ? |
| 3. Chercher les doublons | on cherche la même chose écrite sous plusieurs noms | le graphe est-il propre ? |
| 4. Vérifier huit faits | on cherche huit faits dans le graphe, puis dans la GMAO | le graphe dit-il vrai ? |
| 5. Compter le coût | tokens, durée et prix de l'extraction, face à la lecture des tables | combien cela coûte-t-il ? |

La section « Compter le coût » mesure donc le coût de la troisième façon seulement. Le graphe du TP 1, qui suit, est construit depuis les tables : il ne demande aucun appel au modèle et ne coûte aucun token.

## Étape 0 · Préparer l'environnement

Il faut Docker Desktop lancé et une clé dans `demos/.env` (voir « Mise en route » dans `demos/README.md`).

```bash
cd demos
docker compose --profile j3 up -d      # les services du jour 3, dont Postgres
docker compose up -d neo4j-llm         # la base Neo4j de cette démo (une trentaine de secondes)
cd j3
uv run charger_gmao.py                 # la GMAO fictive dans Postgres
cd demo1-graphe-par-un-llm
```

Ce que cela met en place :

- **Postgres, avec la GMAO.** Quatre tables : les rames, les ordres de travail, les capteurs posés, les lots. C'est le SI de l'exploitant, la source à laquelle on se fie.
- **Une base Neo4j vide, `neo4j-llm`.** Elle ne reçoit que le graphe produit par le modèle. Elle est séparée de la base Neo4j de la démo 2 et des TP pour qu'on ne mélange jamais un graphe à vérifier avec le graphe construit depuis le SI.

Les commandes ci-dessous portent `--live` : le script appelle réellement le modèle et interroge les bases. Sans `--live` (`python3 graphe_llm.py extraire`), il rejoue la dernière sortie enregistrée, s'il y en a une dans `enregistrements/`.

## Étape 1 · Extraire

```bash
uv run graphe_llm.py extraire --live
```

**Ce que fait le script.** Il envoie chaque document au modèle, six appels en parallèle. Avec le texte, le modèle reçoit une consigne qui décrit le graphe attendu : c'est le modèle de graphe de la slide S7.

| Cinq types d'entités | Cinq relations, dans ce sens |
|---|---|
| Rame | Rame `A_POUR_OT` OrdreTravail |
| OrdreTravail | OrdreTravail `DOCUMENTE_PAR` Document |
| Document | Rame `PORTE` Capteur |
| Capteur | Capteur `DU_LOT` Lot |
| Lot | Document `VISE` Lot |

La réponse est une sortie structurée, validée par Pydantic (`responses.parse`, comme au jour 1) : une liste d'entités (un type, un nom) et une liste de relations (une source, un type, une cible). Le modèle ne peut rien répondre d'autre.

Le script charge ensuite le résultat dans Neo4j tel qu'il est : un nœud par nom différent, comme le ferait un `MERGE` sur le nom (slide S8).

**Ce qu'on voit.** Un tableau, une ligne par document : nombre d'entités, nombre de relations, tokens en entrée et en sortie, durée. Puis le détail de ce que le modèle a tiré du rapport RI-2026-0871.

**Ce qu'il faut comprendre.** Le schéma garantit la forme, pas le contenu. Chaque entité a bien un type autorisé et un nom ; rien ne dit que le nom est le bon, ni que la relation existe.

## Étape 2 · Regarder le graphe

```bash
uv run graphe_llm.py graphe --live
```

**Ce que fait le script.** Il compte, dans la base `neo4j-llm`, les nœuds par type et les relations par type.

Pour voir le graphe, ouvrir Neo4j Browser (http://localhost:7475) et lancer :

```cypher
MATCH (n)-[r]->(m) RETURN n, r, m
```

**Ce qu'il faut comprendre.** À première vue, le graphe est riche, et il a été obtenu sans écrire une seule règle. C'est ce qui rend la méthode séduisante. Les deux étapes suivantes regardent de plus près.

## Étape 3 · Chercher les doublons

```bash
uv run graphe_llm.py doublons --live
```

**Ce que fait le script.** Pour chaque nœud, il calcule une clé de comparaison (la fonction `cle()`) : « Rame 12 », « rame 12 » et « R12 » donnent la même clé, « rame 12 ». Cette clé est calculée par l'application, pas par le modèle. Les nœuds qui partagent une clé sont la même chose écrite de plusieurs façons : des doublons.

**Ce qu'on voit.**

- Les doublons, regroupés par clé : par exemple « CV2210 » et « CV-2210 », « Rame 12 » et « rame 12 », ou un document cité avec et sans sa version. Leur nombre dépend du modèle et du tirage : un passage peut n'en produire aucun.
- Les capteurs. Les documents écrivent « capteur CV-2210 » : c'est la référence du modèle de capteur, pas un numéro de série. Le modèle de langage ne peut donc pas savoir quel capteur est lequel. Il crée un seul nœud « CV-2210 », qui se retrouve relié à plusieurs rames.

**Ce qu'il faut comprendre.** Un doublon coupe un chemin : si « Rame 12 » et « rame 12 » sont deux nœuds, une partie des liens de la rame 12 part de l'un, le reste de l'autre, et une question qui suit les liens ne trouve qu'une partie de la réponse. Les capteurs fusionnés font l'erreur inverse : ils relient des rames qui n'ont rien en commun.

## Étape 4 · Vérifier huit faits contre la GMAO

```bash
uv run graphe_llm.py faits --live
```

**Ce que fait le script.** Il cherche huit faits dans le graphe produit par le modèle (en Cypher), puis les mêmes dans la GMAO (en SQL), et affiche les deux réponses côte à côte.

| Fait | Ce que dit la GMAO | Ce que ce fait met à l'épreuve |
|---|---|---|
| 1. La rame 12 a pour OT OT-2026-0871 | oui | un lien écrit en clair dans le rapport |
| 2. OT-2026-0871 est documenté par RI-2026-0871 | oui | un lien écrit en clair dans le rapport |
| 3. Le capteur de la rame 12 est du lot 2025-11 | oui (S-2511-003, essieu 4) | un lien que le rapport ne donne pas : il faut le lire dans la note |
| 4. NS-2026-14 vise le lot 2025-11 | absent des tables : seule la note le dit | ce que le texte sait et que le SI ignore |
| 5. La rame de OT-2026-0874 | rame 7 (le rapport écrit « rame 27 ») | une erreur dans un document |
| 6. La rame 9 porte un capteur du lot 2025-11 | non : capteur remplacé par un lot 2026-03 le 10/11/2026 (OT-2026-0866), après la note | un changement postérieur au document |
| 7. Les rames qui portent un capteur du lot 2025-11 | 4, 12, 15 | la même chose, sur une liste |
| 8. Un même capteur sur plusieurs rames | non : 72 capteurs, 72 numéros de série | les capteurs fusionnés de l'étape 3 |

**Ce qu'il faut comprendre.**

- Le fait 4 est le bon usage de la méthode : la note de sécurité dit quel lot elle vise, et aucune table ne le dit. Pour un texte sans structure, quand le SI n'a pas l'information, l'extraction par un LLM a sa place.
- Les faits 5 à 7 montrent sa limite : le graphe reprend l'erreur d'un document (rame 27) et ignore ce qui a changé depuis sa publication (le capteur de la rame 9 a été remplacé). Un document dit ce qui était vrai le jour où il a été écrit ; la GMAO dit ce qui est vrai aujourd'hui.
- Le fait 8 vient des documents eux-mêmes, quel que soit le modèle : sans numéro de série dans le texte, personne ne peut distinguer les capteurs.

## Étape 5 · Compter le coût

```bash
uv run graphe_llm.py cout --live
```

**Ce que fait le script.** Il additionne les tokens, la durée et le coût de l'extraction de l'étape 1, au prix publié par OpenRouter pour le modèle utilisé. À côté, il lit les quatre tables de la GMAO et mesure le temps que cela prend. Puis il extrapole à 2 000 documents, l'hypothèse de la slide S25.

**Ce qu'il faut comprendre.** Lire les tables ne coûte aucun token et prend quelques millisecondes. L'extraction se paie pour chaque document, et se paie de nouveau à chaque nouvelle version d'un document. Et après l'avoir payée, il reste à faire le travail des étapes 3 et 4 : dédoublonner et vérifier.

## Après la démonstration

```bash
(cd ../.. && docker compose stop neo4j-llm)    # le graphe reste dans le volume, la mémoire est libérée
```

## Ce que l'architecte retient

L'extraction d'un graphe par un LLM a sa place pour des textes sans structure, quand aucune table n'existe. Mais elle se vérifie (doublons, relations inventées, liens que le texte ne dit pas) et elle se paie, à chaque nouvelle version d'un document. Quand le SI a la table, on lit la table.

## Bon à savoir

- **Le résultat change d'un passage à l'autre.** Le nombre d'entités, les doublons et les relations fausses dépendent du modèle et du tirage. Les écarts des faits 5, 6 et 8, eux, viennent des documents : un autre modèle ne les corrige pas.
- **Deux bases Neo4j.** L'édition Community de Neo4j n'accepte qu'une base par serveur : le graphe produit par le modèle vit donc dans un second conteneur, `neo4j-llm`. `docker compose --profile j3 up -d` ne l'allume pas ; il occupe environ 1,3 Go de mémoire, seulement le temps de la démonstration.
- **Le modèle et les prix.** Les appels passent par OpenRouter (`OPENROUTER_API_KEY`), avec le modèle `MODELE` de `demos/.env`. L'étape `cout` lit les prix publiés par OpenRouter ; `PRIX_ENTREE` et `PRIX_SORTIE` dans `demos/.env` les remplacent.
