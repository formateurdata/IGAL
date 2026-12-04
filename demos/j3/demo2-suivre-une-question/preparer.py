# /// script
# requires-python = ">=3.10"
# dependencies = ["openai>=2.0", "neo4j>=5.28", "psycopg[binary]>=3.2"]
# ///
"""Démo 2 du jour 3, la veille : construit le graphe du SI dans Neo4j.

  uv run preparer.py

Le graphe de la slide S7, construit sans appel au modèle de langage :
- depuis la GMAO (Postgres, rôle en lecture seule) : rames, ordres de travail,
  capteurs posés et lots ;
- depuis la GED : les documents du catalogue et les 117 extraits du jour 2, avec leur
  statut et leurs droits ;
- par les identifiants : chaque extrait relié aux rames, ordres de travail, documents
  et lots qu'il cite ; une note de sécurité relié aux lots cités dans son objet.

Puis les vecteurs des 117 extraits (API OpenAI, modèle EMBEDDINGS, par défaut
text-embedding-3-small ; OpenRouter en secours) et un index vectoriel dans Neo4j, pour
la recherche vectorielle de l'assistant. Coût : environ 40 000 tokens, moins d'un centime.

Ce script fait ce que font les TP 1 et 2 : il n'est remis aux stagiaires qu'avec la démo 2.
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from commun import GRAS, NORMAL, charger_env, cible_locale, config_api, erreur, modele_embeddings, tableau, titre  # noqa: E402

RACINE = Path(__file__).resolve().parents[3]
CATALOGUE = RACINE / "tps" / "j2-corpus" / "catalogue.json"
EXTRAITS = RACINE / "tps" / "j2-tp1-du-document-aux-extraits" / "extraits.jsonl"

RE_OT = re.compile(r"\bOT-\d{4}-\d{4}\b")
RE_DOC = re.compile(r"\b(?:PR-MAINT-\d{4}|NS-\d{4}-\d{2}|REX-\d{4}-\d{2}|RI-\d{4}-\d{4})\b")
RE_RAME = re.compile(r"\b[Rr]ames?\W{1,5}(\d{1,2}(?:(?:\s*,\s*|\s+et\s+)\d{1,2})*)\b")
RE_LOT = re.compile(r"\blots?\b\D{0,25}?(20\d\d-\d\d)\b")


def cites(texte: str) -> dict:
    rames = {int(n) for groupe in RE_RAME.findall(texte) for n in re.findall(r"\d+", groupe)}
    return {"ot": sorted(set(RE_OT.findall(texte))), "doc": sorted(set(RE_DOC.findall(texte))),
            "rame": sorted(rames), "lot": sorted(set(RE_LOT.findall(texte)))}


def main() -> None:
    charger_env()
    import psycopg
    from neo4j import GraphDatabase
    from openai import OpenAI

    config = config_api()
    if not config["cle"]:
        erreur("OPENROUTER_API_KEY est vide (et OPENAI_API_KEY aussi) : renseignez demos/.env.")

    url_gmao = os.environ.get("GMAO_URL", "postgresql://assistant_lecture:lecture-seule@localhost:5432/igal")
    url_neo4j = os.environ.get("NEO4J_URL", "bolt://localhost:7687")
    try:
        base = psycopg.connect(url_gmao, connect_timeout=5)
    except psycopg.OperationalError as e:
        erreur(f"la GMAO ne répond pas ({e}).\nLancez docker compose --profile j3 up -d, puis uv run ../charger_gmao.py")
    pilote = GraphDatabase.driver(url_neo4j, auth=("neo4j", os.environ.get("NEO4J_MOT_DE_PASSE", "igal-demo")))
    try:
        pilote.verify_connectivity()
    except Exception as e:  # noqa: BLE001
        erreur(f"Neo4j ne répond pas sur {url_neo4j} ({e}).")

    def ecrire(cypher: str, **p) -> None:
        pilote.execute_query(cypher, **p)

    titre("1. Contraintes d'unicité")
    cible_locale(url_neo4j, "Effacer tout le graphe Neo4j avant de le recharger")
    ecrire("MATCH (n) DETACH DELETE n")
    for label, prop in [("Rame", "numero"), ("OrdreTravail", "id"), ("Capteur", "numero_serie"),
                        ("Lot", "id"), ("Document", "id"), ("Extrait", "id")]:
        ecrire(f"CREATE CONSTRAINT {label.lower()}_unique IF NOT EXISTS FOR (n:{label}) REQUIRE n.{prop} IS UNIQUE")
    print("6 contraintes : un nœud par rame, ordre de travail, capteur, lot, document et extrait.")

    titre("2. La GMAO")
    with base:
        rames = base.execute("SELECT numero, etat FROM rames").fetchall()
        lots = base.execute("SELECT lot, reference FROM lots").fetchall()
        ots = base.execute("SELECT ordre_travail, rame, type, statut, motif, rapport FROM ordres_travail").fetchall()
        capteurs = base.execute("SELECT numero_serie, reference, lot, rame, essieu, pose_le FROM capteurs_poses").fetchall()
    ecrire("UNWIND $l AS x MERGE (r:Rame {numero: x[0]}) SET r.etat = x[1]", l=[list(r) for r in rames])
    ecrire("UNWIND $l AS x MERGE (l:Lot {id: x[0]}) SET l.reference = x[1]", l=[list(r) for r in lots])
    ecrire("""UNWIND $l AS x
              MATCH (r:Rame {numero: x.rame})
              MERGE (o:OrdreTravail {id: x.id}) SET o.type = x.type, o.statut = x.statut, o.motif = x.motif
              MERGE (r)-[:A_POUR_OT]->(o)""",
           l=[{"id": o[0], "rame": o[1], "type": o[2], "statut": o[3], "motif": o[4]} for o in ots])
    ecrire("""UNWIND $l AS x
              MATCH (r:Rame {numero: x.rame}), (l:Lot {id: x.lot})
              MERGE (c:Capteur {numero_serie: x.serie}) SET c.reference = x.reference, c.pose_le = x.pose
              MERGE (r)-[p:PORTE]->(c) SET p.essieu = x.essieu
              MERGE (c)-[:DU_LOT]->(l)""",
           l=[{"serie": c[0], "reference": c[1], "lot": c[2], "rame": c[3], "essieu": c[4], "pose": c[5].isoformat()}
              for c in capteurs])
    print(f"{len(rames)} rames, {len(ots)} ordres de travail, {len(capteurs)} capteurs, {len(lots)} lots.")

    titre("3. La GED : documents et extraits")
    catalogue = json.loads(CATALOGUE.read_text(encoding="utf-8"))["documents"]
    ecrire("""UNWIND $l AS x
              MERGE (d:Document {id: x.reference + ' v' + toString(x.version)})
              SET d.reference = x.reference, d.version = x.version, d.titre = x.titre, d.type = x.type,
                  d.statut = x.statut, d.droits = x.droits""", l=catalogue)
    extraits = [json.loads(l) for l in EXTRAITS.read_text(encoding="utf-8").splitlines() if l.strip()]
    ecrire("""UNWIND $l AS x
              MATCH (d:Document {id: x.reference + ' v' + toString(x.version)})
              MERGE (e:Extrait {id: x.id})
              SET e.reference = x.reference, e.version = x.version, e.section = x.section,
                  e.texte = x.texte, e.statut = x.statut, e.droits = x.droits
              MERGE (e)-[:PARTIE_DE]->(d)""", l=extraits)
    # l'ordre de travail renvoie au rapport en vigueur qui porte sa référence
    ecrire("""UNWIND $l AS x
              MATCH (o:OrdreTravail {id: x.id}), (d:Document {reference: x.rapport, statut: 'en vigueur'})
              MERGE (o)-[:DOCUMENTE_PAR]->(d)""",
           l=[{"id": o[0], "rapport": o[5]} for o in ots if o[5]])
    print(f"{len(catalogue)} documents, {len(extraits)} extraits.")

    titre("4. Les identifiants cités par chaque extrait")
    citations, inconnues = [], []
    numeros = {r[0] for r in rames}
    for e in extraits:
        c = cites(e["texte"])
        for n in c["rame"]:
            (citations if n in numeros else inconnues).append({"e": e["id"], "label": "Rame", "cle": n})
        citations += [{"e": e["id"], "label": "OrdreTravail", "cle": x} for x in c["ot"]]
        citations += [{"e": e["id"], "label": "Lot", "cle": x} for x in c["lot"]]
        citations += [{"e": e["id"], "label": "Document", "cle": x} for x in c["doc"] if x != e["reference"]]
    # une référence citée désigne la version en vigueur du document
    for label, motif in [("Rame", "{numero: x.cle}"), ("OrdreTravail", "{id: x.cle}"), ("Lot", "{id: x.cle}"),
                         ("Document", "{reference: x.cle, statut: 'en vigueur'}")]:
        ecrire(f"""UNWIND $l AS x MATCH (e:Extrait {{id: x.e}}), (n:{label} {motif})
                   MERGE (e)-[:CITE]->(n)""", l=[c for c in citations if c["label"] == label])
    # une note de sécurité vise les lots cités dans son objet
    ecrire("""MATCH (e:Extrait)-[:PARTIE_DE]->(d:Document {type: 'note de sécurité'})
              WHERE e.section STARTS WITH '1.'
              MATCH (e)-[:CITE]->(l:Lot)
              MERGE (d)-[:VISE]->(l)""")
    lignes = [[x["type"], x["n"]] for x in pilote.execute_query(
        "MATCH ()-[r]->() RETURN type(r) AS type, count(*) AS n ORDER BY n DESC").records]
    tableau(["Relation", "Nombre"], lignes)
    if inconnues:
        print("\nCitations d'une rame absente de la GMAO : "
              + ", ".join(f"{c['e']} (rame {c['cle']})" for c in inconnues))

    chemin = pilote.execute_query("""
        MATCH (:Rame {numero: 12})-[p:PORTE]->(c:Capteur)-[:DU_LOT]->(l:Lot)<-[:VISE]-(n:Document)
        RETURN p.essieu AS essieu, c.numero_serie AS serie, l.id AS lot, n.id AS note""").records
    print()
    for r in chemin:
        print(f"Rame 12, essieu {r['essieu']}, capteur {r['serie']}, lot {r['lot']}, visé par {r['note']}")

    titre("5. Les vecteurs des extraits, et l'index vectoriel")
    modele = modele_embeddings(config)
    client = OpenAI(base_url=config["base_url"], api_key=config["cle"])
    vecteurs, tokens = [], 0
    for debut in range(0, len(extraits), 100):
        reponse = client.embeddings.create(model=modele, input=[e["texte"] for e in extraits[debut:debut + 100]])
        vecteurs += [d.embedding for d in reponse.data]
        tokens += reponse.usage.total_tokens
    ecrire("UNWIND $l AS x MATCH (e:Extrait {id: x.id}) SET e.embedding = x.v",
           l=[{"id": e["id"], "v": v} for e, v in zip(extraits, vecteurs)])
    ecrire("DROP INDEX extraits_vecteurs IF EXISTS")
    # droits et statut déclarés dans l'index : la recherche les filtre dans l'index même
    ecrire(f"""CREATE VECTOR INDEX extraits_vecteurs FOR (e:Extrait) ON (e.embedding)
               WITH [e.droits, e.statut]
               OPTIONS {{indexConfig: {{`vector.dimensions`: {len(vecteurs[0])},
                                        `vector.similarity_function`: 'cosine'}}}}""")
    ecrire("CALL db.awaitIndexes(120)")
    print(f"{len(vecteurs)} vecteurs de {len(vecteurs[0])} dimensions, par {modele} ({config['fournisseur']}) :"
          f" {tokens} tokens.")

    pilote.close()
    print(f"\n{GRAS}Graphe prêt.{NORMAL} Neo4j Browser : http://localhost:7474 (neo4j / igal-demo)")


if __name__ == "__main__":
    main()
