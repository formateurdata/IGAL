"""TP 1 du jour 3 : du SI au graphe.

    uv run python graphe.py construire     lit la GMAO et les extraits, écrit le graphe dans Neo4j
    uv run python graphe.py compter        les nœuds et les relations, par type
    uv run python graphe.py chemin         le chemin de la rame 12 jusqu'à la note de sécurité
    uv run python graphe.py controler      trois contrôles de qualité du graphe

Complétez les trois blocs marqués « À compléter », dans l'ordre. Le reste est fourni.
Aucun appel au modèle. La configuration (GMAO_URL, NEO4J_URI, NEO4J_USERNAME, NEO4J_PASSWORD)
se lit dans tps/.env : voir l'énoncé.

Le graphe de la slide S7 :

    (Rame)-[:A_POUR_OT]->(OrdreTravail)-[:DOCUMENTE_PAR]->(Document)
    (Rame)-[:PORTE {essieu}]->(Capteur)-[:DU_LOT]->(Lot)<-[:VISE]-(Document)
    (Extrait)-[:PARTIE_DE]->(Document)
    (Extrait)-[:CITE]->(Rame | OrdreTravail | Document | Lot)
"""

import argparse
import re
import sys
from pathlib import Path

TP = Path(__file__).resolve().parent
if TP.name == "formateur":
    TP = TP.parent
sys.path.insert(0, str(TP.parent))
import outils_j3 as o  # noqa: E402


def ecrire(pilote, cypher, **parametres):
    """Exécute une requête Cypher d'écriture, avec ses paramètres."""
    pilote.execute_query(cypher, **parametres)


def lire(pilote, cypher, **parametres):
    """Exécute une requête Cypher de lecture ; renvoie une liste de dictionnaires."""
    return [r.data() for r in pilote.execute_query(cypher, **parametres).records]


# ---------------------------------------------------------------------------
# Fourni : les contraintes, et les rames comme exemple
# ---------------------------------------------------------------------------

CONTRAINTES = {
    "Rame": "numero",
    "OrdreTravail": "id",
    "Capteur": "numero_serie",
    "Lot": "id",
    "Document": "id",
    "Extrait": "id",
}


def creer_contraintes(pilote):
    """Un nœud par rame, ordre de travail, capteur, lot, document et extrait : la contrainte
    d'unicité interdit les doublons, et crée l'index qui rend MERGE rapide."""
    for label, propriete in CONTRAINTES.items():
        ecrire(
            pilote,
            f"CREATE CONSTRAINT {label.lower()}_unique IF NOT EXISTS "
            f"FOR (n:{label}) REQUIRE n.{propriete} IS UNIQUE",
        )


def ecrire_rames(base, pilote):
    """L'exemple à suivre : lire une table en SQL, puis l'écrire par un MERGE paramétré.

    UNWIND parcourt la liste passée en paramètre : une seule requête pour toutes les lignes.
    MERGE crée le nœud s'il n'existe pas, et le retrouve sinon : relancer ne crée aucun doublon.
    SET met à jour les propriétés à chaque passage."""
    lignes = base.execute(
        "SELECT numero, mise_en_service, etat FROM gmao.rames"
    ).fetchall()
    ecrire(
        pilote,
        """
        UNWIND $lignes AS x
        MERGE (r:Rame {numero: x.numero})
        SET r.mise_en_service = x.mise_en_service, r.etat = x.etat""",
        lignes=[
            {"numero": n, "mise_en_service": d.isoformat(), "etat": e}
            for n, d, e in lignes
        ],
    )
    return len(lignes)


# ---------------------------------------------------------------------------
# Bloc 1 · À compléter : les ordres de travail, les lots et les capteurs
# ---------------------------------------------------------------------------


def ecrire_gmao(base, pilote):
    """Lit trois tables de la GMAO et les écrit dans Neo4j, comme ecrire_rames().

    - gmao.ordres_travail (ordre_travail, rame, type, ouvert_le, clos_le, statut, motif, rapport) :
      un nœud OrdreTravail {id} par ligne, avec type, statut et motif, et la relation
      (Rame)-[:A_POUR_OT]->(OrdreTravail) ; garder aussi le rapport (ex. « RI-2026-0871 »)
      en propriété : il servira à relier l'ordre de travail à son document ;
    - gmao.lots (lot, reference, fabrique_le) : un nœud Lot {id} par ligne ;
    - gmao.capteurs_poses (numero_serie, reference, lot, rame, essieu, pose_le, ordre_travail) :
      un nœud Capteur {numero_serie}, la relation (Rame)-[:PORTE {essieu}]->(Capteur) et la
      relation (Capteur)-[:DU_LOT]->(Lot).

    Faites un MERGE par nœud et par relation, jamais un MERGE sur tout le motif : MERGE
    (a)-[:R]->(b) crée a et b s'ils manquent. Les dates se passent en texte : d.isoformat().
    Renvoie le nombre de lignes lues, par table : {"ordres_travail": ..., "lots": ..., "capteurs_poses": ...}."""
    ots = base.execute(
        "SELECT ordre_travail, rame, type, statut, motif, rapport "
        "FROM gmao.ordres_travail"
    ).fetchall()
    ecrire(
        pilote,
        """
        UNWIND $lignes AS x
        MATCH (r:Rame {numero: x.rame})
        MERGE (o:OrdreTravail {id: x.id})
        SET o.type = x.type, o.statut = x.statut, o.motif = x.motif, o.rapport = x.rapport
        MERGE (r)-[:A_POUR_OT]->(o)""",
        lignes=[
            {"id": i, "rame": r, "type": t, "statut": s, "motif": m, "rapport": rp}
            for i, r, t, s, m, rp in ots
        ],
    )

    lots = base.execute("SELECT lot, reference, fabrique_le FROM gmao.lots").fetchall()
    ecrire(
        pilote,
        """
        UNWIND $lignes AS x
        MERGE (l:Lot {id: x.id})
        SET l.reference = x.reference, l.fabrique_le = x.fabrique_le""",
        lignes=[
            {"id": i, "reference": r, "fabrique_le": f.isoformat()} for i, r, f in lots
        ],
    )

    capteurs = base.execute(
        "SELECT numero_serie, reference, lot, rame, essieu, pose_le "
        "FROM gmao.capteurs_poses"
    ).fetchall()
    ecrire(
        pilote,
        """
        UNWIND $lignes AS x
        MATCH (r:Rame {numero: x.rame})
        MATCH (l:Lot {id: x.lot})
        MERGE (c:Capteur {numero_serie: x.serie})
        SET c.reference = x.reference, c.pose_le = x.pose_le
        MERGE (r)-[p:PORTE]->(c)
        SET p.essieu = x.essieu
        MERGE (c)-[:DU_LOT]->(l)""",
        lignes=[
            {
                "serie": s,
                "reference": ref,
                "lot": l,
                "rame": r,
                "essieu": e,
                "pose_le": p.isoformat(),
            }
            for s, ref, l, r, e, p in capteurs
        ],
    )
    return {
        "ordres_travail": len(ots),
        "lots": len(lots),
        "capteurs_poses": len(capteurs),
    }


# ---------------------------------------------------------------------------
# Fourni : les documents et les extraits du jour 2
# ---------------------------------------------------------------------------


def ecrire_documents(pilote):
    """Les documents du catalogue et les 117 extraits, chacun relié à son document.
    Un document est identifié par sa référence et sa version : « PR-MAINT-0412 v3 »."""
    ecrire(
        pilote,
        """
        UNWIND $lignes AS x
        MERGE (d:Document {id: x.reference + ' v' + toString(x.version)})
        SET d.reference = x.reference, d.version = x.version, d.titre = x.titre,
            d.type = x.type, d.statut = x.statut, d.droits = x.droits""",
        lignes=o.catalogue(),
    )
    extraits = o.lire_extraits()
    ecrire(
        pilote,
        """
        UNWIND $lignes AS x
        MATCH (d:Document {id: x.reference + ' v' + toString(x.version)})
        MERGE (e:Extrait {id: x.id})
        SET e.reference = x.reference, e.version = x.version, e.section = x.section,
            e.texte = x.texte, e.statut = x.statut, e.droits = x.droits
        MERGE (e)-[:PARTIE_DE]->(d)""",
        lignes=extraits,
    )
    # l'ordre de travail est documenté par le rapport qui porte sa référence
    ecrire(
        pilote,
        """
        MATCH (o:OrdreTravail) WHERE o.rapport IS NOT NULL
        MATCH (d:Document {reference: o.rapport})
        MERGE (o)-[:DOCUMENTE_PAR]->(d)""",
    )
    return extraits


# ---------------------------------------------------------------------------
# Bloc 2 · À compléter : les identifiants cités par un extrait
# ---------------------------------------------------------------------------


def cites(texte):
    """Les identifiants que cite un texte, repérés par des expressions régulières.

    Renvoie un dictionnaire de cinq listes triées, sans doublon :
    - "ordres_travail" : OT-2026-0871 (OT, tiret, 4 chiffres, tiret, 4 chiffres) ;
    - "documents" : PR-MAINT-0412, NS-2026-14, REX-2025-07, RI-2026-0871 ;
    - "references" : les références de capteur, CV-2210, CT-3300, CP-1450 (2 lettres, tiret, 4 chiffres) ;
    - "lots" : le numéro d'un lot, « 2025-11 » dans « lot 2025-11 » ou « du lot 2025-11 » ;
    - "rames" : les numéros, en entiers : « rame 12 » donne [12], « rames 4 et 15 » donne [4, 15].

    Exemples :
    cites("Rame 12, OT-2026-0871, selon PR-MAINT-0388")
      -> {"ordres_travail": ["OT-2026-0871"], "documents": ["PR-MAINT-0388"], "references": [],
          "lots": [], "rames": [12]}
    cites("capteurs CV-2210 du lot 2025-11 des rames 4 et 15")
      -> {"ordres_travail": [], "documents": [], "references": ["CV-2210"], "lots": ["2025-11"],
          "rames": [4, 15]}"""
    ordres = re.findall(r"\bOT-\d{4}-\d{4}\b", texte)
    documents = re.findall(
        r"\b(?:PR-MAINT-\d{4}|NS-\d{4}-\d{2}|REX-\d{4}-\d{2}|RI-\d{4}-\d{4})\b", texte
    )
    references = re.findall(r"\b(?:CV|CT|CP)-\d{4}\b", texte)
    lots = re.findall(r"\blots?\b\D{0,25}?(20\d\d-\d\d)\b", texte)
    groupes = re.findall(
        r"\b[Rr]ames?\W{1,5}(\d{1,2}(?:(?:\s*,\s*|\s+et\s+)\d{1,2})*)\b", texte
    )
    rames = [int(n) for g in groupes for n in re.findall(r"\d+", g)]
    return {
        "ordres_travail": sorted(set(ordres)),
        "documents": sorted(set(documents)),
        "references": sorted(set(references)),
        "lots": sorted(set(lots)),
        "rames": sorted(set(rames)),
    }


# ---------------------------------------------------------------------------
# Fourni : écrire les citations, et les lots visés par les notes de sécurité
# ---------------------------------------------------------------------------


def ecrire_citations(pilote, extraits):
    """Une relation CITE de l'extrait vers chaque entité qu'il cite, si elle existe dans le
    graphe. Renvoie les citations d'une rame que la GMAO ne connaît pas."""
    # MERGE n'efface rien : une relation écrite par une version précédente du code resterait.
    # Les relations déduites du texte sont donc effacées, puis réécrites.
    ecrire(pilote, "MATCH ()-[r:CITE|VISE]->() DELETE r")
    numeros = {r["n"] for r in lire(pilote, "MATCH (r:Rame) RETURN r.numero AS n")}
    citations, inconnues = (
        {"rames": [], "ordres_travail": [], "documents": [], "lots": []},
        [],
    )
    for e in extraits:
        for cle, valeurs in cites(e["texte"]).items():
            if cle == "references":
                continue  # aucun nœud du graphe ne représente une référence de capteur
            for v in valeurs:
                if cle == "documents" and v == e["reference"]:
                    continue  # un extrait ne cite pas son propre document
                if cle == "rames" and v not in numeros:
                    inconnues.append(f"{e['id']} cite la rame {v}")
                    continue
                citations[cle].append({"extrait": e["id"], "cle": v})
    motifs = {
        "rames": "(n:Rame {numero: x.cle})",
        "ordres_travail": "(n:OrdreTravail {id: x.cle})",
        "lots": "(n:Lot {id: x.cle})",
        # une référence citée désigne la version en vigueur du document
        "documents": "(n:Document {reference: x.cle, statut: 'en vigueur'})",
    }
    for cle, motif in motifs.items():
        ecrire(
            pilote,
            f"""
            UNWIND $lignes AS x
            MATCH (e:Extrait {{id: x.extrait}})
            MATCH {motif}
            MERGE (e)-[:CITE]->(n)""",
            lignes=citations[cle],
        )
    # une note de sécurité vise les lots cités dans son objet (section 1)
    ecrire(
        pilote,
        """
        MATCH (e:Extrait)-[:PARTIE_DE]->(d:Document {type: 'note de sécurité'})
        WHERE e.section STARTS WITH '1.'
        MATCH (e)-[:CITE]->(l:Lot)
        MERGE (d)-[:VISE]->(l)""",
    )
    return inconnues


# ---------------------------------------------------------------------------
# Bloc 3 · À compléter : le chemin de la rame 12
# ---------------------------------------------------------------------------


def requete_chemin():
    """La requête Cypher qui retrouve, en une seule fois, le chemin de la rame 12 jusqu'à la
    note de sécurité NS-2026-14 : la rame porte un capteur, ce capteur est d'un lot, et la
    note vise ce lot.

    Renvoie le texte de la requête. Elle doit renvoyer le chemin sous le nom `chemin` :
    MATCH chemin = (...)-[...]->(...) ... RETURN chemin"""
    return """
        MATCH chemin = (:Rame {numero: 12})-[:PORTE]->(:Capteur)-[:DU_LOT]->(:Lot)
                       <-[:VISE]-(:Document {reference: 'NS-2026-14'})
        RETURN chemin"""


# ---------------------------------------------------------------------------
# Fourni : les commandes et les contrôles
# ---------------------------------------------------------------------------


def decrire(noeud):
    labels = list(noeud.labels)
    nom = noeud.get("id") or noeud.get("numero_serie") or noeud.get("numero")
    return f"({labels[0] if labels else '?'} {nom})"


def cmd_construire(args):
    pilote = o.neo4j()
    with o.gmao() as base:
        creer_contraintes(pilote)
        rames = ecrire_rames(base, pilote)
        lus = ecrire_gmao(base, pilote)
    print(
        f"GMAO lue : {rames} rames, {lus['ordres_travail']} ordres de travail, {lus['lots']} lots, "
        f"{lus['capteurs_poses']} capteurs posés."
    )
    extraits = ecrire_documents(pilote)
    print(
        f"Documents et extraits écrits : {len(o.catalogue())} documents, {len(extraits)} extraits."
    )
    try:
        inconnues = ecrire_citations(pilote, extraits)
        print("Citations écrites.")
        for ligne in inconnues:
            print(f"  attention : {ligne}, absente de la GMAO")
    except NotImplementedError:
        print("Citations non écrites : le bloc 2 (cites) reste à compléter.")
    pilote.close()
    cmd_compter(args)


def cmd_compter(args):
    pilote = o.neo4j()
    noeuds = lire(
        pilote,
        "MATCH (n) RETURN labels(n)[0] AS type, count(*) AS nombre ORDER BY nombre DESC",
    )
    relations = lire(
        pilote,
        "MATCH ()-[r]->() RETURN type(r) AS type, count(*) AS nombre ORDER BY nombre DESC",
    )
    pilote.close()
    print("\nNœuds :")
    for x in noeuds:
        print(f"  {x['type']:14} {x['nombre']:5}")
    print("Relations :")
    for x in relations:
        print(f"  {x['type']:14} {x['nombre']:5}")


def cmd_chemin(args):
    pilote = o.neo4j()
    resultats = pilote.execute_query(requete_chemin()).records
    pilote.close()
    if not resultats:
        print(
            "Aucun chemin : vérifiez la requête, puis les relations PORTE, DU_LOT et VISE (compter)."
        )
        return
    for r in resultats:
        chemin = r["chemin"]
        morceaux = [decrire(chemin.nodes[0])]
        for rel, noeud in zip(chemin.relationships, chemin.nodes[1:]):
            proprietes = " ".join(f"{k} {v}" for k, v in rel.items())
            nom = f"{rel.type} {proprietes}".strip()
            sens = "->" if rel.start_node.element_id != noeud.element_id else "<-"
            morceaux.append(f"-[{nom}]->" if sens == "->" else f"<-[{nom}]-")
            morceaux.append(decrire(noeud))
        print(" ".join(morceaux))


def cmd_controler(args):
    pilote = o.neo4j()
    sans_entite = lire(
        pilote,
        """
        MATCH (e:Extrait) WHERE NOT (e)-[:CITE]->()
        RETURN count(e) AS n, collect(e.id)[..5] AS exemples""",
    )[0]
    total = lire(pilote, "MATCH (e:Extrait) RETURN count(e) AS n")[0]["n"]
    sans_lot = lire(
        pilote,
        """
        MATCH (c:Capteur) WHERE NOT (c)-[:DU_LOT]->()
        RETURN count(c) AS n, collect(c.numero_serie)[..5] AS exemples""",
    )[0]
    retires = lire(
        pilote,
        """
        MATCH (d:Document {statut: 'retirée'})<-[r]-(x)
        WHERE type(r) <> 'PARTIE_DE'
        RETURN d.id AS document, type(r) AS relation, count(x) AS n""",
    )
    pilote.close()
    print(
        f"1. Extraits reliés à aucune entité : {sans_entite['n']} sur {total}"
        f" (par exemple {', '.join(sans_entite['exemples'])})"
    )
    print(
        f"2. Capteurs sans lot : {sans_lot['n']}"
        + (f" (par exemple {', '.join(sans_lot['exemples'])})" if sans_lot["n"] else "")
    )
    if retires:
        for x in retires:
            print(
                f"3. Document retiré encore relié : {x['document']}, {x['n']} relations {x['relation']}"
            )
    else:
        print("3. Documents retirés encore reliés : aucun")


def main():
    parseur = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parseur.add_argument(
        "commande", choices=["construire", "compter", "chemin", "controler"]
    )
    args = parseur.parse_args()
    {
        "construire": cmd_construire,
        "compter": cmd_compter,
        "chemin": cmd_chemin,
        "controler": cmd_controler,
    }[args.commande](args)


if __name__ == "__main__":
    main()
