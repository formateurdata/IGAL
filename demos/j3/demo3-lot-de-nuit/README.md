# Démo 3 · Le lot de nuit

Jour 3, slide S31.

On enrichit les 117 extraits du jour 2 avec des synonymes du métier. Ce travail n'est pas urgent : on l'envoie au modèle en un seul lot de requêtes, traité dans les 24 heures à prix réduit. Puis on mesure si la recherche s'en trouve meilleure.

Dans cette démonstration, « lot » désigne un lot de requêtes envoyé à l'API (« batch » en anglais), sans rapport avec les lots de fabrication des capteurs.

## Matériel

| Fichier | Rôle |
|---|---|
| `lot_de_nuit.py` | le script de la démonstration : une commande par étape |
| `../../../tps/j2-tp1-du-document-aux-extraits/extraits.jsonl` | les 117 extraits du jour 2, à enrichir |
| `../../../tps/j2-corpus/questions_reference.json` | Q5 et les autres questions de référence, avec leur preuve |
| `lot/requetes.jsonl` | écrit par l'étape `envoyer` : une requête par extrait |
| `lot/lot.json` | la fiche du lot rendue par l'API : identifiant, statut, horaires, nombre de requêtes réussies, hébergeur, montant débité |
| `lot/reponses.jsonl`, `lot/erreurs.jsonl` | écrits par l'étape `etat`, une fois le lot terminé : une réponse par extrait |

## À quoi sert cette démonstration

### Le problème

Deux problèmes se rencontrent ici.

**Le premier vient du jour 2.** La question Q5 est : « Les plaquettes de frein sont usées : à partir de quelle épaisseur faut-il les changer ? » Le technicien dit « plaquettes ». Le corpus, lui, dit « garnitures ». La recherche par mots (BM25) ne peut pas rapprocher deux mots différents : quand la question n'emploie pas les mots de la preuve, la preuve sort loin dans le classement. Une idée simple : demander à un LLM, pour chaque extrait, les mots qu'un technicien emploierait et que l'extrait n'emploie pas, et les ajouter à ce qui est indexé.

**Le second est un problème de coût.** Cette idée demande un appel au modèle par extrait : 117 ici, environ 12 000 pour les 2 000 documents de la slide S25. Or personne n'attend ces réponses devant un écran. Les demander en direct, c'est payer le prix d'une réponse en quelques secondes pour un travail qui peut attendre la nuit, et consommer le quota dont les techniciens ont besoin pour leurs questions.

La réponse est le traitement par lots de la slide S30 : on envoie toutes les requêtes en une fois, chacune avec un identifiant ; le fournisseur les traite quand il a de la capacité, et s'engage à rendre les réponses dans les 24 heures, à prix réduit.

Reste une troisième question, celle de l'architecte : l'enrichissement améliore-t-il vraiment la recherche, et ne dégrade-t-il aucune autre question ?

### La démarche

| Étape | Ce qu'on fait | La question à laquelle elle répond |
|---|---|---|
| 0. Préparer | on vérifie la clé et le modèle | |
| 1. Envoyer le lot | une requête par extrait, les 117 en un seul envoi | comment confie-t-on un travail à l'API Batch ? |
| 2. Attendre, puis rapatrier | on demande l'état du lot ; une fois terminé, on récupère les réponses | quand et comment les réponses reviennent-elles ? |
| 3. Lire les fichiers | une requête envoyée, la réponse reçue pour le même extrait | à quoi ressemble un lot, ligne à ligne ? |
| 4. Compter le coût | le même travail au tarif direct et au tarif du lot | combien gagne-t-on ? |
| 5. Mesurer Q5, avant et après | le rang de la preuve, avec et sans les synonymes | l'enrichissement sert-il, et gêne-t-il d'autres questions ? |

En salle, les étapes 1 et 2 ont été faites la veille au soir, puisque le lot peut prendre jusqu'à 24 heures : la démonstration commence à l'étape 3, avec les fichiers déjà revenus.

## Étape 0 · Préparer l'environnement

Aucun service Docker n'est nécessaire. Il faut une clé OpenRouter dans `demos/.env` (voir « Mise en route » dans `demos/README.md`), et un modèle qui a une variante « batch » :

```bash
cd demos
uv run verifier-environnement.py       # vérifie la clé, le crédit, le modèle et sa variante batch
cd j3/demo3-lot-de-nuit
```

## Étape 1 · Envoyer le lot

```bash
uv run lot_de_nuit.py envoyer
```

**Ce que fait le script.** Il écrit une requête par extrait dans `lot/requetes.jsonl`, puis envoie les 117 requêtes à l'API Batch d'OpenRouter en un seul appel. Une requête contient :

- `custom_id` : l'identifiant de l'extrait. C'est lui qui permettra de relier chaque réponse à sa requête ;
- `body` : le corps d'une requête ordinaire à l'API Responses, celle qu'on enverrait en direct. La consigne demande les mots et expressions qu'un technicien pourrait employer pour ce que décrit l'extrait, et que l'extrait n'emploie pas (au plus 10) ; la sortie est structurée, avec un schéma JSON strict : une liste `synonymes`.

L'API répond aussitôt, non par les 117 réponses, mais par une fiche : l'identifiant du lot, son statut, sa fenêtre de 24 heures. Le script la garde dans `lot/lot.json`.

**Ce qu'il faut comprendre.** Un lot n'a rien de particulier dans son contenu : ce sont les mêmes requêtes qu'en direct. Ce qui change, c'est le contrat : pas de réponse immédiate, un délai maximal, un prix réduit. Et la consigne ne donne aucun exemple tiré de Q5 : le résultat n'est pas écrit d'avance.

## Étape 2 · Attendre, puis rapatrier les réponses

```bash
uv run lot_de_nuit.py etat
```

**Ce que fait le script.** Il demande à l'API où en est le lot : son statut, le nombre de requêtes réussies et en échec. Tant que le lot n'est pas terminé, il s'arrête là, et on relance la commande plus tard. Quand le statut est `completed`, il rapatrie les réponses et les écrit dans `lot/reponses.jsonl` (les requêtes en échec vont dans `lot/erreurs.jsonl`), puis affiche le montant débité.

**Ce qu'il faut comprendre.** L'application ne reste pas en attente : elle envoie, puis revient voir. Un lot de 117 requêtes se termine en général en quelques minutes, mais l'engagement du fournisseur est de 24 heures : on ne construit rien qui suppose une réponse plus rapide. Et une requête peut échouer ou expirer : il faut prévoir de la reprendre.

## Étape 3 · Ce qui est parti, ce qui est revenu

```bash
uv run lot_de_nuit.py fichiers --live
```

**Ce que fait le script.** Il lit les fichiers du dossier `lot/` et affiche :

- la fiche du lot : quand il a été créé, quand il s'est terminé, combien de requêtes ont réussi ;
- une requête envoyée : son `custom_id` et son corps ;
- la ligne reçue pour le même extrait : le statut, le texte produit par le modèle, les tokens. Pour l'extrait des garnitures, ce sont les synonymes proposés ;
- les premières réponses reçues, avec la ligne où leur requête avait été envoyée.

**Ce qu'il faut comprendre.** Un lot est une liste de requêtes et une liste de réponses. Les réponses ne reviennent pas dans l'ordre d'envoi : on ne les relie jamais par leur position, toujours par `custom_id`.

## Étape 4 · Le coût

```bash
uv run lot_de_nuit.py cout --live
```

**Ce que fait le script.** Il additionne les tokens de toutes les réponses du lot, puis calcule ce qu'ils coûtent à deux tarifs : celui du modèle en direct, et celui de sa variante `:batch`, tous deux lus chez OpenRouter. Il affiche le montant réellement débité pour le lot, puis l'extrapolation à 2 000 documents, l'hypothèse de la slide S25.

**Ce qu'il faut comprendre.** Pour les modèles d'OpenAI, le lot coûte la moitié du direct, en entrée comme en sortie. Le prix n'est pas le seul gain : un lot ne consomme pas le quota des appels en direct, celui qui sert aux questions des techniciens.

## Étape 5 · Q5, avant et après

```bash
uv run lot_de_nuit.py q5 --live
```

**Ce que fait le script.** Il construit deux versions du corpus : les extraits tels quels, et les extraits suivis de leurs synonymes. Puis il mesure, comme au jour 2, le rang du premier extrait qui contient la preuve, dans trois recherches : BM25 (les mots), les vecteurs (le sens), et l'hybride (les deux, fusionnés par RRF). Il le fait pour deux questions :

- Q5, « Les plaquettes de frein sont usées : à partir de quelle épaisseur faut-il les changer ? » ;
- sa reformulation du jour 2, « Quand faut-il changer les plaquettes de frein ? ».

Enfin il refait la mesure sur toutes les autres questions de référence, et liste celles dont la preuve recule dans le classement.

**Ce qu'on voit.**

- Avant l'enrichissement, BM25 classe la preuve de Q5 première : le mot « épaisseur » suffit. La reformulation n'a plus ce mot, et sa preuve tombe au 37e rang. Ces deux valeurs ne dépendent d'aucun modèle.
- Après l'enrichissement, si « plaquettes » figure parmi les synonymes reçus pour l'extrait des garnitures, la reformulation remonte en BM25. Cela dépend de ce que le modèle a proposé.
- La dernière ligne : le nombre de questions de référence dont la preuve est dans les 5 premiers, avant et après, et les questions qui reculent.

**Ce qu'il faut comprendre.**

- Les synonymes s'ajoutent au texte indexé, pas au texte cité : la réponse de l'assistant continue de citer l'extrait d'origine, sans un mot que le modèle aurait ajouté.
- La ligne qui compte est la dernière. Un enrichissement qui aide Q5 peut en gêner une autre, en rapprochant un extrait d'une question à laquelle il ne répond pas. On ne le met en service qu'après cette mesure, sur toutes les questions de référence.

## Ce que l'architecte retient

- Ce que personne n'attend passe en lot, à moindre prix.
- Un lot est une liste de requêtes et une liste de réponses, reliées par un identifiant, rendues dans les 24 heures.
- Un enrichissement du corpus se mesure, sur la question qu'il vise et sur toutes les autres.

## Bon à savoir

- **Le délai et le crédit.** L'API s'engage sur 24 heures. OpenRouter vérifie le crédit avant d'accepter le lot (il compte 1 024 tokens de sortie par requête) et garde les résultats 30 jours.
- **Le résultat dépend du modèle.** Si « plaquettes » n'est pas proposé pour l'extrait des garnitures, c'est un résultat : l'enrichissement n'a pas servi pour cette question, et seule la mesure le montre.
- **Un modèle qui raisonne.** Ses tokens de raisonnement sont facturés en sortie ; l'étape `cout` les compte, puisqu'elle lit les tokens de chaque réponse.
- **La mesure.** BM25 est calculé comme le fait `rank_bm25` ; les vecteurs viennent de `text-embedding-3-small` ; l'hybride fusionne les 20 premiers de chaque recherche.
- **Avec ou sans réseau.** Les fichiers du lot restent sur le poste, dans `lot/` : l'étape `fichiers` les relit sans réseau. `cout` lit en plus les prix publiés par OpenRouter, et `q5` recalcule les embeddings. Sans `--live` (`python3 lot_de_nuit.py q5`), ces trois étapes rejouent la dernière sortie enregistrée, s'il y en a une.
