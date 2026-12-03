# Démo 2 · À grande échelle, avec pgvector (S25, 15 min)

**Ce que l'architecte retient :** un index approché échange un peu de rappel contre beaucoup de vitesse, et ce compromis se mesure. Un filtre sélectif sur un index approché peut renvoyer moins de résultats que demandé : il faut savoir comment sa base applique les filtres.

## Matériel

| Élément | Rôle |
|---|---|
| `../../docker-compose.yml` | Postgres 18 avec pgvector 0.8.7, dans Docker |
| `echelle.py` | la préparation et les quatre étapes |
| `preparation/` | les 100 questions mises à part et la vérité de référence (recherche exacte) |
| `telechargements/` | le jeu public téléchargé (2,1 Go) ; inutile après la préparation, à ne pas distribuer |

**Les données.** 200 000 vrais embeddings OpenAI : des résumés Wikipédia (DBpedia) vectorisés par `text-embedding-3-large` réduit à 1 536 dimensions, tirés du jeu public `Qdrant/dbpedia-entities-openai3-text-embedding-3-large-1536-1M` (licence MIT). L'exploitant ferroviaire du cours n'a pas 200 000 extraits : ce jeu sert à mesurer le comportement de l'index, avec des vecteurs réalistes. Le type de document, utilisé par le filtre, est ajouté par le script : « note de sécurité » pour 2 % des lignes.

**Les questions.** 100 vecteurs du même jeu, absents de la table. Pour chacun, la recherche exacte donne les 10 vrais plus proches voisins : c'est la référence du rappel@10.

## La veille

```bash
cd demos
docker compose up -d
cd j2/demo2-a-grande-echelle
uv run echelle.py preparer --live      # environ 3 min : chargement, index, vérité de référence
```

Puis répéter les quatre étapes avec `--live --enregistrer` (plan B).

## Déroulé

### 1. Recherche exacte

```bash
uv run echelle.py exact --live
```

Le plan d'exécution affiché est un `Parallel Seq Scan` : chaque question est comparée aux 200 000 vecteurs. Noter le délai médian : c'est la référence, avec un rappel parfait.

### 2. Index HNSW selon `ef_search`

```bash
uv run echelle.py hnsw --live
```

Le plan devient `Index Scan using extraits_hnsw`. Le tableau donne, pour `ef_search` = 10, 40 (la valeur par défaut), 100 et 200 : le rappel@10 par rapport à l'exact, et le délai.

À faire observer : le délai est divisé par cent ou plus ; le rappel n'est plus parfait ; augmenter `ef_search` le fait remonter, et le délai aussi.

### 3. Le prix de l'index

```bash
uv run echelle.py cout --live
```

La taille de l'index, comparée à celle de la table, et son temps de construction, mesuré pendant la préparation.

### 4. Le filtre sélectif

```bash
uv run echelle.py filtre --live
```

Dix résultats demandés, sur le type « note de sécurité » (2 % des lignes). Trois lignes :

1. **Index HNSW, `ef_search` = 40.** pgvector applique le filtre après le parcours de l'index : sur les 40 candidats, il reste en moyenne moins d'une ligne du bon type. Plus de la moitié des questions ne reçoivent aucun résultat. La documentation de pgvector donne le même calcul : un filtre qui garde 10 % des lignes donne 4 résultats en moyenne.
2. **Avec `hnsw.iterative_scan`** (depuis pgvector 0.8.0) : le parcours continue tant qu'il manque des résultats. Les 10 reviennent, pour un délai plus élevé.
3. **Sans rien forcer :** le planificateur de Postgres voit que le filtre est très sélectif et choisit de lui-même un balayage complet filtré. Il ne calcule que 2 % des distances : le résultat est exact, et rapide.

Les lignes 1 et 2 forcent l'usage de l'index (`enable_seqscan = off`) pour en montrer le comportement. En production, c'est le planificateur qui choisit, selon la sélectivité qu'il estime.

À retenir, quelle que soit la base : savoir si elle applique les filtres avant, pendant ou après le parcours de l'index, et vérifier le nombre de résultats sur un filtre de droits, souvent très sélectif.

### Question à la salle

« Quelles mesures vous feraient passer d'un index exact à un index approché ? »

Réponses attendues : le nombre de vecteurs et sa croissance ; le p95 de latence mesuré en exact, comparé à l'objectif ; la mémoire disponible pour l'index ; la fréquence des mises à jour ; et une mesure du rappel avant et après, sur le jeu de questions de référence.

## Mesures relevées pendant la préparation

Mac M1 Max, Docker Desktop (10 processeurs, 15,6 Go), Postgres 18.7, pgvector 0.8.7, le 29 novembre 2026 :

| Mesure | Valeur |
|---|---|
| Recherche exacte, 20 questions | médiane 378 ms, p95 406 ms |
| HNSW, `ef_search` = 10 / 40 / 100 / 200 | rappel@10 81,4 % / 95,5 % / 98,2 % / 99,0 % ; médiane 1,0 / 1,7 / 2,6 / 4,3 ms |
| Taille | vecteurs bruts 1,14 Go ; table 1,56 Go ; index HNSW 1,53 Go |
| Construction de l'index | 90 s (`maintenance_work_mem` = 3 Go, 4 processus) |
| Filtre à 2 %, HNSW seul | 0,7 résultat en moyenne, 54 questions sur 100 sans résultat |
| Filtre, avec `iterative_scan` | 10 résultats, rappel@10 89,6 %, médiane 13 ms |
| Filtre, choix du planificateur | 10 résultats, rappel@10 100 %, médiane 19 ms |

## Points de vigilance

- **Docker Desktop doit tourner** avant `docker compose up -d`. Le conteneur garde ses données dans un volume : la préparation n'est à refaire que si on lance `docker compose down -v`.
- **Les délais de l'index se mesurent en millisecondes :** le reste du poste les fait varier. Le script garde la plus rapide de trois mesures par question. Fermer les applications lourdes avant la session.
- **Le premier appel après un redémarrage de Postgres est lent :** la table n'est pas encore en mémoire. Lancer `uv run echelle.py exact --live` une fois avant la session.

## Plan B

```bash
for etape in exact hnsw cout filtre; do python3 echelle.py $etape; done
```
