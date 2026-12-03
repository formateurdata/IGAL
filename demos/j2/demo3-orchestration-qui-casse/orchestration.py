"""Démo 3 du jour 2 : quand l'orchestration casse.

Étapes :
  parallele  documents et GMAO consultés l'un après l'autre, puis en parallèle (LangGraph)
  echouer    la GMAO dépasse son délai : l'appel échoue, la réponse aussi
  reessayer  même panne, avec trois tentatives : l'attente se multiplie
  degrader   même panne : on répond avec les seuls documents, en le disant
  boucle     un agent face à une question sans réponse, sans budget d'appels
  budget     le même agent, arrêté par un budget d'appels au modèle
  traces     la trace de la dernière boucle : chaque appel, ses tokens, sa durée

Modes :
  python3 orchestration.py <étape>                       répétition : rejoue la sortie enregistrée
  uv run orchestration.py <étape> --live                 direct : appelle le modèle
  uv run orchestration.py <étape> --live --enregistrer   direct, et enregistre pour le plan B

Les latences de la recherche documentaire et de la GMAO sont simulées : 1,5 s et
2,5 s, puis 8 s pour la GMAO en panne. Les contenus, eux, sont les vrais documents
de demos/donnees/.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import operator
import re
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Annotated, TypedDict

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from commun import DONNEES, GRAS, NORMAL, Demo, ajouter_options, erreur  # noqa: E402

ICI = Path(__file__).resolve().parent
TRACES = ICI / "traces"

QUESTION = "La rame 12 peut-elle reprendre le service, et que faut-il faire avant ?"
QUESTION_SANS_REPONSE = "Quelle est la couleur des sièges de la rame 4 ?"

LATENCE_DOCUMENTS = 1.5   # secondes, simulées
LATENCE_GMAO = 2.5
LATENCE_GMAO_EN_PANNE = 8.0
DELAI_GMAO = 3.0          # le délai accordé à la GMAO
LIMITE_SANS_BUDGET = 21   # étapes du graphe : 10 tours de la boucle, 10 appels au modèle
BUDGET_APPELS = 4         # évaluations du juge par question ; si la dernière trouve la preuve, la rédaction suit

DOCUMENTS = ["PR-MAINT-0412_disques-de-frein.md", "NS-2026-14_capteurs-de-vitesse.md",
             "RI-2026-0871_rapport.md", "RI-2026-0874_rapport.md"]

CONSIGNE_REDACTION = (
    "Tu es l'assistant de maintenance d'un exploitant ferroviaire. Réponds en quatre phrases au plus, "
    "uniquement à partir des extraits et des données de la GMAO fournis. Cite chaque source entre "
    "crochets, par exemple [NS-2026-14 §3]. Si une source n'a pas répondu, dis-le explicitement."
)

# La boucle de recherche corrective : le modèle juge les extraits et reformule la requête.
CONSIGNE_JUGE = (
    "Tu vérifies si des extraits de documents de maintenance ferroviaire contiennent la réponse à une "
    "question. S'ils ne la contiennent pas, propose une nouvelle requête de recherche, différente de "
    "toutes les requêtes déjà essayées."
)


# ---------------------------------------------------------------------------
# Les sources : les documents de l'exploitant et l'extrait de la GMAO
# ---------------------------------------------------------------------------

MOTS_VIDES = {"le", "la", "les", "de", "des", "du", "un", "une", "et", "ou", "en", "au", "aux", "a", "à",
              "quel", "quelle", "quels", "quelles", "est", "sont", "pour", "sur", "dans", "par", "que",
              "qui", "the", "of"}


def mots(texte: str) -> set[str]:
    return {m for m in re.findall(r"[\wÀ-ÿ-]+", texte.lower()) if m not in MOTS_VIDES}


def extraits() -> list[dict]:
    """Les documents découpés par sections ##, avec un identifiant citable."""
    resultat = []
    for nom in DOCUMENTS:
        texte = (DONNEES / nom).read_text(encoding="utf-8")
        reference = re.match(r"#\s*(?:Rapport d'intervention |Note de sécurité )?([A-Z]+-[\d-]+)", texte)
        doc = reference.group(1) if reference else nom
        for bloc in re.split(r"\n(?=## )", texte):
            titre = bloc.splitlines()[0].lstrip("# ").strip()
            numero = re.match(r"(\d+)\.", titre)
            resultat.append({"id": f"{doc} §{numero.group(1)}" if numero else doc, "titre": titre,
                             "texte": bloc.strip()})
    return resultat


def chercher(requete: str, k: int = 3) -> list[dict]:
    """Recherche par mots : un extrait doit contenir tous les mots de la requête."""
    voulus = mots(requete)
    if not voulus:
        return []
    trouves = [e for e in extraits() if voulus <= mots(e["texte"])]
    return trouves[:k]


def plus_proches(requete: str, k: int = 3) -> list[dict]:
    """Comme une recherche vectorielle : toujours les k extraits les plus proches, même hors sujet."""
    voulus = mots(requete)
    tous = extraits()
    rang = sorted(range(len(tous)), key=lambda i: -len(voulus & mots(tous[i]["texte"])))
    return [tous[i] for i in rang[:k]]


def ordres_de_travail(rame: int) -> list[dict]:
    gmao = json.loads((DONNEES / "gmao_ordres_de_travail.json").read_text(encoding="utf-8"))
    return [o for o in gmao["ordres_de_travail"] if o["rame"] == rame]


# ---------------------------------------------------------------------------
# Le modèle et les traces
# ---------------------------------------------------------------------------

def modele(demo: Demo):
    demo.client()  # vérifie la configuration et affiche le bandeau du mode direct
    from langchain.chat_models import init_chat_model
    # l'API Responses, comme au jour 1, par OpenRouter : le modèle s'appelle « fournisseur/modèle »
    return init_chat_model(demo.modele, model_provider="openai", use_responses_api=True,
                           base_url=demo.config["base_url"], api_key=demo.config["cle"])


def traceur():
    """Un gestionnaire de rappels LangChain qui note chaque appel au modèle et à un outil."""
    from langchain_core.callbacks import BaseCallbackHandler

    class Traceur(BaseCallbackHandler):
        def __init__(self):
            self.debut = time.perf_counter()
            self.ouverts = {}
            self.evenements = []

        def _ouvrir(self, run_id, **infos):
            self.ouverts[run_id] = dict(infos, debut=time.perf_counter())

        def _fermer(self, run_id, **infos):
            ev = self.ouverts.pop(run_id, None)
            if ev is None:
                return
            fin = time.perf_counter()
            ev.update(infos)
            debut = ev.pop("debut")
            ev["t"] = round(debut - self.debut, 2)
            ev["duree"] = round(fin - debut, 2)
            self.evenements.append(ev)

        def on_chat_model_start(self, serialized, messages, *, run_id, **kw):
            self._ouvrir(run_id, type="modèle", messages=len(messages[0]))

        def on_llm_end(self, response, *, run_id, **kw):
            message = response.generations[0][0].message
            usage = getattr(message, "usage_metadata", None) or {}
            appels = [f"{c['name']}({json.dumps(c['args'], ensure_ascii=False)})"
                      for c in getattr(message, "tool_calls", [])]
            texte = message.text.replace("\n", " ")
            self._fermer(run_id, entree=usage.get("input_tokens", 0), sortie=usage.get("output_tokens", 0),
                         detail=" ; ".join(appels) if appels else "réponse : " + texte[:70])

        def on_llm_error(self, error, *, run_id, **kw):
            self._fermer(run_id, detail=f"erreur : {type(error).__name__}")

        def on_tool_start(self, serialized, input_str, *, run_id, **kw):
            self._ouvrir(run_id, type="outil", detail=f"{serialized.get('name')} {input_str}"[:90])

        def on_tool_end(self, output, *, run_id, **kw):
            texte = getattr(output, "content", output)
            self._fermer(run_id, resultat=str(texte)[:70])

        def on_tool_error(self, error, *, run_id, **kw):
            self._fermer(run_id, resultat=f"erreur : {type(error).__name__}")

    return Traceur()


def ecrire_trace(etape: str, evenements: list[dict]) -> str:
    """Comme un exportateur de traces : un fichier JSONL par exécution."""
    TRACES.mkdir(exist_ok=True)
    fichier = TRACES / f"{datetime.now():%Y%m%d-%H%M%S}-{etape}.jsonl"
    fichier.write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in evenements), encoding="utf-8")
    return fichier.name


# ---------------------------------------------------------------------------
# Le graphe : documents et GMAO, puis rédaction
# ---------------------------------------------------------------------------

class Etat(TypedDict, total=False):
    question: str
    documents: list
    gmao: list | str
    reponse: str
    journal: Annotated[list, operator.add]


def construire_graphe(llm, *, parallele=True, gmao_en_panne=False, politique=None):
    from langgraph.errors import NodeError
    from langgraph.graph import END, START, StateGraph
    from langgraph.types import Command, RetryPolicy

    horloge = {"debut": time.perf_counter()}

    def maintenant():
        return round(time.perf_counter() - horloge["debut"], 2)

    async def documents(etat: Etat):
        debut = maintenant()
        await asyncio.sleep(LATENCE_DOCUMENTS)  # la recherche dans l'index, simulée
        trouves = {e["id"]: e for q in ("rame 12", "CV-2210") for e in chercher(q, k=4)}
        return {"documents": list(trouves.values()), "journal": [["documents", debut, maintenant(), "ok"]]}

    async def gmao(etat: Etat):
        debut = maintenant()
        await asyncio.sleep(LATENCE_GMAO_EN_PANNE if gmao_en_panne else LATENCE_GMAO)
        return {"gmao": ordres_de_travail(12), "journal": [["gmao", debut, maintenant(), "ok"]]}

    def secours(etat: Etat, error: NodeError):
        # la GMAO n'a pas répondu à temps : on continue avec les seuls documents
        return Command(update={"gmao": "indisponible",
                               "journal": [["gmao", 0.0, maintenant(), "délai dépassé"]]},
                       goto="rediger")

    async def rediger(etat: Etat):
        debut = maintenant()
        sources = "\n\n".join(f"[{e['id']}]\n{e['texte']}" for e in etat["documents"])
        if etat["gmao"] == "indisponible":
            gmao_txt = f"La GMAO n'a pas répondu dans le délai de {DELAI_GMAO:.0f} s."
        else:
            gmao_txt = json.dumps(etat["gmao"], ensure_ascii=False)
        reponse = await llm.ainvoke([
            {"role": "system", "content": CONSIGNE_REDACTION},
            {"role": "user", "content": f"Question : {etat['question']}\n\nExtraits :\n{sources}\n\n"
                                        f"GMAO :\n{gmao_txt}"}])
        return {"reponse": reponse.text, "journal": [["rédaction", debut, maintenant(), "ok"]]}

    options_gmao = {}
    if politique is not None:
        options_gmao["timeout"] = DELAI_GMAO
    if politique == "reessayer":
        options_gmao["retry_policy"] = RetryPolicy(max_attempts=3, initial_interval=0.5, jitter=False)
    if politique == "degrader":
        options_gmao["error_handler"] = secours

    g = StateGraph(Etat)
    g.add_node("documents", documents)
    g.add_node("gmao", gmao, **options_gmao)
    g.add_node("rediger", rediger)
    if parallele:
        g.add_edge(START, "documents")
        g.add_edge(START, "gmao")
        g.add_edge(["documents", "gmao"], "rediger")
    else:
        g.add_edge(START, "documents")
        g.add_edge("documents", "gmao")
        g.add_edge("gmao", "rediger")
    g.add_edge("rediger", END)
    return g.compile(), horloge


async def executer_graphe(llm, **options) -> dict:
    graphe, horloge = construire_graphe(llm, **options)
    horloge["debut"] = time.perf_counter()
    try:
        etat = await graphe.ainvoke({"question": QUESTION})
        return {"total": round(time.perf_counter() - horloge["debut"], 2), "journal": etat["journal"],
                "reponse": etat["reponse"], "erreur": None}
    except Exception as exc:  # noqa: BLE001 : on montre l'erreur telle que l'application la reçoit
        return {"total": round(time.perf_counter() - horloge["debut"], 2), "journal": [],
                "reponse": None, "erreur": f"{type(exc).__name__} : {exc}"}


# ---------------------------------------------------------------------------
# La boucle de recherche corrective
# ---------------------------------------------------------------------------

class EtatBoucle(TypedDict, total=False):
    question: str
    requete: str
    extraits: str
    repond: bool
    appels: int
    requetes: Annotated[list, operator.add]
    reponse: str
    issue: str


def construire_boucle(llm, budget: bool):
    """chercher -> juger -> (rédiger | chercher encore | abandonner).

    Le modèle juge si les extraits répondent ; sinon il reformule et la boucle repart.
    Sans budget, rien n'arrête la boucle quand la réponse n'existe pas dans les documents.
    """
    from langchain.tools import tool
    from langgraph.graph import END, START, StateGraph
    from pydantic import BaseModel, Field

    class Jugement(BaseModel):
        repond: bool = Field(description="Les extraits contiennent-ils la réponse à la question ?")
        nouvelle_requete: str = Field(description="Si non : une nouvelle requête de recherche, courte "
                                                   "(huit mots au plus)")

    juge = llm.with_structured_output(Jugement)

    @tool
    def chercher_documents(requete: str) -> str:
        """Renvoie les trois extraits les plus proches de la requête, comme une recherche vectorielle."""
        return "\n\n".join(f"[{e['id']}]\n{e['texte']}" for e in plus_proches(requete))

    async def chercher_noeud(etat: EtatBoucle, config):
        extraits = await chercher_documents.ainvoke({"requete": etat["requete"]}, config=config)
        return {"extraits": extraits, "requetes": [etat["requete"]]}

    async def juger(etat: EtatBoucle, config):
        deja = "\n".join(f"- {r}" for r in etat["requetes"])
        jugement = await juge.ainvoke([
            {"role": "system", "content": CONSIGNE_JUGE},
            {"role": "user", "content": f"Question : {etat['question']}\n\nRequêtes déjà essayées :\n{deja}"
                                        f"\n\nExtraits trouvés :\n{etat['extraits']}"}], config=config)
        return {"repond": jugement.repond, "requete": jugement.nouvelle_requete,
                "appels": etat.get("appels", 0) + 1}

    async def rediger(etat: EtatBoucle, config):
        reponse = await llm.ainvoke([
            {"role": "system", "content": CONSIGNE_REDACTION},
            {"role": "user", "content": f"Question : {etat['question']}\n\nExtraits :\n{etat['extraits']}"}],
            config=config)
        return {"reponse": reponse.text, "issue": "réponse"}

    def abandonner(etat: EtatBoucle):
        # l'application, pas le modèle, formule la réponse à l'utilisateur
        return {"issue": "budget atteint",
                "reponse": "Je n'ai trouvé aucun document qui réponde à cette question. "
                           f"Recherche arrêtée après {etat['appels']} appels au modèle."}

    def suite(etat: EtatBoucle) -> str:
        if etat["repond"]:
            return "rediger"
        if budget and etat["appels"] >= BUDGET_APPELS:
            return "abandonner"
        return "chercher"

    g = StateGraph(EtatBoucle)
    g.add_node("chercher", chercher_noeud)
    g.add_node("juger", juger)
    g.add_node("rediger", rediger)
    g.add_node("abandonner", abandonner)
    g.add_edge(START, "chercher")
    g.add_edge("chercher", "juger")
    g.add_conditional_edges("juger", suite, ["rediger", "chercher", "abandonner"])
    g.add_edge("rediger", END)
    g.add_edge("abandonner", END)
    return g.compile()


def executer_boucle(llm, budget: bool, etape: str) -> dict:
    from langgraph.errors import GraphRecursionError
    graphe = construire_boucle(llm, budget)
    trace = traceur()
    config = {"callbacks": [trace], "recursion_limit": LIMITE_SANS_BUDGET}
    debut = time.perf_counter()
    issue, reponse = None, None
    try:
        etat = asyncio.run(graphe.ainvoke({"question": QUESTION_SANS_REPONSE,
                                           "requete": QUESTION_SANS_REPONSE}, config=config))
        issue, reponse = etat["issue"], etat["reponse"]
    except GraphRecursionError:
        issue = f"limite de {LIMITE_SANS_BUDGET} étapes du graphe atteinte (GraphRecursionError)"
    evenements = trace.evenements
    return {
        "issue": issue,
        "reponse": reponse,
        "duree": round(time.perf_counter() - debut, 1),
        "appels_modele": sum(1 for e in evenements if e["type"] == "modèle"),
        "appels_outils": sum(1 for e in evenements if e["type"] == "outil"),
        "tokens_entree": sum(e.get("entree", 0) for e in evenements),
        "tokens_sortie": sum(e.get("sortie", 0) for e in evenements),
        "requetes": [e["detail"] for e in evenements if e["type"] == "outil"],
        "trace": ecrire_trace(etape, evenements),
        "evenements": evenements,
    }


def derniere_trace() -> dict:
    fichiers = sorted(TRACES.glob("*-boucle.jsonl")) if TRACES.exists() else []
    if not fichiers:
        erreur("aucune trace : lancez d'abord uv run orchestration.py boucle --live", code=2)
    lignes = fichiers[-1].read_text(encoding="utf-8").splitlines()
    return {"fichier": fichiers[-1].name, "evenements": [json.loads(l) for l in lignes]}


# ---------------------------------------------------------------------------
# Affichage
# ---------------------------------------------------------------------------

def frise(journal: list, total: float) -> None:
    echelle = min(4, 64 / max(total, 1))  # caractères par seconde
    for nom, debut, fin, statut in journal:
        barre = " " * int(debut * echelle) + "█" * max(1, int((fin - debut) * echelle))
        print(f"  {nom:<10} |{barre:<{int(total * echelle) + 1}}| {debut:4.1f} → {fin:4.1f} s  {statut}")
    print(f"  {'total':<10}  {total:.1f} s")


def afficher_parallele(r: dict) -> None:
    for cle, libelle in (("sequentiel", "L'un après l'autre"), ("parallele", "En parallèle")):
        print(f"\n{GRAS}{libelle}{NORMAL}")
        if r[cle]["erreur"]:
            print(f"  erreur : {r[cle]['erreur'][:160]}")
            continue
        frise(r[cle]["journal"], r[cle]["total"])
    if r["sequentiel"]["erreur"] or r["parallele"]["erreur"]:
        return
    print(f"\n{GRAS}Réponse{NORMAL}\n{r['parallele']['reponse']}")

    def phases(journal):
        redaction = next(j for j in journal if j[0] == "rédaction")
        return redaction[1], redaction[2] - redaction[1]

    (c1, r1), (c2, r2) = phases(r["sequentiel"]["journal"]), phases(r["parallele"]["journal"])
    print(f"\nConsultations terminées : {c1:.1f} s l'une après l'autre, {c2:.1f} s en parallèle"
          f" (la plus lente des deux).")
    print(f"Rédaction par le modèle : {r1:.1f} s, puis {r2:.1f} s. C'est elle qui pèse le plus.")


def afficher_panne(r: dict) -> None:
    print(f"\n{GRAS}GMAO en panne : {LATENCE_GMAO_EN_PANNE:.0f} s de latence, délai accordé "
          f"{DELAI_GMAO:.0f} s · politique : {r['politique']}{NORMAL}")
    if r["erreur"]:
        if r["politique"] == "reessayer":
            print(f"  Trois tentatives de {DELAI_GMAO:.0f} s chacune, séparées par des pauses de 0,5 puis 1 s.")
        print(f"  Après {r['total']:.1f} s, l'application reçoit : {r['erreur'][:160]}")
        print("  Aucune réponse pour l'utilisateur.")
        return
    frise(r["journal"], r["total"])
    print(f"\n{GRAS}Réponse{NORMAL}\n{r['reponse']}")


def afficher_agent(r: dict) -> None:
    print(f"\n{GRAS}Question : {QUESTION_SANS_REPONSE}{NORMAL}")
    print("Boucle : chercher, puis le modèle juge les extraits ; s'ils ne répondent pas, il reformule.\n")
    for k, q in enumerate(r["requetes"], 1):
        print(f"  outil {k:2d} : {q}")
    print(f"\nIssue : {r['issue']}")
    print(f"{r['appels_modele']} appels au modèle, {r['appels_outils']} appels d'outils, "
          f"{r['tokens_entree']} tokens en entrée, {r['tokens_sortie']} en sortie, {r['duree']} s")
    if r["reponse"]:
        print(f"\n{GRAS}Réponse rendue à l'utilisateur{NORMAL}\n{r['reponse'][:600]}")
    print(f"\nTrace écrite : traces/{r['trace']}")


def afficher_traces(r: dict) -> None:
    print(f"\n{GRAS}Trace de la dernière boucle : traces/{r['fichier']}{NORMAL}\n")
    print(f"{'n°':>3} | {'début':>6} | {'durée':>6} | {'type':<6} | {'entrée':>6} | {'sortie':>6} | détail")
    print("-" * 110)
    cumul = 0
    for k, e in enumerate(r["evenements"], 1):
        cumul += e.get("entree", 0)
        entree = str(e["entree"]) if "entree" in e else ""
        sortie = str(e["sortie"]) if "sortie" in e else ""
        detail = e.get("detail", "") + (f" -> {e['resultat']}" if e.get("resultat") else "")
        print(f"{k:>3} | {e['t']:>5.1f}s | {e['duree']:>5.1f}s | {e['type']:<6} | {entree:>6} | {sortie:>6} | "
              f"{detail[:62]}")
    print(f"\nTokens en entrée, cumulés : {cumul}. Chaque évaluation relit la question, toutes les requêtes "
          "déjà essayées et les extraits du tour : chaque tour se paie, et le total croît avec le nombre de tours.")


# ---------------------------------------------------------------------------

def main() -> None:
    parseur = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parseur.add_argument("etape", choices=["parallele", "echouer", "reessayer", "degrader",
                                           "boucle", "budget", "traces"])
    ajouter_options(parseur)
    args = parseur.parse_args()
    demo = Demo(__file__, args)

    def calcul():
        if args.etape == "traces":
            return derniere_trace()
        llm = modele(demo)
        if args.etape == "parallele":
            async def les_deux():
                # une seule boucle asyncio : le client du modèle y reste attaché
                return {"sequentiel": await executer_graphe(llm, parallele=False),
                        "parallele": await executer_graphe(llm, parallele=True)}
            return asyncio.run(les_deux())
        if args.etape in ("echouer", "reessayer", "degrader"):
            resultat = asyncio.run(executer_graphe(llm, gmao_en_panne=True, politique=args.etape))
            return dict(resultat, politique=args.etape)
        return executer_boucle(llm, budget=args.etape == "budget", etape=args.etape)

    affichage = {"parallele": afficher_parallele, "echouer": afficher_panne, "reessayer": afficher_panne,
                 "degrader": afficher_panne, "boucle": afficher_agent, "budget": afficher_agent,
                 "traces": afficher_traces}[args.etape]
    resultat = demo.executer(args.etape, calcul, rejouer=affichage)
    if args.live:
        affichage(resultat)


if __name__ == "__main__":
    main()
