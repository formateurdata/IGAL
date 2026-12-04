# Démonstrations · Architecte IA générative

Les démonstrations faites par le formateur, jour par jour. Elles utilisent toutes les documents fictifs de l'exploitant ferroviaire du cours, rangés dans `donnees/`. Le code est remis aux stagiaires après chaque démo.

## Jour 1

Numéros de slide de `slides/IGAL_Jour1.pptx`.

| Démo | Slide | Durée | Dossier |
|---|---|---|---|
| 1. Combien coûte un document ? | S23 | 15 min | `j1/demo1-cout-document/` |
| 2. Un client, deux modèles | S29 | 20 min | `j1/demo2-un-client-deux-modeles/` |
| 3. Un document qui donne des ordres | S36 | 15 min | `j1/demo3-document-qui-donne-des-ordres/` |

## Jour 2

Numéros de slide de `slides/IGAL_Jour2.pptx`.

| Démo | Slide | Durée | Dossier |
|---|---|---|---|
| 1. Le même PDF, deux extracteurs | S8 | 10 min | `j2/demo1-extraire-un-pdf/` |
| 2. À grande échelle, avec pgvector | S25 | 15 min | `j2/demo2-a-grande-echelle/` |
| 3. Quand l'orchestration casse | S37 | 15 min | `j2/demo3-orchestration-qui-casse/` |

## Jour 3

Numéros de slide de `slides/IGAL_Jour3.pptx`.

| Démo | Slide | Durée | Dossier |
|---|---|---|---|
| 1. Un graphe extrait par un LLM | S10 | 10 min | `j3/demo1-graphe-par-un-llm/` |
| 2. Suivre une question de bout en bout | S23 | 15 min | `j3/demo2-suivre-une-question/` |
| 3. Le lot de nuit | S31 | 10 min | `j3/demo3-lot-de-nuit/` |

Chaque dossier contient un README avec le déroulé, les commandes et ce qu'il faut faire observer. Au jour 3, le README de chaque démo s'adresse au stagiaire : le problème posé, la démarche, puis chaque étape expliquée ; les consignes d'animation (répétition, plan B, points de vigilance) sont dans `formateur.md`, qui n'est pas distribué.

## Deux modes : rien ne doit dépendre du réseau en salle

| Mode | Commande | Ce qu'il fait |
|---|---|---|
| Répétition | `python3 <script>.py <étape>` | rejoue la sortie enregistrée, sans réseau, sans clé, sans paquet |
| Direct | `uv run <script>.py <étape> --live` | appelle réellement le modèle |
| Enregistrement | `uv run <script>.py <étape> --live --enregistrer` | appelle le modèle et enregistre la sortie |

**Aucune sortie de modèle n'est fournie prête à l'emploi.** Les enregistrements viennent de votre propre répétition, avec votre clé et votre modèle : ce qui est projeté correspond à ce que votre environnement produit réellement. Un bandeau indique toujours le mode, et en répétition la date de l'enregistrement.

Exceptions, car elles ne dépendent d'aucun LLM :

- `j1/demo1-cout-document/enregistrements/tokenizers.json` (un décompte de tokens est toujours le même) et le cache `cache-tiktoken/`, qui permet de recompter sans réseau ;
- `j2/demo1-extraire-un-pdf/sorties/` : les textes extraits par pypdf et Docling, qui servent aussi au TP 1 ;
- `j2/demo2-a-grande-echelle/enregistrements/` : les mesures de pgvector, relevées sur le poste du formateur pendant la préparation. Les refaire pendant la répétition les met à jour.

## Mise en route

Une seule installation, à la racine de la formation (le dossier qui contient `pyproject.toml`) :

```bash
uv sync                 # crée .venv/ avec Python 3.12 et les dépendances
cd demos
# créer demos/.env sur le modèle ci-dessous, puis :
uv run verifier-environnement.py
```

### Le fichier `demos/.env`

Ce fichier contient la clé : il n'est jamais distribué ni versionné. Le remplir la veille de la session.

```bash
# Clé OpenRouter de la formation : une seule clé pour les modèles de tous les fournisseurs
OPENROUTER_API_KEY=

# Le modèle principal, un modèle d'OpenAI, sous son identifiant OpenRouter, relevé la veille
# sur openrouter.ai/models. Il doit accepter les PDF (démo 1 du jour 1), la sortie
# structurée, et avoir une variante « batch » (démo 3 du jour 3).
# Exemple au 30/11/2026 : openai/gpt-6-luna (0,10 $ en entrée, 0,50 $ en sortie par million de tokens)
MODELE=

# Le modèle de comparaison, chez un fournisseur chinois (démos 2 et 3 du jour 1).
# Exemples : z-ai/glm-5.3, deepseek/deepseek-v4.1-flash
MODELE_COMPARAISON=

# Tokenizer utilisé pour l'estimation locale de la démo 1
TOKENIZER=o200k_base
```

Les tarifs sont lus chez OpenRouter, au moment de l'appel, pour le modèle utilisé : rien à recopier. `PRIX_ENTREE` et `PRIX_SORTIE` (dollars par million de tokens) les remplacent si besoin.

En secours, si OpenRouter est indisponible : `OPENAI_API_KEY` à la place de `OPENROUTER_API_KEY`. Les démos appellent alors l'API OpenAI directement, avec le modèle principal (le préfixe `openai/` est retiré). Le modèle de comparaison et l'API Batch de la démo 3 du jour 3 ne sont servis que par OpenRouter.

Dans les réglages du compte OpenRouter, refuser les hébergeurs qui conservent ou réutilisent les données (« data collection » ou rétention nulle, selon l'interface du jour) : les documents de l'exploitant sont fictifs, mais c'est le réglage qu'un architecte attend.

Pour le jour 2, `demos/.env` peut aussi recevoir, en option :

```bash
# Postgres de la démo 2, si l'adresse diffère de celle de docker-compose.yml
PG_URL=postgresql://igal:igal@localhost:5432/igal

# Traces envoyées à LangSmith (démo 3), si vous avez un compte
LANGSMITH_TRACING=true
LANGSMITH_API_KEY=
```

Pour le jour 3, en option, si les valeurs diffèrent de celles de `docker-compose.yml` :

```bash
# Modèle d'embeddings (démos 2 et 3)
EMBEDDINGS=text-embedding-3-small

# Services du jour 3
GMAO_URL=postgresql://assistant_lecture:lecture-seule@localhost:5432/igal
GMAO_MOT_DE_PASSE=lecture-seule
NEO4J_URL=bolt://localhost:7687
NEO4J_LLM_URL=bolt://localhost:7688
NEO4J_MOT_DE_PASSE=igal-demo
KEYCLOAK_URL=http://localhost:8080
KEYCLOAK_ADMIN_MOT_DE_PASSE=igal-demo
KEYCLOAK_MOT_DE_PASSE_COMPTES=igal-demo
JAEGER_URL=http://localhost:16686
OTLP_URL=http://localhost:4318
```

### Postgres et pgvector (jour 2)

La démo 2 utilise Postgres 18 avec pgvector 0.8.7, dans Docker (`docker-compose.yml`, ici). Docker Desktop doit être lancé.

```bash
cd demos
docker compose up -d
```

Le même Postgres accueille la GMAO au jour 3.

### Les services du jour 3

Le profil `j3` du même `docker-compose.yml` ajoute Neo4j, Keycloak et Jaeger. Un second Neo4j, `neo4j-llm`, ne s'allume que pour la démo 1 :

| Service | Adresse | Rôle |
|---|---|---|
| `postgres` | localhost:5432 | la GMAO fictive, schéma `gmao` (`j3/charger_gmao.py`) |
| `neo4j` | http://localhost:7474, bolt 7687 | le graphe du SI (démo 2) |
| `neo4j-llm` | http://localhost:7475, bolt 7688 | le graphe extrait par un LLM (démo 1), une base à part, allumée sur demande |
| `keycloak` | http://localhost:8080 | le fournisseur d'identité, domaine « atelier » (`j3/keycloak/atelier.json`) |
| `jaeger` | http://localhost:16686, OTLP 4318 | les traces OpenTelemetry (démo 2) |

Identifiants de démonstration, valables seulement sur ce poste : Neo4j `neo4j` / `igal-demo` ; console Keycloak `admin` / `igal-demo` ; les deux comptes du domaine « atelier » ont le mot de passe `igal-demo`.

```bash
cd demos
docker compose --profile j3 up -d
cd j3 && uv run charger_gmao.py      # la GMAO, et le rôle assistant_lecture en lecture seule

docker compose up -d neo4j-llm       # dans demos/, juste avant la démo 1
docker compose stop neo4j-llm        # juste après
```

### Docling (jour 2)

La démo 1 utilise Docling, qui n'est installé que sur le poste du formateur : `uv run extraire.py` l'installe dans un environnement à part au premier lancement (PyTorch compris, environ 1 Go), puis Docling télécharge ses modèles. À faire la veille, avec le réseau.

## La veille de la session

1. Choisir les deux modèles sur openrouter.ai/models, les reporter dans `demos/.env`.
2. `uv run verifier-environnement.py` : clé et crédit, modèles et prix, variante batch, embeddings, tokenizers, documents.
3. Répéter chaque démo en mode enregistrement : c'est votre plan B.

```bash
cd j1/demo1-cout-document
uv run cout_document.py cout --live --enregistrer

cd ../demo2-un-client-deux-modeles
uv run client_llm.py flux --live --enregistrer
uv run client_llm.py structure --live --enregistrer
uv run client_llm.py reprise --live --enregistrer
uv run client_llm.py flux --live --comparaison --enregistrer
uv run client_llm.py structure --live --comparaison --enregistrer

cd ../demo3-document-qui-donne-des-ordres
for etape in propre piege parade1 parade2 parade3; do
  uv run injection.py $etape --live --enregistrer
done

cd ../..
python3 verifier-environnement.py    # tous les plans B doivent être présents
```

Pour le jour 2 :

```bash
docker compose up -d

cd j2/demo1-extraire-un-pdf
for etape in pypdf docling scan; do uv run extraire.py $etape --live; done   # installe Docling

cd ../demo2-a-grande-echelle
uv run echelle.py preparer --live          # environ 3 min, une seule fois
for etape in exact hnsw cout filtre; do uv run echelle.py $etape --live --enregistrer; done

cd ../demo3-orchestration-qui-casse
for etape in parallele echouer reessayer degrader boucle budget traces; do
  uv run orchestration.py $etape --live --enregistrer
done

cd ../..
python3 verifier-environnement.py
```

Pour le jour 3 (le détail est dans le README de chaque démo) :

```bash
docker compose --profile j3 up -d
cd j3
uv run charger_gmao.py

cd demo1-graphe-par-un-llm
(cd ../.. && docker compose up -d neo4j-llm)
for etape in extraire graphe doublons faits cout; do uv run graphe_llm.py $etape --live --enregistrer; done
(cd ../.. && docker compose stop neo4j-llm)

cd ../demo2-suivre-une-question
uv run preparer.py
uv run suivre.py connexion --live --enregistrer
for etape in jeton question retirer trace; do uv run suivre.py $etape --live --enregistrer; done
uv run suivre.py retablir --live
(cd ../.. && docker compose stop postgres)
uv run suivre.py panne --live --enregistrer
(cd ../.. && docker compose start postgres)

cd ../demo3-lot-de-nuit
uv run lot_de_nuit.py envoyer        # la veille au soir
uv run lot_de_nuit.py etat           # plus tard : jusqu'à « completed »
for etape in fichiers cout q5; do uv run lot_de_nuit.py $etape --live --enregistrer; done

cd ../..
python3 verifier-environnement.py
```

Coût de la répétition complète : quelques dizaines d'appels à un modèle économique par jour, de l'ordre de quelques centimes ; `verifier-environnement.py` affiche le crédit restant sur la clé.

## Fichiers

| Fichier | Rôle |
|---|---|
| `commun.py` | modes direct et répétition, la configuration d'OpenRouter, les prix publiés, l'affichage ; bibliothèque standard seulement |
| `verifier-environnement.py` | la vérification de la veille |
| `donnees/` | les documents fictifs de l'exploitant ferroviaire, réutilisés au jour 2 |
| `donnees/construire_pdf.sh` | régénère le PDF de la procédure à partir de sa source Markdown (pandoc et typst) |
| `donnees/construire_scan.py` | produit la copie numérisée de la note NS-2026-14 (une image, sans texte) |
| `docker-compose.yml` | Postgres avec pgvector (jour 2) ; profil `j3` : Neo4j, Keycloak, Jaeger ; `neo4j-llm` sur demande |
| `donnees/gmao.sql` | la GMAO fictive du jour 3 : rames, ordres de travail, capteurs posés, lots |
| `j3/charger_gmao.py` | charge la GMAO dans Postgres et crée le rôle `assistant_lecture` |
| `j3/keycloak/atelier.json` | le domaine Keycloak des démos du jour 3 |
