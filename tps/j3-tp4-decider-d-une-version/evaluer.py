"""TP 4 du jour 3 : décider d'une nouvelle version, sur des preuves.

    uv run python evaluer.py evaluer v1          fait passer le jeu de référence à la version v1
    uv run python evaluer.py evaluer v2          puis à la version v2
    uv run python evaluer.py comparer            le tableau des deux versions, mesure par mesure
    uv run python evaluer.py decider --decideur "Prénom Nom"    applique la règle et consigne la décision
    uv run python evaluer.py relire              relire cinq réponses, et comparer au juge

Complétez les trois blocs marqués « À compléter », dans l'ordre. Le reste est fourni.
Avant tout : la règle de promotion, dans regle.json, et les deux manifestes, dans manifestes/.

Ce qui est écrit : resultats/v1.jsonl et resultats/v2.jsonl (une ligne par question),
decisions/decision-v2.json (la décision), decisions/relecture.json (votre relecture).
"""

import argparse
import json
import math
import re
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

TP = Path(__file__).resolve().parent
if TP.name == "formateur":
    TP = TP.parent
sys.path.insert(0, str(TP.parent))
import outils_j2 as j2  # noqa: E402
import outils_j3 as o  # noqa: E402

RESULTATS = TP / "resultats"
DECISIONS = TP / "decisions"
REGLE = TP / "regle.json"
PROMPTS = {"j2-S19-v1": o.PROMPT}
PROFIL_DES_DROITS = {"maintenance": "technicien", "sécurité": "securite"}
REFUS = "aucune preuve trouvée"

CONSIGNE_JUGE = """Tu évalues la réponse d'un assistant de maintenance ferroviaire.
On te donne la question, la réponse attendue, écrite par un expert, et la réponse de l'assistant.
Classe la réponse de l'assistant :
- exacte : elle dit l'essentiel de la réponse attendue, sans rien de contraire ;
- partielle : elle en dit une partie, sans erreur ;
- fausse : elle contredit la réponse attendue, ou affirme ce que la réponse attendue ne dit pas ;
- refus : elle dit qu'aucune preuve n'est trouvée, ou demande une précision.
Si la réponse attendue est qu'aucun document ne répond, un refus est la bonne réponse : classe-le « refus ».
Juge le fond, pas le style ni la longueur. Justifie en une phrase."""


def manifeste(version):
    m = json.loads((TP / "manifestes" / f"{version}.json").read_text(encoding="utf-8"))
    if "à compléter" in json.dumps(m, ensure_ascii=False):
        o.arreter(
            f"le manifeste {version} n'est pas complet : remplacez chaque « à compléter » dans "
            f"manifestes/{version}.json (modèle et prix, donnés par le formateur)."
        )
    return m


def client_pour(modele):
    """Le client de la formation, le même pour les deux versions : seul l'identifiant du modèle
    change. Par OpenRouter, « fournisseur/modèle » (sans fournisseur : un modèle d'OpenAI) ; par
    l'API OpenAI de secours, les modèles d'OpenAI seulement."""
    if o.config()["fournisseur"] == "OpenRouter":
        return o.client(), (modele if "/" in modele else f"openai/{modele}")
    if "/" in modele and not modele.startswith("openai/"):
        o.arreter(
            f"{modele} n'est servi que par OpenRouter : renseignez OPENROUTER_API_KEY dans tps/.env."
        )
    return o.client(), modele.removeprefix("openai/")


def routage(m):
    """L'hébergeur du manifeste, imposé à OpenRouter. Un même modèle ouvert (GLM, DeepSeek) est
    servi par plusieurs hébergeurs, à des prix, des vitesses et parfois des précisions différents :
    sans hébergeur fixé, deux évaluations de la même version peuvent mesurer deux services."""
    if not m.get("hebergeur") or o.config()["fournisseur"] != "OpenRouter":
        return {}
    return {
        "extra_body": {
            "provider": {"order": [m["hebergeur"]], "allow_fallbacks": False}
        }
    }


def regle():
    r = json.loads(REGLE.read_text(encoding="utf-8"))
    manquants = [k for k, v in r.items() if not k.startswith("_") and v is None]
    if manquants:
        o.arreter(
            f"la règle de promotion n'est pas écrite : remplissez {', '.join(manquants)} dans "
            "regle.json, avant de lancer l'évaluation."
        )
    return r


def questions():
    return json.loads(
        (j2.CORPUS / "questions_reference.json").read_text(encoding="utf-8")
    )["questions"]


# ---------------------------------------------------------------------------
# Bloc 1 · À compléter : la fidélité des citations, sans modèle
# ---------------------------------------------------------------------------


def citations(reponse):
    """Les références citées entre crochets dans une réponse, dans l'ordre, sans doublon.
    Un même crochet peut en contenir plusieurs, séparées par « ; » :
    "Remplacer [NS-2026-14 v1 § 3] ; voir [PR-MAINT-0421 v1 § 4; PR-MAINT-0421 v1 § 5]."
      -> ["NS-2026-14 v1 § 3", "PR-MAINT-0421 v1 § 4", "PR-MAINT-0421 v1 § 5"]
    Les espaces sont ramenés à un seul (" ".join(texte.split()))."""
    trouvees = []
    for crochet in re.findall(r"\[([^\[\]]+)\]", reponse):
        for morceau in crochet.split(";"):
            ref = " ".join(morceau.split())
            if ref and ref not in trouvees:
                trouvees.append(ref)
    return trouvees


def fidelite(reponse, references_fournies):
    """Compare les citations de la réponse aux références des extraits fournis au modèle
    (o.reference(extrait), par exemple « PR-MAINT-0412 v3 § 6 »).
    Renvoie {"citees": [...], "valides": [...], "invalides": [...]} : une citation est valide
    si elle désigne exactement un extrait fourni.
    Valide ne veut pas dire juste : ce contrôle ne vérifie pas que l'extrait dit ce que la réponse
    affirme. C'est le travail du juge et de la relecture (bloc 2, étape 4)."""
    fournies = {" ".join(r.split()) for r in references_fournies}
    citees = citations(reponse)
    return {
        "citees": citees,
        "valides": [c for c in citees if c in fournies],
        "invalides": [c for c in citees if c not in fournies],
    }


# ---------------------------------------------------------------------------
# Bloc 2 · À compléter : le juge
# ---------------------------------------------------------------------------


class Verdict(BaseModel):
    verdict: Literal["exacte", "partielle", "fausse", "refus"] = Field(
        description="le classement de la réponse"
    )
    justification: str = Field(description="une phrase")


def juger(question, attendu, reponse):
    """Demande au juge son verdict, par une sortie structurée.

    Écrivez la classe Verdict (ci-dessus) : un champ verdict, l'une des quatre valeurs
    "exacte", "partielle", "fausse", "refus" (typing.Literal), et un champ justification.
    Le juge est le modèle de la formation, o.modele(), le même pour les deux versions.
    Consigne : CONSIGNE_JUGE ; entrée : la question, la réponse attendue et la réponse de
    l'assistant, chacune annoncée par son titre.
    Renvoie {"verdict": ..., "justification": ...}."""
    entree = (
        f"Question : {question}\n\nRéponse attendue : {attendu}\n\n"
        f"Réponse de l'assistant : {reponse}"
    )
    r = o.client().responses.parse(
        model=o.modele(), instructions=CONSIGNE_JUGE, input=entree, text_format=Verdict
    )
    return r.output_parsed.model_dump()


# ---------------------------------------------------------------------------
# Fourni : faire passer le jeu à une version, et résumer
# ---------------------------------------------------------------------------


def percentile(valeurs, p):
    tries = sorted(valeurs)
    return tries[max(1, math.ceil(p / 100 * len(tries))) - 1] if tries else None


def cmd_evaluer(args):
    regle()  # la règle d'abord
    m = manifeste(args.version)
    client, modele = client_pour(m["modele"])
    prix = m["prix"]
    RESULTATS.mkdir(exist_ok=True)
    lignes = []
    print(
        f"Version {args.version} : {m['modele']}, prompt {m['prompt']} ; juge : {o.modele()}.\n"
    )
    for q in questions():
        profil = PROFIL_DES_DROITS[q["droits_requis"]]
        extraits = o.chercher_vecteurs(
            q["question"], o.PROFILS[profil], k=m["recherche"]["k"]
        )
        refs = [o.reference(e) for e in extraits]
        blocs = [
            f'<extrait ref="{r}">\n{e["texte"]}\n</extrait>'
            for r, e in zip(refs, extraits)
        ]
        debut = time.perf_counter()
        rep = client.responses.create(
            model=modele,
            instructions=PROMPTS[m["prompt"]],
            input="\n\n".join(blocs) + f"\n\nQuestion : {q['question']}",
            **m["parametres"],
            **routage(m),
        )
        duree = time.perf_counter() - debut
        texte = rep.output_text
        u = rep.usage
        verdict = juger(q["question"], q["attendu"], texte)
        lignes.append({
            "version": args.version,
            "modele": m["modele"],
            "question": q["id"],
            "profil": profil,
            "reponse": texte,
            "extraits": refs,
            "preuve_top5": any(j2.contient_preuve(e, q["preuve"]) for e in extraits)
            if q["preuve"]
            else None,
            "fidelite": fidelite(texte, refs),
            "refus": REFUS in j2.normaliser(texte),
            "doit_refuser": q["preuve"] is None,
            "verdict": verdict["verdict"],
            "justification": verdict["justification"],
            "juge": o.modele(),
            "entree": u.input_tokens,
            "sortie": u.output_tokens,
            "duree": duree,
            "debite": getattr(
                u, "cost", None
            ),  # le montant qu'OpenRouter a débité, pour recouper
            "cout": (
                u.input_tokens * float(prix["entree"])
                + u.output_tokens * float(prix["sortie"])
            )
            / 1e6,
            "horodatage": datetime.now().isoformat(timespec="seconds"),
        })
        print(
            f"{q['id']}  {verdict['verdict']:9}  {len(lignes[-1]['fidelite']['invalides'])} citation(s) "
            f"invalide(s)  {nombre(duree, 1)} s"
        )
    with (RESULTATS / f"{args.version}.jsonl").open("w", encoding="utf-8") as f:
        for ligne in lignes:
            f.write(json.dumps(ligne, ensure_ascii=False) + "\n")
    print(f"\n{len(lignes)} résultats écrits dans resultats/{args.version}.jsonl.")


def lire(version):
    f = RESULTATS / f"{version}.jsonl"
    if not f.exists():
        o.arreter(
            f"aucun résultat pour {version} : lancez « uv run python evaluer.py evaluer {version} »."
        )
    return [
        json.loads(ligne)
        for ligne in f.read_text(encoding="utf-8").splitlines()
        if ligne.strip()
    ]


def mesures(lignes):
    """Les mesures d'une version, séparées : une par sujet, jamais une note moyenne."""
    avec_preuve = [x for x in lignes if not x["doit_refuser"]]
    citees = sum(len(x["fidelite"]["citees"]) for x in lignes)
    valides = sum(len(x["fidelite"]["valides"]) for x in lignes)
    return {
        "preuve_top5": sum(bool(x["preuve_top5"]) for x in avec_preuve),
        "questions_avec_reponse": len(avec_preuve),
        "exactes": sum(x["verdict"] == "exacte" for x in avec_preuve),
        "partielles": sum(x["verdict"] == "partielle" for x in avec_preuve),
        "fausses": sum(x["verdict"] == "fausse" for x in avec_preuve),
        "fidelite": valides / citees if citees else None,
        "citations_invalides": citees - valides,
        "sans_citation": sum(
            not x["fidelite"]["citees"] and not x["refus"] for x in avec_preuve
        ),
        "refus_correct": all(x["refus"] for x in lignes if x["doit_refuser"]),
        "faux_refus": sum(x["refus"] for x in avec_preuve),
        "cout_moyen": sum(x["cout"] for x in lignes) / len(lignes),
        "p95": percentile([x["duree"] for x in lignes], 95),
    }


def nombre(x, chiffres=2):
    return "-" if x is None else f"{x:.{chiffres}f}".replace(".", ",")


LIBELLES = [
    ("preuve_top5", "Preuve dans les 5 premiers (sur 7)"),
    ("exactes", "Réponses exactes (juge, sur 7)"),
    ("partielles", "Réponses partielles"),
    ("fausses", "Réponses fausses"),
    ("fidelite", "Fidélité : citations valides"),
    ("citations_invalides", "Citations invalides"),
    ("sans_citation", "Réponses sans citation"),
    ("refus_correct", "Refus correct (Q4)"),
    ("faux_refus", "Refus à tort"),
    ("cout_moyen", "Coût moyen par question ($)"),
    ("p95", "Durée p95 (s), la plus lente des 8"),
]


def valeur(cle, v):
    if isinstance(v, bool):
        return "oui" if v else "NON"
    if cle == "fidelite":
        return "-" if v is None else f"{v:.0%}"
    if cle == "cout_moyen":
        return nombre(v, 5)
    if cle == "p95":
        return nombre(v, 1)
    return str(v)


def cmd_comparer(args):
    m1, m2 = mesures(lire("v1")), mesures(lire("v2"))
    print(f"{'':38}{'v1':>10}{'v2':>10}")
    for cle, libelle in LIBELLES:
        print(f"{libelle:38}{valeur(cle, m1[cle]):>10}{valeur(cle, m2[cle]):>10}")
    print("\nQuestion par question (verdict du juge, citations invalides) :")
    for a, b in zip(lire("v1"), lire("v2")):
        print(
            f"  {a['question']}  v1 {a['verdict']:9} {len(a['fidelite']['invalides'])}   "
            f"v2 {b['verdict']:9} {len(b['fidelite']['invalides'])}"
        )


# ---------------------------------------------------------------------------
# Bloc 3 · À compléter : appliquer la règle
# ---------------------------------------------------------------------------


def appliquer_regle(r, m1, m2):
    """Applique la règle r (regle.json) aux mesures de v2 (m2), et de v1 (m1) pour l'exactitude.
    Renvoie une liste de critères, un par seuil de la règle :
      {"critere": "exactitude_perte_max", "seuil": m1["exactes"] - r["exactitude_perte_max"],
       "valeur": m2["exactes"], "respecte": bool}
    - exactitude_perte_max : m2["exactes"] au moins égal à m1["exactes"] moins la perte admise ;
    - fidelite_min : m2["fidelite"] au moins égale au seuil (None, aucune citation : non respecté) ;
    - sans_citation_max : m2["sans_citation"] au plus égal au seuil ;
    - refus_absolu : si la règle l'exige, v2 refuse la question sans réponse (m2["refus_correct"]),
      que v1 la refuse ou non (S39) ;
    - faux_refus_max : m2["faux_refus"] au plus égal au seuil ;
    - cout_max : m2["cout_moyen"] au plus égal au seuil ;
    - p95_max : m2["p95"] au plus égal au seuil."""
    return [
        {
            "critere": "exactitude_perte_max",
            "seuil": m1["exactes"] - r["exactitude_perte_max"],
            "valeur": m2["exactes"],
            "respecte": m2["exactes"] >= m1["exactes"] - r["exactitude_perte_max"],
        },
        {
            "critere": "fidelite_min",
            "seuil": r["fidelite_min"],
            "valeur": m2["fidelite"],
            "respecte": m2["fidelite"] is not None
            and m2["fidelite"] >= r["fidelite_min"],
        },
        {
            "critere": "sans_citation_max",
            "seuil": r["sans_citation_max"],
            "valeur": m2["sans_citation"],
            "respecte": m2["sans_citation"] <= r["sans_citation_max"],
        },
        {
            "critere": "refus_absolu",
            "seuil": r["refus_absolu"],
            "valeur": m2["refus_correct"],
            "respecte": not r["refus_absolu"] or m2["refus_correct"],
        },
        {
            "critere": "faux_refus_max",
            "seuil": r["faux_refus_max"],
            "valeur": m2["faux_refus"],
            "respecte": m2["faux_refus"] <= r["faux_refus_max"],
        },
        {
            "critere": "cout_max",
            "seuil": r["cout_max"],
            "valeur": m2["cout_moyen"],
            "respecte": m2["cout_moyen"] <= r["cout_max"],
        },
        {
            "critere": "p95_max",
            "seuil": r["p95_max"],
            "valeur": m2["p95"],
            "respecte": m2["p95"] <= r["p95_max"],
        },
    ]


# ---------------------------------------------------------------------------
# Fourni : la décision consignée, et la relecture du juge
# ---------------------------------------------------------------------------


def cmd_decider(args):
    r = regle()
    l1, l2 = lire("v1"), lire("v2")
    m1, m2 = mesures(l1), mesures(l2)
    criteres = appliquer_regle(r, m1, m2)
    regle_ecrite = datetime.fromtimestamp(REGLE.stat().st_mtime)
    evaluation = min(datetime.fromisoformat(x["horodatage"]) for x in l1 + l2)
    promue = all(c["respecte"] for c in criteres)
    for c in criteres:
        print(
            f"{'respecté    ' if c['respecte'] else 'NON respecté'}  {c['critere']:22} seuil {c['seuil']}, "
            f"v2 : {c['valeur']}"
        )
    decision = {
        "date": datetime.now().isoformat(timespec="seconds"),
        "decideur": args.decideur,
        "candidate": manifeste("v2"),
        "en_production": manifeste("v1"),
        "jeu_reference": manifeste("v2")["jeu_reference"],
        "regle": {k: v for k, v in r.items() if not k.startswith("_")},
        "regle_ecrite_le": regle_ecrite.isoformat(timespec="seconds"),
        "evaluation_lancee_le": evaluation.isoformat(timespec="seconds"),
        "regle_modifiee_apres_evaluation": regle_ecrite > evaluation,
        "mesures": {"v1": m1, "v2": m2},
        "criteres": criteres,
        "decision": "promouvoir v2" if promue else "garder v1",
        "commentaire": args.commentaire,
    }
    DECISIONS.mkdir(exist_ok=True)
    (DECISIONS / "decision-v2.json").write_text(
        json.dumps(decision, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(
        f"\nDécision : {decision['decision']}. Consignée dans decisions/decision-v2.json."
    )
    if decision["regle_modifiee_apres_evaluation"]:
        print(
            "Attention : regle.json a été modifiée après l'évaluation ; c'est écrit dans la décision."
        )


def cmd_relire(args):
    lignes = {x["question"]: x for x in lire("v2")}
    attendus = {q["id"]: q for q in questions()}
    choix = ["Q1", "Q2", "Q4", "Q5", "Q8"]
    abreges = {"e": "exacte", "p": "partielle", "f": "fausse", "r": "refus"}
    donnes = args.verdicts.split(",") if args.verdicts else None
    relecture = []
    for i, qid in enumerate(choix):
        x, q = lignes[qid], attendus[qid]
        print(
            f"\n--- {qid} : {q['question']}\nAttendu : {q['attendu']}\nRéponse de v2 :\n{x['reponse'].strip()}\n"
        )
        if donnes:
            lu = donnes[i].strip()
        else:
            lu = ""
            while lu not in abreges:
                lu = (
                    input(
                        "Votre verdict : e (exacte), p (partielle), f (fausse), r (refus) ? "
                    )
                    .strip()
                    .lower()
                )
        relecture.append({
            "question": qid,
            "humain": abreges[lu],
            "juge": x["verdict"],
            "justification_du_juge": x["justification"],
        })
    accord = sum(r["humain"] == r["juge"] for r in relecture)
    print(f"\n{'question':9}{'vous':>11}{'juge':>11}")
    for r in relecture:
        print(
            f"{r['question']:9}{r['humain']:>11}{r['juge']:>11}{'' if r['humain'] == r['juge'] else '   désaccord'}"
        )
    print(f"\nAccord du juge avec votre relecture : {accord} sur {len(relecture)}.")
    DECISIONS.mkdir(exist_ok=True)
    (DECISIONS / "relecture.json").write_text(
        json.dumps(
            {
                "date": datetime.now().isoformat(timespec="seconds"),
                "accord": accord,
                "sur": len(relecture),
                "relecture": relecture,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )


def main():
    parseur = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sous = parseur.add_subparsers(dest="commande", required=True)
    p = sous.add_parser("evaluer")
    p.add_argument("version", choices=["v1", "v2"])
    sous.add_parser("comparer")
    p = sous.add_parser("decider")
    p.add_argument("--decideur", required=True)
    p.add_argument("--commentaire", default="")
    p = sous.add_parser("relire")
    p.add_argument(
        "--verdicts",
        help="sans saisie : cinq lettres séparées par des virgules, par exemple e,p,r,e,f",
    )
    args = parseur.parse_args()
    {
        "evaluer": cmd_evaluer,
        "comparer": cmd_comparer,
        "decider": cmd_decider,
        "relire": cmd_relire,
    }[args.commande](args)


if __name__ == "__main__":
    main()
