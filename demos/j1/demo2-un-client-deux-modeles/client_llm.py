"""Démo 2 du jour 1 (slide S29) : un client, deux modèles.

Trois étapes, sur le même rapport d'intervention de l'exploitant ferroviaire :

  flux       un résumé de deux lignes, puis un compte rendu de deux pages, en flux :
             temps au premier token, durée totale, débit
  structure  deux rapports transformés en fiches validées par Pydantic, puis
             soumises aux contrôles métier
  reprise    une erreur 429 simulée : passagère (le SDK réessaie seul), puis
             persistante (l'application bascule vers le modèle d'un autre fournisseur)

Les deux modèles passent par OpenRouter, avec le même client et la même clé : MODELE
(un modèle d'OpenAI) et, avec --comparaison, MODELE_COMPARAISON (GLM ou DeepSeek). D'un
modèle à l'autre, seul l'identifiant change : voir config_api() dans demos/commun.py.

Exemples :
  python3 client_llm.py flux                         répétition
  uv run client_llm.py flux --live                   direct, le modèle d'OpenAI
  uv run client_llm.py flux --live --comparaison     direct, le modèle de comparaison
  uv run client_llm.py reprise --live --enregistrer
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI.parents[1]))
sys.path.insert(0, str(ICI))

from commun import (DONNEES, Demo, ajouter_options, config_api, entier,  # noqa: E402
                    erreur, extrait, lire_flux, rejouer_flux, tableau, titre)

RAPPORT = DONNEES / "RI-2026-0871_rapport.md"
CONTEXTE = ("Tu assistes le service maintenance d'un exploitant ferroviaire régional. "
            "Écris en texte sobre, sans emoji, et n'invente aucune information absente du rapport.")

DEMANDES = [
    ("Résumé en deux lignes",
     "Résume ce rapport d'intervention en deux lignes."),
    ("Compte rendu détaillé",
     "À partir de ce rapport d'intervention, rédige un compte rendu détaillé de 250 mots au plus "
     "pour le responsable de la maintenance : contexte, opérations, anomalies, risques et actions à mener."),
]


# ---------------------------------------------------------------------------
# Étape 1 : la réponse en flux
# ---------------------------------------------------------------------------

def mesures(r: dict) -> None:
    u = r["usage"]
    print(f"\n[premier token : {r['premier_token']:.2f} s · durée totale : {r['total']:.2f} s"
          f" · {entier(u.get('sortie', 0))} tokens de sortie]")


def calcul_flux(demo: Demo) -> dict:
    client = demo.client()
    texte = RAPPORT.read_text(encoding="utf-8")
    demandes = []
    for libelle, consigne in DEMANDES:
        titre(libelle)
        r = lire_flux(client, demo.modele, input=[
            {"role": "developer", "content": CONTEXTE},
            {"role": "user", "content": f"{consigne}\n\n{texte}"},
        ])
        mesures(r)
        demandes.append({"libelle": libelle, **r})
    return {"demandes": demandes}


def rejouer_flux_demo(res: dict) -> None:
    for d in res["demandes"]:
        titre(d["libelle"])
        rejouer_flux(d)
        mesures(d)


def bilan_flux(res: dict) -> None:
    titre("Bilan")
    lignes = []
    for d in res["demandes"]:
        u = d["usage"]
        visibles = u.get("sortie", 0) - u.get("raisonnement", 0)
        generation = d["total"] - d["premier_token"]
        debit = f"{visibles / generation:.0f} tokens/s" if generation > 0 else ""
        lignes.append([d["libelle"], f"{d['premier_token']:.2f} s", f"{d['total']:.2f} s",
                       entier(u.get("sortie", 0)), entier(u.get("raisonnement", 0)), debit])
    tableau(["Demande", "Premier token", "Durée totale", "Tokens de sortie", "dont raisonnement", "Débit"], lignes)


# ---------------------------------------------------------------------------
# Étape 2 : la sortie structurée
# ---------------------------------------------------------------------------

RAPPORTS = [DONNEES / "RI-2026-0871_rapport.md", DONNEES / "RI-2026-0874_rapport.md"]


def calcul_structure(demo: Demo) -> dict:
    from intervention import Intervention, controler

    client = demo.client()
    fiches = []
    for chemin in RAPPORTS:
        debut = time.perf_counter()
        r = {"rapport": chemin.name}
        try:
            reponse = client.responses.parse(
                model=demo.modele,
                input=[
                    {"role": "developer", "content": "Extrais du rapport d'intervention les informations de la fiche."},
                    {"role": "user", "content": chemin.read_text(encoding="utf-8")},
                ],
                text_format=Intervention,
            )
            fiche = reponse.output_parsed
            r["fiche"] = fiche.model_dump()
            r["anomalies"] = controler(fiche)
        except Exception as exc:  # le modèle n'a pas produit une fiche conforme au schéma
            r["erreur"] = f"{type(exc).__name__} : {extrait(str(exc), 400)}"
        r["duree"] = round(time.perf_counter() - debut, 2)
        afficher_fiche(r)
        fiches.append(r)
    return {"fiches": fiches}


def afficher_fiche(r: dict) -> None:
    titre(f"{r['rapport']}  ({r['duree']:.1f} s)")
    if "erreur" in r:
        print("Pas de fiche conforme au schéma.")
        print(r["erreur"])
        return
    print(json.dumps(r["fiche"], ensure_ascii=False, indent=2))
    if r["anomalies"]:
        print("\nContrôles métier : fiche REJETÉE")
        for anomalie in r["anomalies"]:
            print(f"  - {anomalie}")
    else:
        print("\nContrôles métier : aucune anomalie, fiche acceptée.")


def rejouer_structure(res: dict) -> None:
    for r in res["fiches"]:
        time.sleep(min(r["duree"], 3))
        afficher_fiche(r)


# ---------------------------------------------------------------------------
# Étape 3 : la reprise sur erreur, puis la bascule
# ---------------------------------------------------------------------------

SCENARIOS = [
    ("Erreur passagère : deux refus, puis la requête passe", 2),
    ("Quota épuisé : toutes les tentatives sont refusées", None),
]


def calcul_reprise(demo: Demo) -> dict:
    import httpx
    import openai

    class QuotaSimule(httpx.BaseTransport):
        """Répond 429 aux `echecs` premières requêtes (toujours si None), puis laisse passer."""

        def __init__(self, echecs, journal: list):
            self.echecs = echecs
            self.journal = journal
            self.reel = httpx.HTTPTransport()
            self.debut = time.perf_counter()

        def handle_request(self, request):
            numero = len(self.journal) + 1
            instant = round(time.perf_counter() - self.debut, 2)
            if self.echecs is None or numero <= self.echecs:
                self.journal.append([instant, 429])
                print(f"  tentative {numero} à +{instant:.1f} s : 429 Too Many Requests (simulé)", flush=True)
                return httpx.Response(429, request=request, json={"error": {
                    "message": "Rate limit reached (simulation de la démo)",
                    "type": "requests", "param": None, "code": "rate_limit_exceeded"}})
            reponse = self.reel.handle_request(request)
            self.journal.append([instant, reponse.status_code])
            print(f"  tentative {numero} à +{instant:.1f} s : {reponse.status_code}", flush=True)
            return reponse

    texte = RAPPORT.read_text(encoding="utf-8")
    entree = [{"role": "user", "content": f"Résume ce rapport d'intervention en une ligne.\n\n{texte}"}]
    scenarios = []
    for nom, echecs in SCENARIOS:
        titre(nom)
        journal = []
        client = demo.client(max_retries=3, http_client=httpx.Client(transport=QuotaSimule(echecs, journal)))
        r = {"scenario": nom, "tentatives": journal}
        try:
            reponse = client.responses.create(model=demo.modele, input=entree)
            r["issue"] = "réussite"
            r["reponse"] = extrait(reponse.output_text, 220)
        except openai.RateLimitError:
            autre = config_api(comparaison=True)
            r["issue"] = "bascule"
            r["modele_secours"] = autre["modele"]
            print(f"\nToujours 429 après {len(journal)} tentatives : bascule vers {autre['modele']}.", flush=True)
            debut = time.perf_counter()
            try:
                secours = openai.OpenAI(base_url=autre["base_url"], api_key=autre["cle"], max_retries=0)
                reponse = secours.responses.create(model=autre["modele"], input=entree)
                r["reponse"] = extrait(reponse.output_text, 220)
            except openai.APIError:
                r["issue"] = "file d'attente"
            r["duree_secours"] = round(time.perf_counter() - debut, 2)
        afficher_issue(r)
        scenarios.append(r)
    return {"scenarios": scenarios}


def afficher_issue(r: dict) -> None:
    if r["issue"] == "réussite":
        print(f"\nRéponse obtenue après {len(r['tentatives'])} tentatives : {r['reponse']}")
    elif r["issue"] == "bascule":
        print(f"Réponse de {r['modele_secours']} en {r['duree_secours']:.1f} s : {r['reponse']}")
    else:
        print(f"{r['modele_secours']} ne répond pas non plus : une application réelle mettrait la demande"
              " en file d'attente (la démo n'en a pas).")


def rejouer_reprise(res: dict) -> None:
    for r in res["scenarios"]:
        titre(r["scenario"])
        debut = time.perf_counter()
        for numero, (instant, statut) in enumerate(r["tentatives"], start=1):
            attente = instant - (time.perf_counter() - debut)
            if attente > 0:
                time.sleep(attente)
            precision = " Too Many Requests (simulé)" if statut == 429 else ""
            print(f"  tentative {numero} à +{instant:.1f} s : {statut}{precision}", flush=True)
        if r["issue"] != "réussite":
            print(f"\nToujours 429 après {len(r['tentatives'])} tentatives : bascule vers {r['modele_secours']}.",
                  flush=True)
            time.sleep(min(r.get("duree_secours", 0), 3))
        afficher_issue(r)


# ---------------------------------------------------------------------------

def main() -> None:
    parseur = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parseur.add_argument("etape", choices=["flux", "structure", "reprise"])
    ajouter_options(parseur, comparaison=True)
    args = parseur.parse_args()
    demo = Demo(__file__, args)
    if args.etape == "reprise" and args.comparaison:
        erreur("la reprise part toujours du modèle principal et bascule vers MODELE_COMPARAISON : "
               "lancez-la sans --comparaison.")
    if args.etape == "reprise" and args.live and not config_api(comparaison=True)["modele"]:
        erreur("la bascule a besoin de MODELE_COMPARAISON dans demos/.env.")

    if args.etape == "flux":
        res = demo.executer("flux", lambda: calcul_flux(demo), rejouer_flux_demo)
        bilan_flux(res)
    elif args.etape == "structure":
        demo.executer("structure", lambda: calcul_structure(demo), rejouer_structure)
    else:
        demo.executer("reprise", lambda: calcul_reprise(demo), rejouer_reprise)


if __name__ == "__main__":
    main()
