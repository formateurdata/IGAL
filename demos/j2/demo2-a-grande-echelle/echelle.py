# /// script
# requires-python = ">=3.10"
# dependencies = ["psycopg[binary]>=3.2", "pgvector>=0.4", "numpy>=2.0", "pyarrow>=17", "httpx>=0.27"]
# ///
"""Démo 2 du jour 2 : un index vectoriel à grande échelle, avec Postgres et pgvector.

Les données : 200 000 vrais embeddings OpenAI (text-embedding-3-large réduit à
1 536 dimensions) de résumés Wikipédia, tirés du jeu public
Qdrant/dbpedia-entities-openai3-text-embedding-3-large-1536-1M (licence MIT).
L'exploitant ferroviaire du cours n'a pas 200 000 extraits : ce jeu public sert
à mesurer le comportement de l'index. Le type de document, utilisé par les
filtres, est ajouté par le script.

Étapes :
  preparer   la veille : télécharge, charge la table, construit l'index HNSW,
             calcule la vérité de référence des 100 questions
  exact      recherche exacte (balayage complet) : délai médian et p95
  hnsw       index HNSW selon ef_search : rappel@10 par rapport à l'exact, délai
  cout       taille de la table et de l'index, temps de construction
  filtre     un filtre sélectif (2 % des lignes) : moins de 10 résultats,
             puis hnsw.iterative_scan

Modes :
  python3 echelle.py <étape>                       répétition : rejoue les mesures enregistrées
  uv run echelle.py <étape> --live                 direct : mesure sur Postgres
  uv run echelle.py <étape> --live --enregistrer   direct, et enregistre pour le plan B

Postgres : `docker compose up -d` dans demos/ (voir demos/docker-compose.yml).
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from commun import GRAS, NORMAL, Demo, ajouter_options, charger_env, cible_locale, erreur  # noqa: E402

ICI = Path(__file__).resolve().parent
TELECHARGEMENTS = ICI / "telechargements"
PREPARATION = ICI / "preparation"
JEU = "Qdrant/dbpedia-entities-openai3-text-embedding-3-large-1536-1M"
COLONNE = "text-embedding-3-large-1536-embedding"
FICHIERS = [f"train-{i:05d}-of-00026.parquet" for i in range(6)]

NB_EXTRAITS = 200_000
NB_QUESTIONS = 100
DIMENSIONS = 1536
K = 10
TYPES = ["procédure", "rapport d'intervention", "retour d'expérience", "note de sécurité"]
PARTS = [0.50, 0.30, 0.18, 0.02]
FILTRE = "note de sécurité"
EF_SEARCH = [10, 40, 100, 200]

REQUETE = "SELECT id FROM extraits ORDER BY embedding <=> %s LIMIT 10"
REQUETE_FILTREE = ("SELECT id FROM extraits WHERE type_document = %s "
                   "ORDER BY embedding <=> %s LIMIT 10")


# ---------------------------------------------------------------------------
# Connexion et mesures
# ---------------------------------------------------------------------------

def connexion():
    import psycopg
    from pgvector.psycopg import register_vector
    charger_env()
    url = os.environ.get("PG_URL", "postgresql://igal:igal@localhost:5432/igal")
    try:
        # prepare_threshold=None : un plan calculé pour chaque requête, avec ses valeurs ;
        # sinon Postgres passe à un plan générique après cinq exécutions et change de chemin
        conn = psycopg.connect(url, autocommit=True, prepare_threshold=None)
    except psycopg.OperationalError:
        erreur("Postgres ne répond pas : lancez `docker compose up -d` dans le dossier demos/.")
    conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
    register_vector(conn)
    return conn


def questions():
    import numpy as np
    fichier = PREPARATION / "questions.npy"
    if not fichier.exists():
        erreur("préparation absente : uv run echelle.py preparer --live", code=2)
    return np.load(fichier)


def verite() -> dict:
    return json.loads((PREPARATION / "verite.json").read_text(encoding="utf-8"))


def chronometrer(cur, sql: str, params) -> tuple[list[int], float]:
    debut = time.perf_counter()
    cur.execute(sql, params, binary=True)
    ids = [r[0] for r in cur.fetchall()]
    return ids, (time.perf_counter() - debut) * 1000


def centile(valeurs: list[float], p: float) -> float:
    valeurs = sorted(valeurs)
    return valeurs[min(len(valeurs) - 1, int(round(p / 100 * (len(valeurs) - 1))))]


def plan(cur, sql: str, params) -> str:
    """Le nœud principal du plan d'exécution : balayage complet ou parcours d'index."""
    cur.execute("EXPLAIN " + sql, params)
    lignes = [r[0] for r in cur.fetchall()]
    for ligne in lignes:
        if "Scan" in ligne:
            return ligne.strip().lstrip("-> ").split("  (")[0]
    return lignes[0]


def mode_exact(cur) -> None:
    cur.execute("SET enable_seqscan = on")
    cur.execute("SET enable_indexscan = off")


def mode_index(cur, ef_search: int, iteratif: str = "off") -> None:
    """Force le parcours de l'index HNSW, pour en montrer le comportement."""
    cur.execute("SET enable_indexscan = on")
    cur.execute("SET enable_seqscan = off")
    cur.execute(f"SET hnsw.ef_search = {int(ef_search)}")
    cur.execute(f"SET hnsw.iterative_scan = {iteratif}")


# ---------------------------------------------------------------------------
# Préparation (la veille)
# ---------------------------------------------------------------------------

def telecharger() -> None:
    import httpx
    TELECHARGEMENTS.mkdir(exist_ok=True)
    for nom in FICHIERS:
        cible = TELECHARGEMENTS / nom
        if cible.exists() and cible.stat().st_size > 0:
            continue
        url = f"https://huggingface.co/datasets/{JEU}/resolve/main/data/{nom}"
        print(f"téléchargement de {nom} ...", flush=True)
        partiel = cible.with_suffix(".part")
        with httpx.stream("GET", url, follow_redirects=True, timeout=120) as r:
            r.raise_for_status()
            with partiel.open("wb") as f:
                for bloc in r.iter_bytes(1 << 20):
                    f.write(bloc)
        partiel.rename(cible)


def lire_vecteurs():
    """Les 200 000 premiers vecteurs pour la table, les 100 suivants pour les questions."""
    import numpy as np
    import pyarrow.parquet as pq
    titres, blocs = [], []
    for nom in FICHIERS:
        table = pq.read_table(TELECHARGEMENTS / nom, columns=["title", COLONNE])
        valeurs = table.column(COLONNE).combine_chunks().flatten().to_numpy()
        blocs.append(valeurs.astype(np.float32).reshape(-1, DIMENSIONS))
        titres += table.column("title").to_pylist()
    vecteurs = np.concatenate(blocs)
    total = NB_EXTRAITS + NB_QUESTIONS
    if len(vecteurs) < total:
        erreur(f"{len(vecteurs)} vecteurs téléchargés, {total} nécessaires.")
    return titres[:NB_EXTRAITS], vecteurs[:NB_EXTRAITS], vecteurs[NB_EXTRAITS:total]


def charger(conn, titres, vecteurs) -> float:
    import numpy as np
    types = np.random.default_rng(2026).choice(TYPES, size=len(vecteurs), p=PARTS)
    cible_locale(conn.info.host, "Supprimer puis recréer la table extraits")
    conn.execute("DROP TABLE IF EXISTS extraits")
    conn.execute("""CREATE TABLE extraits (
                      id integer PRIMARY KEY,
                      titre text,
                      type_document text NOT NULL,
                      embedding vector(1536) NOT NULL)""")
    debut = time.perf_counter()
    with conn.cursor() as cur:
        with cur.copy("COPY extraits (id, titre, type_document, embedding) FROM STDIN WITH (FORMAT BINARY)") as copie:
            copie.set_types(["int4", "text", "text", "vector"])
            for i, (titre, type_doc, v) in enumerate(zip(titres, types, vecteurs)):
                copie.write_row([i, titre, str(type_doc), v])
                if i % 50_000 == 49_999:
                    print(f"  {i + 1} lignes chargées", flush=True)
    conn.execute("VACUUM ANALYZE extraits")
    return time.perf_counter() - debut


def construire_index(conn) -> dict:
    conn.execute("DROP INDEX IF EXISTS extraits_hnsw")
    reglages = {"maintenance_work_mem": "3GB", "max_parallel_maintenance_workers": 4}
    for cle, val in reglages.items():
        conn.execute(f"SET {cle} = '{val}'")
    print("construction de l'index HNSW (m = 16, ef_construction = 64) ...", flush=True)
    debut = time.perf_counter()
    conn.execute("CREATE INDEX extraits_hnsw ON extraits "
                 "USING hnsw (embedding vector_cosine_ops) WITH (m = 16, ef_construction = 64)")
    return {"secondes": round(time.perf_counter() - debut, 1), "reglages": reglages}


def preparer() -> None:
    import numpy as np
    telecharger()
    print("lecture des fichiers ...", flush=True)
    titres, vecteurs, qs = lire_vecteurs()
    conn = connexion()
    print(f"chargement de {len(vecteurs)} vecteurs dans Postgres ...", flush=True)
    duree_chargement = charger(conn, titres, vecteurs)
    construction = construire_index(conn)
    print(f"index construit en {construction['secondes']} s", flush=True)
    PREPARATION.mkdir(exist_ok=True)
    np.save(PREPARATION / "questions.npy", qs)
    print("vérité de référence : recherche exacte des 100 questions, sans puis avec filtre ...", flush=True)
    cur = conn.cursor()
    mode_exact(cur)
    sans_filtre = [chronometrer(cur, REQUETE, (q,))[0] for q in qs]
    avec_filtre = [chronometrer(cur, REQUETE_FILTREE, (FILTRE, q))[0] for q in qs]
    (PREPARATION / "verite.json").write_text(
        json.dumps({"sans_filtre": sans_filtre, "avec_filtre": avec_filtre}), encoding="utf-8")
    cur.execute("SELECT count(*) FILTER (WHERE type_document = %s), count(*) FROM extraits", (FILTRE,))
    filtres, total = cur.fetchone()
    mesures = {
        "prepare_le": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "jeu": JEU,
        "extraits": total,
        "dimensions": DIMENSIONS,
        "chargement_secondes": round(duree_chargement, 1),
        "construction_index": construction,
        "part_filtre": round(filtres / total, 4),
        "version_pgvector": cur.execute("SELECT extversion FROM pg_extension WHERE extname = 'vector'").fetchone()[0],
        "version_postgres": cur.execute("SHOW server_version").fetchone()[0],
    }
    (PREPARATION / "mesures.json").write_text(json.dumps(mesures, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nPréparation terminée : {json.dumps(mesures, ensure_ascii=False)}")


# ---------------------------------------------------------------------------
# Les étapes de la démo
# ---------------------------------------------------------------------------

def etape_exact(n: int) -> dict:
    qs = questions()[:n]
    with connexion() as conn:
        cur = conn.cursor()
        mode_exact(cur)
        chronometrer(cur, REQUETE, (qs[0],))  # premier appel : le cache se remplit
        durees = [chronometrer(cur, REQUETE, (q,))[1] for q in qs]
        noeud = plan(cur, REQUETE, (qs[0],))
    return {"questions": n, "plan": noeud, "mediane_ms": round(statistics.median(durees), 1),
            "p95_ms": round(centile(durees, 95), 1)}


def etape_hnsw() -> dict:
    qs, ref = questions(), verite()["sans_filtre"]
    lignes = []
    with connexion() as conn:
        cur = conn.cursor()
        for ef in EF_SEARCH:
            mode_index(cur, ef)
            for q in qs:  # un premier passage remplit le cache
                chronometrer(cur, REQUETE, (q,))
            rappels, durees = [], []
            for q, attendu in zip(qs, ref):
                # trois mesures par question, on garde la plus rapide : à l'échelle de la
                # milliseconde, le reste du poste fait varier le délai
                mesures = [chronometrer(cur, REQUETE, (q,)) for _ in range(3)]
                ids = mesures[0][0]
                rappels.append(len(set(ids) & set(attendu)) / K)
                durees.append(min(ms for _, ms in mesures))
            lignes.append({"ef_search": ef, "rappel": round(statistics.mean(rappels), 3),
                           "mediane_ms": round(statistics.median(durees), 2),
                           "p95_ms": round(centile(durees, 95), 2)})
        noeud = plan(cur, REQUETE, (qs[0],))
    return {"questions": len(qs), "plan": noeud, "lignes": lignes}


def etape_cout() -> dict:
    mesures = json.loads((PREPARATION / "mesures.json").read_text(encoding="utf-8"))
    with connexion() as conn:
        cur = conn.cursor()
        cur.execute("SELECT pg_table_size('extraits'), pg_relation_size('extraits_hnsw')")
        table, index = cur.fetchone()
    return {"extraits": mesures["extraits"], "dimensions": mesures["dimensions"],
            "vecteurs_bruts": mesures["extraits"] * mesures["dimensions"] * 4,
            "table": table, "index": index, "construction": mesures["construction_index"],
            "prepare_le": mesures["prepare_le"], "versions": [mesures["version_postgres"], mesures["version_pgvector"]]}


def etape_filtre() -> dict:
    qs, ref = questions(), verite()["avec_filtre"]
    mesures = json.loads((PREPARATION / "mesures.json").read_text(encoding="utf-8"))
    essais = []
    with connexion() as conn:
        cur = conn.cursor()
        for iteratif in ("off", "strict_order", "planificateur"):
            if iteratif == "planificateur":
                # le choix de Postgres lui-même, sans rien forcer
                for reglage in ("enable_seqscan", "enable_indexscan"):
                    cur.execute(f"SET {reglage} = on")
                cur.execute("SET hnsw.iterative_scan = off")
            else:
                mode_index(cur, 40, iteratif)
            for q in qs:
                chronometrer(cur, REQUETE_FILTREE, (FILTRE, q))
            noeud = plan(cur, REQUETE_FILTREE, (FILTRE, qs[0]))
            nombres, rappels, durees = [], [], []
            for q, attendu in zip(qs, ref):
                ids, ms = chronometrer(cur, REQUETE_FILTREE, (FILTRE, q))
                nombres.append(len(ids))
                rappels.append(len(set(ids) & set(attendu)) / K)
                durees.append(ms)
            essais.append({"iterative_scan": iteratif, "plan": noeud, "moyenne": round(statistics.mean(nombres), 1),
                           "min": min(nombres), "max": max(nombres),
                           "sans_resultat": sum(1 for n in nombres if n == 0),
                           "rappel": round(statistics.mean(rappels), 3),
                           "mediane_ms": round(statistics.median(durees), 2)})
    return {"questions": len(qs), "filtre": FILTRE, "part": mesures["part_filtre"], "essais": essais}


# ---------------------------------------------------------------------------
# Affichage
# ---------------------------------------------------------------------------

def taille(octets: int) -> str:
    return f"{octets / 1024 ** 3:.2f} Go" if octets >= 1024 ** 3 else f"{octets / 1024 ** 2:.0f} Mo"


def afficher_exact(r: dict) -> None:
    print(f"\n{GRAS}Recherche exacte : les 10 plus proches parmi 200 000, sur {r['questions']} questions{NORMAL}")
    print(f"Plan d'exécution : {r['plan']}")
    print(f"Délai médian : {r['mediane_ms']} ms    p95 : {r['p95_ms']} ms")
    print("Chaque question est comparée aux 200 000 vecteurs : le résultat est la référence (rappel parfait).")


def afficher_hnsw(r: dict) -> None:
    print(f"\n{GRAS}Index HNSW : rappel@10 par rapport à l'exact, sur {r['questions']} questions{NORMAL}")
    print(f"Plan d'exécution : {r['plan']}\n")
    print(f"{'ef_search':>10} | {'rappel@10':>9} | {'médiane':>10} | {'p95':>10}")
    print("-" * 49)
    for l in r["lignes"]:
        print(f"{l['ef_search']:>10} | {l['rappel'] * 100:>8.1f} % | {l['mediane_ms']:>7.2f} ms | {l['p95_ms']:>7.2f} ms")
    print("\nef_search = 40 est la valeur par défaut. Plus grand : meilleur rappel, plus lent.")


def afficher_cout(r: dict) -> None:
    c = r["construction"]
    print(f"\n{GRAS}Le prix de l'index{NORMAL}  (Postgres {r['versions'][0]}, pgvector {r['versions'][1]})")
    print(f"Vecteurs bruts : {r['extraits']} × {r['dimensions']} × 4 octets = {taille(r['vecteurs_bruts'])}")
    print(f"Table (vecteurs, titres, types) : {taille(r['table'])}")
    print(f"Index HNSW : {taille(r['index'])}")
    print(f"Construction de l'index : {c['secondes']} s (mesurée le {r['prepare_le']}, "
          f"maintenance_work_mem = {c['reglages']['maintenance_work_mem']}, "
          f"{c['reglages']['max_parallel_maintenance_workers']} processus en parallèle)")
    print("Chaque ajout ultérieur s'insère dans le graphe : la mise à jour aussi a un coût.")


def afficher_filtre(r: dict) -> None:
    print(f"\n{GRAS}Filtre sélectif : type_document = « {r['filtre']} » ({r['part'] * 100:.0f} % des lignes), "
          f"10 résultats demandés{NORMAL}\n")
    libelles = {"off": "1. index HNSW, ef_search = 40",
                "strict_order": "2. idem + hnsw.iterative_scan",
                "planificateur": "3. sans rien forcer"}
    print(f"{'':31} | {'résultats':>17} | {'aucun':>5} | {'rappel@10':>9} | {'médiane':>9}")
    print("-" * 85)
    for e in r["essais"]:
        res = f"{e['moyenne']:.1f} (de {e['min']} à {e['max']})"
        print(f"{libelles[e['iterative_scan']]:31} | {res:>17} | {e['sans_resultat']:>5} | "
              f"{e['rappel'] * 100:>8.1f} % | {e['mediane_ms']:>6.2f} ms")
    print(f"\nPlans d'exécution : 1 et 2 : {r['essais'][0]['plan']} ; 3 : {r['essais'][2]['plan']}")
    print("\n1. Le filtre s'applique après le parcours de l'index : il ne reste que les quelques lignes du bon type.")
    print("2. Le parcours itératif continue tant qu'il manque des résultats.")
    print("3. Le planificateur de Postgres choisit un chemin selon la sélectivité estimée du filtre.")


def main() -> None:
    parseur = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parseur.add_argument("etape", choices=["preparer", "exact", "hnsw", "cout", "filtre"])
    parseur.add_argument("--questions", type=int, default=20,
                         help="exact : nombre de questions chronométrées (20 par défaut)")
    ajouter_options(parseur)
    args = parseur.parse_args()

    if args.etape == "preparer":
        if not args.live:
            erreur("la préparation se lance en direct : uv run echelle.py preparer --live")
        preparer()
        return

    calculs = {"exact": lambda: etape_exact(args.questions), "hnsw": etape_hnsw,
               "cout": etape_cout, "filtre": etape_filtre}
    affichages = {"exact": afficher_exact, "hnsw": afficher_hnsw, "cout": afficher_cout, "filtre": afficher_filtre}
    demo = Demo(__file__, args)
    if args.live:
        print(f"{GRAS}[direct · Postgres sur ce poste]{NORMAL}")
    resultat = demo.executer(args.etape, calculs[args.etape], rejouer=affichages[args.etape])
    if args.live:
        affichages[args.etape](resultat)


if __name__ == "__main__":
    main()
