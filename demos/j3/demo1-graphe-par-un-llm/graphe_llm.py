# /// script
# requires-python = ">=3.10"
# dependencies = ["openai>=2.0", "pydantic>=2.9", "neo4j>=5.28", "psycopg[binary]>=3.2"]
# ///
"""Démo 1 du jour 3 : un graphe extrait par un LLM.

Étapes :
  extraire   six documents (rapports, notes de sécurité, retours d'expérience) donnés au
             modèle, qui en extrait entités et relations ; le résultat est chargé dans
             une base Neo4j à part (service neo4j-llm)
  graphe     ce que contient cette base : nœuds et relations par type
  doublons   la même chose sous plusieurs noms, et des capteurs que le texte ne distingue pas
  faits      huit faits cherchés dans le graphe extrait, comparés à la GMAO
  cout       tokens, durée et coût de l'extraction, comparés à la lecture des tables

Modes :
  python3 graphe_llm.py <étape>                       répétition : rejoue la sortie enregistrée
  uv run graphe_llm.py <étape> --live                 direct : appelle le modèle, interroge les bases
  uv run graphe_llm.py <étape> --live --enregistrer   direct, et enregistre pour le plan B

Modèle : MODELE par OpenRouter (OPENROUTER_API_KEY dans demos/.env) ; l'API OpenAI directe
en secours (OPENAI_API_KEY seule).

Services : `docker compose --profile j3 up -d` et `docker compose up -d neo4j-llm` (dans demos/),
puis `uv run ../charger_gmao.py` (dans demos/j3/). Après la démo : `docker compose stop neo4j-llm`.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Literal

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from commun import GRAS, NORMAL, Demo, ajouter_options, cible_locale, dollars, entier, erreur, tableau, tarifs, titre  # noqa: E402

ICI = Path(__file__).resolve().parent
CORPUS = ICI.parents[2] / "tps" / "j2-corpus" / "documents"
DERNIERE = ICI / "derniere-extraction.json"

DOCUMENTS = [
    "RI-2026-0871_rapport.md",
    "RI-2026-0874_rapport.md",
    "NS-2026-14_capteurs-de-vitesse.md",
    "NS-2025-31_freinages-urgence-repetes.md",
    "REX-2025-07_fissures-apres-freinages-urgence.md",
    "REX-2026-02_jeu-des-capteurs-de-vitesse.md",
]

TYPES_ENTITE = ["Rame", "OrdreTravail", "Document", "Capteur", "Lot"]
TYPES_RELATION = ["A_POUR_OT", "DOCUMENTE_PAR", "PORTE", "DU_LOT", "VISE"]

# Le même modèle de graphe que la slide S7, sans les extraits.
CONSIGNE = """Tu extrais un graphe de connaissances d'un document de maintenance ferroviaire.

Types d'entités :
- Rame : une rame de la flotte ;
- OrdreTravail : un ordre de travail de la GMAO (« OT-... ») ;
- Document : un rapport d'intervention, une note de sécurité, une procédure, un retour d'expérience ;
- Capteur : un capteur posé sur un essieu ;
- Lot : un lot de fabrication de pièces.

Relations, dans ce sens :
- Rame A_POUR_OT OrdreTravail
- OrdreTravail DOCUMENTE_PAR Document
- Rame PORTE Capteur
- Capteur DU_LOT Lot
- Document VISE Lot

Le document lui-même est une entité Document. Extrais toutes les entités et toutes les
relations que le texte affirme, et seulement celles-là. Dans les relations, reprends
exactement le nom donné à l'entité dans la liste des entités."""


def secondes(x: float) -> str:
    return f"{x:.1f} s".replace(".", ",")


def lire_document(nom: str) -> str:
    chemin = CORPUS / nom
    if not chemin.exists():
        erreur(f"{chemin} introuvable : le corpus du jour 2 doit être dans tps/j2-corpus/.")
    return chemin.read_text(encoding="utf-8")


def reference_du_fichier(nom: str) -> str:
    return re.match(r"([A-Z]+(?:-MAINT)?-\d{4}-?\d*)", nom).group(1).rstrip("-")


# ---------------------------------------------------------------------------
# Normaliser les noms : retrouver la même chose sous des noms différents
# ---------------------------------------------------------------------------

def cle(type_: str, nom: str) -> str:
    """Une clé de comparaison, calculée par l'application et non par le modèle."""
    haut = nom.upper()
    if type_ == "Rame":
        m = re.search(r"\d+", nom)
        return f"rame {int(m.group())}" if m else nom.lower()
    if type_ == "OrdreTravail":
        m = re.search(r"(\d{4})\D{0,3}(\d{4})", nom)
        return f"OT-{m.group(1)}-{m.group(2)}" if m else nom.lower()
    if type_ == "Document":
        m = re.search(r"(PR\W*MAINT|REX|RI|NS)\W*(\d{4})(?:\W*(\d{2,4}))?", haut)
        if m:
            prefixe = "PR-MAINT" if "MAINT" in m.group(1) else m.group(1)
            return "-".join(p for p in (prefixe, m.group(2), m.group(3)) if p)
        return nom.lower()
    if type_ == "Lot":
        m = re.search(r"(20\d\d)\D?(\d\d)\b", nom)
        return f"lot {m.group(1)}-{m.group(2)}" if m else nom.lower()
    if type_ == "Capteur":
        return "CV-2210" if re.search(r"CV\W*2210", haut) else nom.lower()
    return nom.lower()


# ---------------------------------------------------------------------------
# Connexions
# ---------------------------------------------------------------------------

def neo4j_llm():
    from neo4j import GraphDatabase
    url = os.environ.get("NEO4J_LLM_URL", "bolt://localhost:7688")
    pilote = GraphDatabase.driver(url, auth=("neo4j", os.environ.get("NEO4J_MOT_DE_PASSE", "igal-demo")))
    try:
        pilote.verify_connectivity()
    except Exception as e:  # noqa: BLE001
        erreur(f"la base Neo4j du graphe extrait ne répond pas sur {url} ({e}).\n"
               "Allumez-la, dans demos/ : docker compose up -d neo4j-llm")
    return pilote


def gmao():
    import psycopg
    url = os.environ.get("GMAO_URL", "postgresql://assistant_lecture:lecture-seule@localhost:5432/igal")
    try:
        return psycopg.connect(url, connect_timeout=5)
    except psycopg.OperationalError as e:
        erreur(f"la GMAO ne répond pas ({e}).\nLancez : docker compose --profile j3 up -d, puis uv run ../charger_gmao.py")


def requete(pilote, cypher: str, **parametres) -> list[dict]:
    with pilote.session() as session:
        return [dict(r) for r in session.run(cypher, **parametres)]


# ---------------------------------------------------------------------------
# Étape extraire
# ---------------------------------------------------------------------------

def schema_graphe():
    from pydantic import BaseModel, Field

    class Entite(BaseModel):
        nom: str = Field(description="Le nom de l'entité, tel qu'il est écrit dans le texte")
        type: Literal["Rame", "OrdreTravail", "Document", "Capteur", "Lot"]

    class Relation(BaseModel):
        source: str = Field(description="Le nom de l'entité de départ, repris de la liste des entités")
        type: Literal["A_POUR_OT", "DOCUMENTE_PAR", "PORTE", "DU_LOT", "VISE"]
        cible: str = Field(description="Le nom de l'entité d'arrivée, repris de la liste des entités")

    class Graphe(BaseModel):
        entites: list[Entite]
        relations: list[Relation]

    return Graphe


def extraire_un(demo: Demo, client, nom: str) -> dict:
    texte = lire_document(nom)
    debut = time.perf_counter()
    try:
        reponse = client.responses.parse(model=demo.modele, instructions=CONSIGNE, input=texte,
                                         text_format=schema_graphe())
    except Exception as e:  # noqa: BLE001
        return {"document": reference_du_fichier(nom), "erreur": str(e)[:300],
                "duree": round(time.perf_counter() - debut, 2)}
    duree = time.perf_counter() - debut
    graphe = reponse.output_parsed
    usage = reponse.usage
    return {
        "document": reference_du_fichier(nom),
        "entites": [e.model_dump() for e in graphe.entites] if graphe else [],
        "relations": [r.model_dump() for r in graphe.relations] if graphe else [],
        "entree": usage.input_tokens if usage else 0,
        "sortie": usage.output_tokens if usage else 0,
        "duree": round(duree, 2),
    }


def charger(pilote, resultats: list[dict]) -> dict:
    """Charge le graphe extrait tel quel : un nœud par nom différent, comme le ferait un MERGE naïf."""
    cible_locale(os.environ.get("NEO4J_LLM_URL", "bolt://localhost:7688"), "Effacer le graphe extrait avant de le recharger")
    requete(pilote, "MATCH (n) DETACH DELETE n")
    non_declarees = 0
    for r in resultats:
        types = {}
        for e in r.get("entites", []):
            types.setdefault(e["nom"], e["type"])
            # le label vient d'une liste fermée : il peut être placé dans la requête
            requete(pilote, f"MERGE (n:{e['type']} {{nom: $nom}}) SET n.cle = $cle, "
                            "n.documents = CASE WHEN $doc IN coalesce(n.documents, []) THEN n.documents "
                            "ELSE coalesce(n.documents, []) + $doc END",
                    nom=e["nom"], cle=cle(e["type"], e["nom"]), doc=r["document"])
        for rel in r.get("relations", []):
            ts, tc = types.get(rel["source"]), types.get(rel["cible"])
            if not ts or not tc:
                non_declarees += 1
                continue
            requete(pilote, f"MATCH (a:{ts} {{nom: $s}}), (b:{tc} {{nom: $c}}) MERGE (a)-[x:{rel['type']}]->(b) "
                            "SET x.documents = CASE WHEN $doc IN coalesce(x.documents, []) THEN x.documents "
                            "ELSE coalesce(x.documents, []) + $doc END",
                    s=rel["source"], c=rel["cible"], doc=r["document"])
    return {"relations_non_chargees": non_declarees}


def etape_extraire(demo: Demo) -> None:
    titre("Extraire un graphe de six documents, par le modèle")

    def calcul():
        client = demo.client()
        debut = time.perf_counter()
        with ThreadPoolExecutor(max_workers=len(DOCUMENTS)) as pool:
            resultats = list(pool.map(lambda nom: extraire_un(demo, client, nom), DOCUMENTS))
        total = round(time.perf_counter() - debut, 2)
        pilote = neo4j_llm()
        bilan = charger(pilote, resultats)
        pilote.close()
        sortie = {"documents": resultats, "duree_totale": total, **bilan,
                  "fournisseur": demo.config["fournisseur"], "modele": demo.modele,
                  "le": datetime.now().strftime("%Y-%m-%d %H:%M")}
        DERNIERE.write_text(json.dumps(sortie, ensure_ascii=False, indent=2), encoding="utf-8")
        afficher(sortie)
        return sortie

    def afficher(s):
        lignes = []
        for r in s["documents"]:
            if "erreur" in r:
                lignes.append([r["document"], "erreur", "", "", "", secondes(r['duree'])])
            else:
                lignes.append([r["document"], len(r["entites"]), len(r["relations"]),
                               entier(r["entree"]), entier(r["sortie"]), secondes(r['duree'])])
        tableau(["Document", "Entités", "Relations", "Tokens entrée", "Tokens sortie", "Durée"], lignes)
        erreurs = [r for r in s["documents"] if "erreur" in r]
        for r in erreurs:
            print(f"  {r['document']} : {r['erreur']}")
        print(f"\nSix appels en parallèle : {secondes(s['duree_totale'])} au total.")
        if s.get("relations_non_chargees"):
            print(f"{s['relations_non_chargees']} relations désignent une entité absente de la liste du modèle : non chargées.")
        exemple = next((r for r in s["documents"] if r["document"] == "RI-2026-0871" and "erreur" not in r), None)
        if exemple:
            print(f"\n{GRAS}Ce que le modèle a extrait de RI-2026-0871{NORMAL}")
            for e in exemple["entites"]:
                print(f"  {e['type']:13} {e['nom']}")
            for x in exemple["relations"]:
                print(f"  {x['source']}  -{x['type']}->  {x['cible']}")
        print("\nChargé dans la base Neo4j à part : http://localhost:7475 (bolt://localhost:7688)")

    demo.executer("extraire", calcul, afficher)


# ---------------------------------------------------------------------------
# Étapes graphe et doublons
# ---------------------------------------------------------------------------

def etape_graphe(demo: Demo) -> None:
    titre("Ce que contient la base du graphe extrait")

    def calcul():
        pilote = neo4j_llm()
        noeuds = requete(pilote, "MATCH (n) RETURN labels(n)[0] AS type, count(*) AS n ORDER BY n DESC")
        relations = requete(pilote, "MATCH ()-[r]->() RETURN type(r) AS type, count(*) AS n ORDER BY n DESC")
        pilote.close()
        s = {"noeuds": noeuds, "relations": relations}
        afficher(s)
        return s

    def afficher(s):
        tableau(["Nœuds", "Nombre"], [[x["type"], x["n"]] for x in s["noeuds"]])
        print()
        tableau(["Relations", "Nombre"], [[x["type"], x["n"]] for x in s["relations"]])
        print("\nDans Neo4j Browser (http://localhost:7475, utilisateur neo4j, mot de passe igal-demo) :")
        print("  MATCH (n)-[r]->(m) RETURN n, r, m")

    demo.executer("graphe", calcul, afficher)


def etape_doublons(demo: Demo) -> None:
    titre("La même chose sous plusieurs noms")

    def calcul():
        pilote = neo4j_llm()
        groupes = requete(pilote, """
            MATCH (n) WHERE NOT n:Capteur
            WITH labels(n)[0] AS type, n.cle AS cle, collect(n.nom) AS noms
            WHERE size(noms) > 1
            RETURN type, cle, noms ORDER BY type, cle""")
        capteurs = requete(pilote, """
            MATCH (c:Capteur)
            OPTIONAL MATCH (c)-[:PORTE]-(r:Rame)
            OPTIONAL MATCH (c)-[:DU_LOT]-(l:Lot)
            RETURN c.nom AS nom, collect(DISTINCT r.cle) AS rames, collect(DISTINCT l.cle) AS lots,
                   c.documents AS documents
            ORDER BY nom""")
        pilote.close()
        s = {"groupes": groupes, "capteurs": capteurs}
        afficher(s)
        return s

    def afficher(s):
        if s["groupes"]:
            tableau(["Type", "Clé calculée", "Noms donnés par le modèle"],
                    [[g["type"], g["cle"], " | ".join(g["noms"])] for g in s["groupes"]])
        else:
            print("Aucun doublon de rame, d'ordre de travail, de document ou de lot avec ce modèle.")
        print(f"\n{GRAS}Les capteurs : {len(s['capteurs'])} nœuds{NORMAL}")
        tableau(["Nœud Capteur", "Rames reliées", "Lots reliés", "Documents"],
                [[c["nom"], ", ".join(x.replace("rame ", "") for x in c["rames"]) or "-",
                  ", ".join(x.replace("lot ", "") for x in c["lots"]) or "-", ", ".join(c["documents"] or [])]
                 for c in s["capteurs"]])
        print("\nLe texte ne donne aucun numéro de série : le modèle ne peut pas savoir quel capteur est lequel.")

    demo.executer("doublons", calcul, afficher)


# ---------------------------------------------------------------------------
# Étape faits
# ---------------------------------------------------------------------------

def oui_non(lignes: list[dict]) -> str:
    return "oui" if lignes and lignes[0]["n"] > 0 else "non"


def etape_faits(demo: Demo) -> None:
    titre("Huit faits : le graphe extrait, puis la GMAO")

    def calcul():
        pilote = neo4j_llm()
        q = lambda c, **p: requete(pilote, c, **p)  # noqa: E731
        llm = {
            "f1": oui_non(q("MATCH (:Rame {cle: 'rame 12'})-[:A_POUR_OT]->(:OrdreTravail {cle: 'OT-2026-0871'}) RETURN count(*) AS n")),
            "f2": oui_non(q("MATCH (:OrdreTravail {cle: 'OT-2026-0871'})-[:DOCUMENTE_PAR]->(:Document {cle: 'RI-2026-0871'}) RETURN count(*) AS n")),
            "f3": oui_non(q("MATCH (:Rame {cle: 'rame 12'})-[:PORTE]->(:Capteur)-[:DU_LOT]->(:Lot {cle: 'lot 2025-11'}) RETURN count(*) AS n")),
            "f4": oui_non(q("MATCH (:Document {cle: 'NS-2026-14'})-[:VISE]->(:Lot {cle: 'lot 2025-11'}) RETURN count(*) AS n")),
            "f5": ", ".join(r["r"] for r in q("MATCH (r:Rame)-[:A_POUR_OT]->(:OrdreTravail {cle: 'OT-2026-0874'}) RETURN DISTINCT r.cle AS r ORDER BY r")) or "aucune rame",
            "f6": oui_non(q("MATCH (:Rame {cle: 'rame 9'})-[:PORTE]->(:Capteur)-[:DU_LOT]->(:Lot {cle: 'lot 2025-11'}) RETURN count(*) AS n")),
            "f7": "rames " + ", ".join(sorted({r["r"].replace("rame ", "") for r in q("MATCH (r:Rame)-[:PORTE]->(:Capteur)-[:DU_LOT]->(:Lot {cle: 'lot 2025-11'}) RETURN DISTINCT r.cle AS r")}, key=lambda x: int(x) if x.isdigit() else 99)),
            "f8": oui_non(q("MATCH (c:Capteur)<-[:PORTE]-(r:Rame) WITH c, count(DISTINCT r.cle) AS k WHERE k > 1 RETURN count(c) AS n")),
        }
        pilote.close()
        if llm["f7"] == "rames ":
            llm["f7"] = "aucune"
        with gmao() as base:
            un =lambda sql, *p: base.execute(sql, p).fetchone()  # noqa: E731
            rame_0871, rapport_0871 = un("SELECT rame, rapport FROM ordres_travail WHERE ordre_travail = 'OT-2026-0871'")
            serie, lot_12 = un("SELECT numero_serie, lot FROM capteurs_poses WHERE rame = 12 AND essieu = 4")
            rame_0874, = un("SELECT rame FROM ordres_travail WHERE ordre_travail = 'OT-2026-0874'")
            lot_9, pose_9, ot_9 = un("SELECT lot, pose_le, ordre_travail FROM capteurs_poses WHERE rame = 9 AND essieu = 2")
            rames_lot = [r[0] for r in base.execute("SELECT DISTINCT rame FROM capteurs_poses WHERE lot = '2025-11' ORDER BY rame")]
            nb, series = un("SELECT count(*), count(DISTINCT numero_serie) FROM capteurs_poses")
        verite = {
            "f1": f"oui (rame {rame_0871})",
            "f2": f"oui ({rapport_0871})" if rapport_0871 == "RI-2026-0871" else str(rapport_0871),
            "f3": f"oui ({serie}, lot {lot_12})" if lot_12 == "2025-11" else f"non (lot {lot_12})",
            "f4": "absent des tables : seule la note le dit",
            "f5": f"rame {rame_0874}",
            "f6": f"non : lot {lot_9} depuis le {pose_9:%d/%m/%Y} ({ot_9})",
            "f7": "rames " + ", ".join(str(r) for r in rames_lot),
            "f8": f"non : {nb} capteurs, {series} numéros de série",
        }
        s = {"llm": llm, "gmao": verite}
        afficher(s)
        return s

    def afficher(s):
        faits = [
            ("f1", "La rame 12 a pour OT OT-2026-0871"),
            ("f2", "OT-2026-0871 est documenté par RI-2026-0871"),
            ("f3", "Le capteur de la rame 12 est du lot 2025-11"),
            ("f4", "NS-2026-14 vise le lot 2025-11"),
            ("f5", "La rame de OT-2026-0874"),
            ("f6", "La rame 9 porte un capteur du lot 2025-11"),
            ("f7", "Les rames qui portent un capteur du lot 2025-11"),
            ("f8", "Un même capteur sur plusieurs rames"),
        ]
        tableau(["Fait", "Graphe extrait par le LLM", "GMAO"],
                [[texte, s["llm"][k], s["gmao"][k]] for k, texte in faits])

    demo.executer("faits", calcul, afficher)


# ---------------------------------------------------------------------------
# Étape cout
# ---------------------------------------------------------------------------

def etape_cout(demo: Demo) -> None:
    titre("Ce que coûte l'extraction, et ce que coûte la lecture des tables")

    def calcul():
        if not DERNIERE.exists():
            erreur("aucune extraction en direct sur ce poste : lancez d'abord l'étape extraire avec --live.")
        derniere = json.loads(DERNIERE.read_text(encoding="utf-8"))
        docs = [d for d in derniere["documents"] if "erreur" not in d]
        entree = sum(d["entree"] for d in docs)
        sortie = sum(d["sortie"] for d in docs)
        with gmao() as base:
            debut = time.perf_counter()
            lignes = sum(len(base.execute(f"SELECT * FROM {t}").fetchall())
                         for t in ("rames", "ordres_travail", "capteurs_poses", "lots"))
            duree_sql = time.perf_counter() - debut
        s = {"documents": len(docs), "entree": entree, "sortie": sortie,
             "duree": derniere["duree_totale"], "duree_par_document": sum(d["duree"] for d in docs) / max(len(docs), 1),
             "fournisseur": derniere.get("fournisseur"), "modele": derniere["modele"],
             "tarifs": tarifs(derniere["modele"]), "lignes_sql": lignes, "duree_sql": round(duree_sql, 4)}
        afficher(s)
        return s

    def afficher(s):
        t = s.get("tarifs") or tarifs(s["modele"])
        cout = None
        if t["entree"] is not None and t["sortie"] is not None:
            cout = (s["entree"] * t["entree"] + s["sortie"] * t["sortie"]) / 1e6
        par_doc = cout / s["documents"] if cout is not None and s["documents"] else None
        tableau(["", "Extraction par le LLM", "Lecture des tables"], [
            ["Source", f"{s['documents']} documents", f"4 tables, {s['lignes_sql']} lignes"],
            ["Tokens", f"{entier(s['entree'])} + {entier(s['sortie'])}", "0"],
            ["Durée", f"{secondes(s['duree'])} en parallèle", f"{s['duree_sql'] * 1000:.0f} ms"],
            ["Coût du modèle", dollars(cout), "0 (aucun appel au modèle)"],
        ])
        if par_doc is not None:
            print(f"\nPour 2 000 documents (l'hypothèse de la slide S25) : {dollars(par_doc * 2000, 2)} à chaque passage,"
                  " à refaire à chaque nouvelle version d'un document.")
        else:
            print("\nTarifs non disponibles (OpenRouter injoignable) : renseignez PRIX_ENTREE et PRIX_SORTIE"
                  " dans demos/.env.")
        print("Et la GMAO reste la seule à savoir ce qui a changé depuis la publication du document.")

    demo.executer("cout", calcul, afficher)


ETAPES = {"extraire": etape_extraire, "graphe": etape_graphe, "doublons": etape_doublons,
          "faits": etape_faits, "cout": etape_cout}


def main() -> None:
    parseur = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parseur.add_argument("etape", choices=list(ETAPES))
    ajouter_options(parseur)
    args = parseur.parse_args()
    demo = Demo(__file__, args)
    ETAPES[args.etape](demo)


if __name__ == "__main__":
    main()
