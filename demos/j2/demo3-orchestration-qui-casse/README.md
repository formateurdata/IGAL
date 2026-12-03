# Démo 3 · Quand l'orchestration casse (S37, 15 min)

**Ce que l'architecte retient :** le framework fournit les mécanismes (parallèle, délai, reprise, secours, limite) ; choisir le comportement en cas de panne est une décision de conception, à prendre avant la mise en service. Et sans traces, on ne voit rien de ce qui s'est passé.

## Matériel

| Fichier | Rôle |
|---|---|
| `orchestration.py` | les sept étapes, en LangGraph |
| `../../donnees/` | les documents (PR-MAINT-0412, NS-2026-14, RI-2026-0871 et RI-2026-0874) et l'extrait de la GMAO |
| `traces/` | créé au premier lancement : une trace JSONL par exécution de la boucle |

La question des trois premiers temps : « La rame 12 peut-elle reprendre le service, et que faut-il faire avant ? ». Pour y répondre, il faut les documents (RI-2026-0871, NS-2026-14) et la GMAO (OT-2026-0871).

**Ce qui est simulé, et doit être dit :** les latences. La recherche documentaire prend 1,5 s, la GMAO 2,5 s, puis 8 s quand elle est en panne. Les contenus renvoyés sont les vrais documents de l'exploitant fictif.

## Déroulé

### 1. Le parallèle

```bash
uv run orchestration.py parallele --live
```

Le même graphe, exécuté deux fois : documents, puis GMAO, puis rédaction ; ensuite documents et GMAO en parallèle. Deux frises s'affichent.

À faire observer :

- en parallèle, les consultations se terminent avec la plus lente des deux (2,5 s au lieu de 4 s) ;
- la rédaction par le modèle pèse souvent plus que les deux consultations réunies : le parallèle ne gagne que sur les consultations. C'est pour cette raison qu'on affiche la réponse en flux.

Montrer dans le code `g.add_edge(START, "documents")`, `g.add_edge(START, "gmao")` et `g.add_edge(["documents", "gmao"], "rediger")` : la rédaction attend les deux.

### 2. La GMAO dépasse son délai : trois comportements

La GMAO met maintenant 8 s ; le nœud `gmao` a un délai de 3 s (`timeout=3`, mécanisme natif de LangGraph 1.2).

```bash
uv run orchestration.py echouer --live
uv run orchestration.py reessayer --live
uv run orchestration.py degrader --live
```

| Politique | Code | Ce que voit l'utilisateur |
|---|---|---|
| Échouer | `timeout=3` | une erreur, après 3 s |
| Réessayer | `+ retry_policy=RetryPolicy(max_attempts=3)` | une erreur, après 10,5 s : trois tentatives et deux pauses |
| Répondre avec les seuls documents | `+ error_handler=secours` | une réponse après 3 s plus la rédaction, qui dit que la GMAO n'a pas répondu |

Avant chaque lancement, demander à la salle ce qui va se passer. À faire observer :

- réessayer un service lent multiplie l'attente, sans garantie de réponse ;
- la réponse dégradée est souvent la meilleure, à condition de le dire : relire la dernière phrase de la réponse.

Ce choix ne se fait pas dans le framework. C'est une décision de conception, à écrire dans le dossier d'architecture.

### 3. La boucle sans sortie

```bash
uv run orchestration.py boucle --live
```

Une recherche « corrective », schéma courant : on cherche, le modèle juge si les extraits répondent ; sinon, il propose une nouvelle requête et on cherche encore. La question est « Quelle est la couleur des sièges de la rame 4 ? » : aucun document n'y répond. Le modèle juge correctement « non » à chaque tour, et la boucle n'a pas de sortie.

La démo coupe à 10 tours (`recursion_limit` à 21 étapes). La limite par défaut d'un agent LangChain est de 9 999 étapes.

À faire observer : les requêtes successives, de plus en plus longues ; le nombre d'appels au modèle et les tokens consommés.

### 4. Le budget d'appels

```bash
uv run orchestration.py budget --live
```

La même boucle, avec un budget de 4 évaluations par le modèle (si la quatrième trouve la preuve, la rédaction suit : un appel de plus) : au-delà, le graphe passe au nœud `abandonner`, et c'est l'application, pas le modèle, qui formule la réponse : « Je n'ai trouvé aucun document qui réponde à cette question. »

Dans un agent construit avec `create_agent`, le même budget s'écrit `ModelCallLimitMiddleware(run_limit=4)` : c'est ce que fait le TP 3.

### 5. Les traces

```bash
uv run orchestration.py traces --live
```

La trace de la dernière boucle, écrite par un gestionnaire de rappels LangChain (`traceur()` dans le code) : chaque appel au modèle et à un outil, son début, sa durée, ses tokens en entrée et en sortie, son contenu.

À faire observer : les tokens en entrée croissent à chaque tour, car chaque appel relit tout ce qui précède.

Question à la salle : « Sans les traces, qu'auriez-vous vu de cette boucle ? » Réponse : une réponse lente et une facture plus élevée, sans savoir pourquoi.

Les traces sont ici locales : aucune donnée ne quitte le poste. LangSmith (le service de LangChain) ou Langfuse (open source, auto-hébergeable) collectent les mêmes informations en continu. Pour LangSmith : renseigner `LANGSMITH_TRACING=true` et `LANGSMITH_API_KEY` dans `demos/.env` ; LangChain envoie alors les traces sans changement de code.

## Points de vigilance

- **Non testé contre le modèle** pendant la préparation : la répétition de la veille est le premier essai réel. Vérifier en particulier que la boucle fait bien ses 10 tours : un modèle qui répondrait « oui » à tort sortirait de la boucle avec une réponse inventée, ce qui serait une autre leçon, à montrer comme telle.
- **LangChain passe par OpenRouter** : `init_chat_model` reçoit l'adresse d'OpenRouter et l'identifiant « fournisseur/modèle » ; le reste du code ne change pas.
- **La GMAO en panne ne coûte rien :** les trois politiques n'appellent le modèle que pour la réponse dégradée.

## Plan B

```bash
for etape in parallele echouer reessayer degrader boucle budget traces; do python3 orchestration.py $etape; done
```
