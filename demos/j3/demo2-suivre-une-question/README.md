# Démo 2 · Suivre une question de bout en bout

Jour 3, slide S23.

Deux utilisateurs posent la même question à l'assistant de maintenance. On suit cette question étape par étape : la connexion, les droits, les sources interrogées, la réponse, la trace, puis ce qui se passe quand un droit est retiré et quand une source tombe en panne.

## Matériel

| Fichier | Rôle |
|---|---|
| `preparer.py` | construit le graphe du SI dans Neo4j (GMAO, catalogue, 117 extraits), calcule les vecteurs des extraits et crée l'index vectoriel |
| `assistant.py` | l'assistant de maintenance : c'est l'application qu'on observe. Il est instrumenté avec OpenTelemetry |
| `suivre.py` | le script de la démonstration : une commande par étape |
| `../charger_gmao.py` | charge la GMAO fictive dans Postgres et crée le rôle `assistant_lecture`, en lecture seule |
| `../keycloak/atelier.json` | le domaine Keycloak « atelier » (les comptes, les rôles, la durée des jetons), importé au démarrage du conteneur |
| `../../docker-compose.yml` | Postgres, Neo4j, Keycloak et Jaeger (profil `j3`) |
| `jetons.json`, `derniere-trace.txt` | créés pendant la démonstration ; les jetons n'y sont jamais affichés |

Les deux comptes de Keycloak (mot de passe `igal-demo`) :

| Compte | Rôles | Ce qu'il peut lire |
|---|---|---|
| `technicien.atelier2` | `maintenance` | les documents de maintenance |
| `chef.equipe.atelier2` | `maintenance`, `securite` | aussi les notes de sécurité, dont NS-2026-14 |

Les interfaces : console d'administration de Keycloak, http://localhost:8080/admin (`admin` / `igal-demo`) ; Jaeger, http://localhost:16686 ; Neo4j Browser, http://localhost:7474 (`neo4j` / `igal-demo`).

## À quoi sert cette démonstration

### Le problème

Aux TP 1 et 2, l'assistant tourne sur votre poste, et c'est vous qui choisissez le profil de l'utilisateur, par une option de la commande (`--profil securite`). En production, il est branché sur le SI de l'entreprise, personne ne choisit son profil, et quatre questions se posent, celles des slides S19 à S22 :

- **Qui pose la question ?** L'assistant ne doit pas gérer lui-même des mots de passe : l'entreprise a déjà un fournisseur d'identité.
- **Qu'a-t-il le droit de lire, et qui fait respecter ce droit ?** Un technicien et un chef d'équipe habilité sécurité ne doivent pas recevoir la même réponse. Si l'on compte sur le modèle pour taire une note réservée, on n'a aucune garantie.
- **Que se passe-t-il quand un droit est retiré ?** L'effet est-il immédiat ?
- **Comment savoir ce qui s'est passé pour une question donnée ?** Quelle étape a été lente, combien de tokens, quelle source n'a pas répondu, et que dit la réponse dans ce cas.

### La démarche

On prend une seule question, « La rame 12 peut-elle reprendre le service ? », et on la suit de bout en bout. Sa réponse complète tient dans trois sources : la GMAO (l'ordre de travail OT-2026-0871 est reporté, le capteur de l'essieu 4 est du lot 2025-11), le rapport RI-2026-0871, et la note de sécurité NS-2026-14, qui impose un capteur du lot 2026-03 et un essai au banc avant la remise en service. La note est réservée au personnel habilité sécurité : c'est elle qui fait la différence entre les deux comptes.

| Étape | Ce qu'on fait | La question à laquelle elle répond |
|---|---|---|
| 0. Préparer | on démarre les services, on charge la GMAO, on construit le graphe du SI | |
| 1. Connexion | les deux comptes se connectent à Keycloak | qui pose la question ? |
| 2. Le jeton | on décode le jeton du technicien | d'où viennent les droits ? |
| 3. La même question, deux réponses | chacun pose la question de la rame 12 | qui applique les droits, et où ? |
| 4. Un droit retiré | on retire l'habilitation sécurité au chef d'équipe | quand le retrait prend-il effet ? |
| 5. La trace | on lit la trace de la dernière question | que s'est-il passé, étape par étape ? |
| 6. La GMAO en panne | on arrête Postgres et on repose la question | que fait l'assistant quand une source manque ? |

### Les outils de la démonstration

| Outil | Ce que c'est |
|---|---|
| Keycloak | un fournisseur d'identité : il connaît les comptes et leurs rôles, il vérifie le mot de passe, et il remet un jeton à l'application |
| Jeton | un petit document signé par Keycloak, à durée de vie courte. Il dit qui est l'utilisateur et quelles sont ses habilitations. L'application vérifie la signature : elle n'a pas à croire l'utilisateur sur parole |
| OpenTelemetry | le standard ouvert des traces. Une trace est la liste des étapes d'une question, chacune avec son début, sa durée et quelques attributs ; une étape s'appelle un span |
| Jaeger | l'outil qui reçoit les traces et les affiche |

## Comment l'assistant répond

```
question                    sub et habilitations, lus dans le jeton
  verifier le jeton         signature (clés publiques de Keycloak), émetteur, audience, expiration
  reperer les entites       le modèle relève « rame 12 » (sortie structurée)    } en parallèle
  embeddings                le vecteur de la question                            }
  gmao                      Postgres, rôle assistant_lecture                     }
  parcourir le graphe       la requête de S14, filtre des droits dans le chemin  } en parallèle
  recherche vectorielle     l'index vectoriel de Neo4j, filtre dans l'index      }
  chat                      la réponse, en flux, avec le prompt du jour 2
```

Chaque ligne est une étape de l'assistant, et un span dans la trace :

1. Il vérifie le jeton. Un jeton faux, expiré ou destiné à une autre application est refusé avant toute recherche.
2. Il prépare la recherche, trois choses en même temps : le modèle relève les identifiants cités dans la question (ici « rame 12 »), la question est transformée en vecteur, et la GMAO est lue.
3. Il cherche les extraits, deux recherches en même temps : le graphe, en partant de la rame 12 et en suivant les liens jusqu'à trois sauts ; et la recherche vectorielle du jour 2. Les deux portent le filtre des droits.
4. Il donne au modèle la question, les données de la GMAO et les extraits retenus, et le modèle rédige la réponse.

Les habilitations du jeton (`maintenance`, `securite`) sont traduites en droits du corpus (`maintenance`, `sécurité`) et passées telles quelles aux deux requêtes Neo4j (`REQUETE_GRAPHE` et `REQUETE_VECTEURS` dans `assistant.py`). Le graphe garde le meilleur extrait de chaque document atteint, puis les plus proches de la question (6 au total) ; la recherche vectorielle en ajoute 4.

## Étape 0 · Préparer l'environnement

Il faut Docker Desktop lancé et une clé dans `demos/.env` (voir « Mise en route » dans `demos/README.md`).

```bash
cd demos
docker compose --profile j3 up -d      # Postgres, Neo4j, Keycloak, Jaeger
cd j3
uv run charger_gmao.py                 # la GMAO fictive, et le rôle assistant_lecture
cd demo2-suivre-une-question
uv run preparer.py                     # le graphe du SI et l'index vectoriel dans Neo4j
```

Ce que cela met en place :

- **Postgres, avec la GMAO.** L'assistant la lit avec le rôle `assistant_lecture`, qui ne peut que lire : c'est son identité de service (slide S20).
- **Neo4j, avec le graphe du SI.** `preparer.py` le construit sans aucun appel au modèle de langage : les rames, les ordres de travail, les capteurs et les lots viennent des tables de la GMAO ; les documents et les 117 extraits du jour 2 viennent du catalogue, avec leur statut et leurs droits ; chaque extrait est relié à ce qu'il cite, par les identifiants. C'est ce que vous faites aux TP 1 et 2.
- **L'index vectoriel, dans Neo4j.** `preparer.py` calcule le vecteur de chaque extrait (environ 40 000 tokens, moins d'un centime) et crée l'index.
- **Keycloak**, avec le domaine « atelier » et ses deux comptes, et **Jaeger**, qui attend les traces.

Les commandes ci-dessous portent `--live` : le script interroge réellement les services et le modèle. Sans `--live` (`python3 suivre.py question`), il rejoue la dernière sortie enregistrée, s'il y en a une.

## Étape 1 · Deux utilisateurs se connectent

```bash
uv run suivre.py connexion --live
```

**Ce que fait le script.** Il demande à Keycloak une connexion pour chaque compte et affiche un lien et un code (c'est le flux « device » d'OAuth). Le code n'est pas un mot de passe : il désigne la demande de connexion, et le lien le contient déjà. La connexion elle-même se fait dans le navigateur, sur la page de Keycloak, avec le mot de passe `igal-demo` pour les deux comptes :

- ouvrir le premier lien et se connecter en `technicien.atelier2` ;
- ouvrir le second dans une fenêtre de navigation privée, et se connecter en `chef.equipe.atelier2`. Dans la même fenêtre, Keycloak reprendrait la session du premier compte : c'est le principe du SSO.

Une fois la connexion faite, Keycloak remet un jeton à l'assistant.

**Ce qu'il faut comprendre.** L'assistant ne voit jamais le mot de passe : il est saisi chez Keycloak. L'assistant reçoit un jeton, valable 5 minutes, qui porte les habilitations de l'utilisateur.

## Étape 2 · Le jeton

```bash
uv run suivre.py jeton --live
```

**Ce que fait le script.** Il décode le jeton du technicien et affiche ce qu'il contient :

| Champ | Ce qu'il dit |
|---|---|
| `iss` | l'émetteur : le Keycloak qui a signé le jeton |
| `aud` | l'audience : l'application à qui le jeton est destiné, ici l'assistant |
| `sub` | l'identifiant de l'utilisateur : une suite de caractères, pas un nom |
| `habilitations` | ses rôles : `maintenance` pour le technicien |
| `iat`, `exp` | l'heure d'émission et l'heure d'expiration |

Puis le filtre qui en sort : `droits IN ['maintenance']`.

**Ce qu'il faut comprendre.** Les droits ne sont demandés ni à l'utilisateur ni au modèle : ils sont lus dans un document signé. Et ils deviennent une condition de requête, pas une phrase dans le prompt.

## Étape 3 · La même question, deux réponses

```bash
uv run suivre.py question --live
```

**Ce que fait le script.** Il pose « La rame 12 peut-elle reprendre le service ? » avec le jeton du technicien, puis avec celui du chef d'équipe. Pour chacun, il affiche : le jeton vérifié et le filtre appliqué, les entités repérées, ce qui a été lu dans la GMAO, les documents atteints par le graphe, les extraits donnés au modèle, la réponse, les tokens.

**Ce qu'on voit.**

- Les entités repérées et les données de la GMAO sont les mêmes pour les deux.
- Le graphe n'atteint NS-2026-14 que pour le chef d'équipe. La note est à trois sauts de la rame : rame 12, capteur de l'essieu 4, lot 2025-11, note.
- La réponse du chef parle du capteur du lot 2026-03 et de l'essai au banc. Celle du technicien n'en parle pas.

**Où est le filtre.** Dans `assistant.py`, à deux endroits :

- dans la requête du graphe : `NONE(n IN nodes(chemin) WHERE … NOT n.droits IN $habilitations)`. Un chemin qui passe par un document que l'utilisateur ne peut pas lire est écarté en entier ;
- dans la recherche vectorielle : `SEARCH … WHERE e.droits IN $habilitations`. Le filtre s'applique dans l'index : les extraits rendus sont tous lisibles par l'utilisateur.

**Ce qu'il faut comprendre.** Le modèle n'y est pour rien. Il ne « choisit » pas de taire la note au technicien : il ne la reçoit pas. C'est l'application qui applique les droits, dans la requête envoyée à la base.

## Étape 4 · Un droit retiré

```bash
uv run suivre.py retirer --live
```

**Ce que fait le script.** Quatre choses, dans l'ordre :

1. il renouvelle le jeton du chef d'équipe, pour qu'il reste valable pendant toute l'étape ;
2. il retire le rôle `securite` au chef d'équipe dans Keycloak, par l'API d'administration. C'est le même réglage que dans la console : Users, `chef.equipe.atelier2`, Role mapping ;
3. il repose la question avec le jeton en cours ;
4. il renouvelle le jeton, puis repose la question.

**Ce qu'on voit.** Au point 3, la note est encore dans la réponse : le jeton en cours porte toujours `securite`. Au point 4, le nouveau jeton ne l'a plus, et la note disparaît.

**Ce qu'il faut comprendre.** Un droit retiré prend effet au renouvellement du jeton, pas avant. Le délai entre le retrait et son effet est la durée de vie du jeton : `accessTokenLifespan`, 300 secondes, dans `atelier.json`. C'est un réglage à décider : plus le jeton vit longtemps, plus un droit retiré reste utilisable.

## Étape 5 · La trace

```bash
uv run suivre.py trace --live
```

Cette étape lit la trace de la dernière question posée : il faut avoir lancé l'étape 3 ou l'étape 4 avant. Sinon le script s'arrête sur « aucune trace : posez d'abord une question ».

**Ce que fait le script.** Il lit dans Jaeger la trace de la dernière question et l'affiche en cascade dans le terminal : un span par étape, avec sa durée. Puis il donne le lien vers la même trace dans Jaeger.

**Ce qu'on voit, dans Jaeger.**

- Les étapes qui se recouvrent sont celles qui tournent en parallèle.
- Les appels au modèle font l'essentiel de la durée.
- Le span `chat` porte les attributs `gen_ai.*` : le modèle appelé, les tokens d'entrée et de sortie.
- Les deux spans Neo4j portent le filtre des droits qui a été appliqué.
- La racine porte `user.id`, qui est le `sub` du jeton, et aucun texte de question.

**Ce qu'il faut comprendre.** Une trace par question dit quelle étape a pris du temps, ce qu'elle a coûté et avec quels droits elle a tourné. Elle ne contient ni la question ni la réponse : enregistrer ce texte est un choix à part, à justifier (slide S22).

## Étape 6 · La GMAO en panne

```bash
(cd ../.. && docker compose stop postgres)
uv run suivre.py panne --live
(cd ../.. && docker compose start postgres)
```

**Ce que fait le script.** Il vérifie que Postgres est bien arrêté, repose la question du chef d'équipe, puis affiche la trace.

**Ce qu'on voit.**

- Dans la trace, le span `gmao` est en erreur ; les autres sont normaux. Keycloak et Neo4j ne dépendent pas de ce Postgres : seule la GMAO manque.
- La réponse commence par un avertissement écrit par l'application : la GMAO n'a pas pu être consultée, l'état actuel de la rame n'est pas vérifié.
- Le modèle a reçu la même information, et ne déduit pas l'état de la rame des documents.

**Ce qu'il faut comprendre.** Une source en panne ne doit ni bloquer l'assistant ni passer inaperçue. La réponse dit ce qui manque : elle ne fait pas semblant d'être complète.

## Après la démonstration

```bash
uv run suivre.py retablir --live     # rend le rôle securite au chef d'équipe
```

## Ce que l'architecte retient

- Les droits viennent du jeton, et c'est l'application qui les applique, dans la requête envoyée à la base : le modèle ne voit que les extraits que l'utilisateur a le droit de lire.
- Un droit retiré prend effet au renouvellement du jeton : la durée de vie du jeton est le délai accepté.
- Une trace par question montre la durée de chaque étape, les tokens, et la source qui manque. Une source en panne se dit dans la réponse.
- Deux limites de la démonstration, à connaître. La GMAO est lue par un compte de service commun, sans filtre par utilisateur : à ajouter si ses lignes sont sensibles. Et une citation présente n'est pas une citation fidèle : la démonstration compte les citations, elle ne vérifie pas chaque affirmation.

## Bon à savoir

- **Jetons de 5 minutes.** Si un jeton a expiré avant une question, le script le renouvelle, comme le ferait l'application, et le dit. Si la session Keycloak a expiré (1 heure sans activité), relancer `connexion`.
- **Sans navigateur.** `uv run suivre.py connexion --live --mot-de-passe` connecte les deux comptes directement, pour un essai rapide.
- **Où partent les données.** Le modèle et les embeddings passent par OpenRouter (`OPENROUTER_API_KEY`). Dans Jaeger, `gen_ai.provider.name` vaut `openrouter` : la trace montre l'intermédiaire.
- **Neo4j 2026.10.** La recherche vectorielle passe par la clause `SEARCH`. Pour filtrer dans l'index, `droits` et `statut` doivent être déclarés dans l'index (`WITH [e.droits, e.statut]`, dans `preparer.py`).
- **La rame 27.** `preparer.py` signale une citation de la rame 27 dans RI-2026-0874 : c'est l'incohérence du jour 2 (la GMAO dit rame 7). Elle n'est pas reliée au graphe.
- **Coût.** Par question, deux appels au modèle et un embedding ; toute la démonstration, une dizaine de questions, coûte quelques centimes.
