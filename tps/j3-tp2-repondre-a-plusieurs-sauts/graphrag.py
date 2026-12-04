"""TP 2 du jour 3 : répondre à une question à plusieurs sauts.

    uv run python graphrag.py entites "question"                       les entités repérées
    uv run python graphrag.py graphe "question" [--profil securite]    ce que le graphe ramène
    uv run python graphrag.py mesurer                                  les faits présents, par méthode
    uv run python graphrag.py repondre "question" [--profil securite] [--mode graphe]
    uv run python graphrag.py secours                                  charge le graphe du TP 1, si le vôtre manque

Complétez les trois blocs marqués « À compléter », dans l'ordre. Le reste est fourni.
Il faut votre graphe du TP 1 (Neo4j) et la collection ChromaDB du jour 2.

Le GraphRAG de la slide S13 :
    1. le modèle repère les entités de la question (sortie structurée) ;
    2. l'application parcourt le graphe depuis ces entités, le filtre des droits dans la requête ;
    3. elle ramène les faits de la GMAO et les extraits des documents atteints ;
    4. elle ajoute les extraits de la recherche vectorielle du jour 2, puis le modèle répond.
"""

import argparse
import json
import sys
from pathlib import Path

from pydantic import BaseModel, Field

TP = Path(__file__).resolve().parent
if TP.name == "formateur":
    TP = TP.parent
sys.path.insert(0, str(TP.parent))
import outils_j2 as j2  # noqa: E402
import outils_j3 as o  # noqa: E402

MODES = ["vecteurs", "graphe", "les deux"]

CONSIGNE_ENTITES = """Relève les identifiants cités dans la question d'un technicien de maintenance ferroviaire :
numéros de rame, ordres de travail (OT-AAAA-NNNN), références de documents (par exemple PR-MAINT-0412,
NS-2026-14, RI-2026-0871, REX-2025-07) et lots de fabrication (AAAA-MM).
N'en invente aucun : une liste reste vide si la question n'en cite pas."""

# Le prompt du jour 2, et une consigne pour les faits lus dans la GMAO
PROMPT = (
    o.PROMPT
    + """
Les lignes [GMAO] sont des faits lus dans la GMAO le jour de la question : cite-les par [GMAO].
Si un extrait contredit une ligne [GMAO], signale l'écart."""
)


# ---------------------------------------------------------------------------
# Bloc 1 · À compléter : repérer les entités de la question
# ---------------------------------------------------------------------------


class Entites(BaseModel):
    """Les entités d'une question : les mêmes quatre listes que cites() au TP 1."""

    rames: list[int] = Field(description="numéros de rame cités")
    ordres_travail: list[str] = Field(
        description="ordres de travail cités, OT-AAAA-NNNN"
    )
    documents: list[str] = Field(
        description="références de documents citées, sans la version"
    )
    lots: list[str] = Field(description="lots de fabrication cités, AAAA-MM")


def reperer_entites(question):
    """Demande au modèle les entités de la question, par une sortie structurée (comme au jour 1).

    Appel : o.client().responses.parse(model=o.modele(), instructions=CONSIGNE_ENTITES,
                                        input=question, text_format=Entites)
    La réponse validée est dans .output_parsed ; .model_dump() la change en dictionnaire.
    Renvoie {"rames": [12], "ordres_travail": [], "documents": [], "lots": []}."""
    reponse = o.client().responses.parse(
        model=o.modele(),
        instructions=CONSIGNE_ENTITES,
        input=question,
        text_format=Entites,
    )
    return reponse.output_parsed.model_dump()


# ---------------------------------------------------------------------------
# Fourni : les faits de la GMAO, par des motifs écrits à l'avance (S13)
# ---------------------------------------------------------------------------

LIGNE_CAPTEUR = """
OPTIONAL MATCH (l)<-[:VISE]-(d:Document)
WHERE d.statut = 'en vigueur' AND d.droits IN $habilitations
RETURN r.numero AS rame, p.essieu AS essieu, c.numero_serie AS serie, c.reference AS reference,
       l.id AS lot, collect(d.id) AS notes
ORDER BY rame, essieu"""

FAITS = {
    "rames": [
        """MATCH (r:Rame) WHERE r.numero IN $rames
           RETURN 'Rame ' + r.numero + ' : ' + r.etat AS ligne""",
        """MATCH (r:Rame)-[:A_POUR_OT]->(o:OrdreTravail) WHERE r.numero IN $rames
           RETURN o.id + ' : rame ' + r.numero + ', ' + o.type + ', ' + o.statut
                  + coalesce(', rapport ' + o.rapport, '') AS ligne""",
        """MATCH (r:Rame)-[p:PORTE]->(c:Capteur)-[:DU_LOT]->(l:Lot) WHERE r.numero IN $rames"""
        + LIGNE_CAPTEUR,
    ],
    "ordres_travail": [
        """MATCH (r:Rame)-[:A_POUR_OT]->(o:OrdreTravail) WHERE o.id IN $ordres_travail
           RETURN o.id + ' : rame ' + r.numero + ', ' + o.type + ', ' + o.statut
                  + coalesce(', rapport ' + o.rapport, '') AS ligne""",
    ],
    "lots": [
        """MATCH (r:Rame)-[p:PORTE]->(c:Capteur)-[:DU_LOT]->(l:Lot) WHERE l.id IN $lots"""
        + LIGNE_CAPTEUR,
    ],
    # un document ne mène à la GMAO que s'il est lisible : sinon, rien n'en sort
    "documents": [
        """MATCH (n:Document)-[:VISE]->(l:Lot)<-[:DU_LOT]-(c:Capteur)<-[p:PORTE]-(r:Rame)
           WHERE n.reference IN $documents AND n.statut = 'en vigueur' AND n.droits IN $habilitations
           WITH DISTINCT r, p, c, l"""
        + LIGNE_CAPTEUR,
    ],
}


def faits_du_graphe(pilote, entites, habilitations):
    """Les faits de la GMAO autour des entités, en lignes de texte. Une note n'est nommée
    (« visé par NS-2026-14 v1 ») que si l'utilisateur a le droit de la lire."""
    lignes = []
    for cle, requetes in FAITS.items():
        if not entites.get(cle):
            continue
        for cypher in requetes:
            for r in pilote.execute_query(
                cypher, **entites, habilitations=habilitations
            ).records:
                if "ligne" in r.keys():  # noqa: SIM118  (un Record : « in » cherche dans les valeurs)
                    lignes.append(r["ligne"])
                else:
                    ligne = (
                        f"Rame {r['rame']}, essieu {r['essieu']} : capteur {r['serie']} ({r['reference']}), "
                        f"lot {r['lot']}"
                    )
                    if r["notes"]:
                        ligne += ", visé par " + ", ".join(r["notes"])
                    lignes.append(ligne)
    return list(dict.fromkeys(lignes))


# ---------------------------------------------------------------------------
# Bloc 2 · À compléter : les extraits des documents atteints, avec les droits
# ---------------------------------------------------------------------------

REQUETE_EXTRAITS = """
MATCH (depart)
WHERE (depart:Rame AND depart.numero IN $rames)
   OR (depart:OrdreTravail AND depart.id IN $ordres_travail)
   OR (depart:Lot AND depart.id IN $lots)
   OR (depart:Document AND depart.reference IN $documents)
MATCH chemin = (depart)-[*0..3]-(d:Document)
WHERE NONE(n IN nodes(chemin)
           WHERE (n:Document OR n:Extrait)
             AND NOT n.droits IN $habilitations)
WITH d, min(length(chemin)) AS distance
MATCH (d)<-[:PARTIE_DE]-(e:Extrait)
WHERE e.statut = 'en vigueur' AND e.droits IN $habilitations
WITH d, distance, e ORDER BY e.id
WITH d, distance, collect(e)[..5] AS extraits
UNWIND extraits AS e
RETURN e.id AS id, e.reference AS reference, e.version AS version, e.section AS section,
       e.texte AS texte, d.id AS document, distance
ORDER BY distance, document, id
LIMIT 20
"""


def extraits_du_graphe(pilote, entites, habilitations):
    """Les extraits des documents qu'on atteint depuis les entités de la question.

    Écrivez REQUETE_EXTRAITS, ci-dessus : la requête de la slide S14, avec deux changements.
    - Elle part de toutes les entités de la question, et non d'une seule rame : une rame dont
      le numéro est dans $rames, un ordre de travail dont l'id est dans $ordres_travail, un lot
      dont l'id est dans $lots, un document dont la référence est dans $documents.
    - Elle garde au plus 5 extraits par document (les premiers par identifiant), et 20 en tout.
    Le chemin compte de 0 à 3 relations (0 : la question nomme le document lui-même).
    Elle renvoie, pour chaque extrait : id, reference, version, section, texte, document (l'id
    du document) et distance (la longueur du plus court chemin jusqu'au document).

    Puis exécutez-la : pilote.execute_query(REQUETE_EXTRAITS, **entites, habilitations=...)
    Renvoie une liste de dictionnaires (r.data() pour chaque ligne)."""
    return [
        r.data()
        for r in pilote.execute_query(
            REQUETE_EXTRAITS, **entites, habilitations=habilitations
        ).records
    ]


# ---------------------------------------------------------------------------
# Bloc 3 · À compléter : assembler le contexte
# ---------------------------------------------------------------------------


def assembler(pilote, question, entites, profil, mode):
    """Le contexte envoyé au modèle, selon le mode :
    - "vecteurs" : les 5 extraits de la recherche vectorielle du jour 2, o.chercher_vecteurs() ;
    - "graphe" : les faits de la GMAO, faits_du_graphe(), et les extraits du graphe ;
    - "les deux" : le graphe, puis les extraits vectoriels qui n'y sont pas déjà (même id).
    Les habilitations viennent du profil : o.PROFILS[profil], jamais de la question.
    Renvoie {"faits": [lignes], "extraits": [dictionnaires]}."""
    habilitations = o.PROFILS[profil]
    faits, extraits = [], []
    if mode in ("graphe", "les deux"):
        faits = faits_du_graphe(pilote, entites, habilitations)
        extraits = extraits_du_graphe(pilote, entites, habilitations)
    if mode in ("vecteurs", "les deux"):
        deja = {e["id"] for e in extraits}
        extraits += [
            e
            for e in o.chercher_vecteurs(question, habilitations, k=5)
            if e["id"] not in deja
        ]
    return {"faits": faits, "extraits": extraits}


# ---------------------------------------------------------------------------
# Fourni : le texte du contexte, la réponse, la mesure
# ---------------------------------------------------------------------------


def formater(contexte):
    """Le texte donné au modèle : les faits [GMAO], puis les extraits balisés comme au jour 2."""
    morceaux = [f"[GMAO] {ligne}" for ligne in contexte["faits"]]
    morceaux += [
        f'<extrait ref="{o.reference(e)}">\n{e["texte"]}\n</extrait>'
        for e in contexte["extraits"]
    ]
    return "\n\n".join(morceaux)


def tokens(texte):
    import tiktoken

    return len(tiktoken.get_encoding("o200k_base").encode(texte))


def present(fait, texte):
    """Vrai si tous les fragments du fait, ou de l'une de ses variantes, sont dans le texte."""
    texte = j2.normaliser(texte)
    variantes = [fait["fragments"]] + fait.get("ou", [])
    return any(all(j2.normaliser(f) in texte for f in v) for v in variantes)


def questions():
    return json.loads((TP / "questions_sauts.json").read_text(encoding="utf-8"))[
        "questions"
    ]


def cmd_entites(args):
    print(json.dumps(reperer_entites(args.question), ensure_ascii=False))


def cmd_graphe(args):
    entites = reperer_entites(args.question)
    pilote = o.neo4j()
    habilitations = o.PROFILS[args.profil]
    faits = faits_du_graphe(pilote, entites, habilitations)
    extraits = extraits_du_graphe(pilote, entites, habilitations)
    pilote.close()
    print(
        f"Entités : {json.dumps(entites, ensure_ascii=False)}   profil : {args.profil} {habilitations}"
    )
    print(f"\nFaits de la GMAO ({len(faits)}) :")
    for ligne in faits:
        print(f"  {ligne}")
    print(f"\nExtraits ({len(extraits)}) :")
    for e in extraits:
        print(f"  distance {e['distance']}  {o.reference(e)}")


def cmd_mesurer(args):
    pilote = o.neo4j()
    lignes, absents = [], []
    for q in questions():
        entites = reperer_entites(q["question"])
        cellules, nombres = [], []
        for mode in MODES:
            texte = formater(
                assembler(pilote, q["question"], entites, q["profil"], mode)
            )
            trouves = [f for f in q["faits"] if present(f, texte)]
            cellules.append(f"{len(trouves)}/{len(q['faits'])}")
            nombres.append(f"{tokens(texte):,}".replace(",", " "))
            if mode == "les deux":
                absents += [
                    f"{q['id']} : {f['fait']}" for f in q["faits"] if f not in trouves
                ]
        lignes.append([q["id"], q["profil"], *cellules, " / ".join(nombres)])
        print(f"{q['id']}  entités : {json.dumps(entites, ensure_ascii=False)}")
    pilote.close()
    print(
        f"\n{'':4}{'profil':12}{'vecteurs':>10}{'graphe':>9}{'les deux':>10}   tokens du contexte (v / g / 2)"
    )
    for x in lignes:
        print(f"{x[0]:4}{x[1]:12}{x[2]:>10}{x[3]:>9}{x[4]:>10}   {x[5]}")
    print(
        "\nFaits absents, même avec les deux :"
        if absents
        else "\nAvec les deux, tous les faits sont présents."
    )
    for a in absents:
        print(f"  {a}")


def cmd_repondre(args):
    pilote = o.neo4j()
    entites = reperer_entites(args.question)
    contexte = assembler(pilote, args.question, entites, args.profil, args.mode)
    pilote.close()
    texte = formater(contexte)
    print(
        f"Profil {args.profil}, mode {args.mode} : {len(contexte['faits'])} faits [GMAO], "
        f"{len(contexte['extraits'])} extraits, {tokens(texte)} tokens de contexte."
    )
    for e in contexte["extraits"]:
        print(f"  {o.reference(e)}")
    reponse = o.client().responses.create(
        model=o.modele(),
        instructions=PROMPT,
        input=f"{texte}\n\nQuestion : {args.question}",
    )
    print(f"\n{reponse.output_text}\n")
    u = reponse.usage
    print(f"Tokens : {u.input_tokens} en entrée, {u.output_tokens} en sortie.")


def cmd_secours(args):
    """Charge dans votre base Neo4j le graphe du TP 1 tel que le corrigé le construit."""
    graphe = json.loads(
        (TP / "secours" / "graphe_tp1.json").read_text(encoding="utf-8")
    )
    pilote = o.neo4j()
    # Avant d'effacer : la base ne doit contenir que des nœuds du TP. Une base qui contient
    # autre chose n'est pas votre base de formation : on n'y touche pas.
    connues = set(graphe["contraintes"])
    autres = pilote.execute_query(
        "MATCH (n) UNWIND labels(n) AS l WITH DISTINCT l "
        "WHERE NOT l IN $connues RETURN collect(l) AS autres",
        connues=sorted(connues),
    ).records[0]["autres"]
    if autres:
        pilote.close()
        raise SystemExit(
            f"Refus d'effacer : cette base contient des nœuds étrangers au TP ({', '.join(autres)}). "
            "Vérifiez NEO4J_URI dans tps/.env : ce n'est pas votre base de formation."
        )
    pilote.execute_query("MATCH (n) DETACH DELETE n")
    for label, cle in graphe["contraintes"].items():
        pilote.execute_query(
            f"CREATE CONSTRAINT {label.lower()}_unique IF NOT EXISTS "
            f"FOR (n:{label}) REQUIRE n.{cle} IS UNIQUE"
        )
    for label, noeuds in graphe["noeuds"].items():
        cle = graphe["contraintes"][label]
        pilote.execute_query(
            f"UNWIND $lignes AS x MERGE (n:{label} {{{cle}: x.{cle}}}) SET n = x",
            lignes=noeuds,
        )
    for rel in graphe["relations"]:
        (la, ca), (lb, cb) = rel["de"], rel["vers"]
        pilote.execute_query(
            f"""
            UNWIND $lignes AS x
            MATCH (a:{la} {{{ca}: x.a}}) MATCH (b:{lb} {{{cb}: x.b}})
            MERGE (a)-[r:{rel["type"]}]->(b) SET r = x.p""",
            lignes=rel["lignes"],
        )
    n = pilote.execute_query("MATCH (n) RETURN count(n) AS n").records[0]["n"]
    m = pilote.execute_query("MATCH ()-[r]->() RETURN count(r) AS n").records[0]["n"]
    pilote.close()
    print(f"Graphe du TP 1 chargé : {n} nœuds, {m} relations.")


def main():
    parseur = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sous = parseur.add_subparsers(dest="commande", required=True)
    for nom in ("entites", "graphe", "repondre"):
        p = sous.add_parser(nom)
        p.add_argument("question")
        if nom != "entites":
            p.add_argument("--profil", choices=list(o.PROFILS), default="technicien")
        if nom == "repondre":
            p.add_argument("--mode", choices=MODES, default="les deux")
    sous.add_parser("mesurer")
    sous.add_parser("secours")
    args = parseur.parse_args()
    {
        "entites": cmd_entites,
        "graphe": cmd_graphe,
        "mesurer": cmd_mesurer,
        "repondre": cmd_repondre,
        "secours": cmd_secours,
    }[args.commande](args)


if __name__ == "__main__":
    main()
