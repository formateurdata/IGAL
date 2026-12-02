"""Démo 1 du jour 1 (slide S23) : combien coûte un document ?

Deux étapes :

  tokenizers  le même paragraphe en français et en anglais, compté par trois
              tokenizers ; une ligne de références découpée en tokens.
              Plan B de la partie faite sur Tiktokenizer. Aucun appel API.
  cout        la même procédure envoyée en Markdown, puis en PDF (detail low,
              puis high) : tokens facturés, coût d'un appel, coût à l'échelle.

Exemples :
  python3 cout_document.py tokenizers          répétition
  uv run cout_document.py tokenizers --live    direct (tiktoken, sans réseau une fois en cache)
  uv run cout_document.py cout --live          direct : trois appels au modèle, par OpenRouter
  uv run cout_document.py cout --live --enregistrer
"""

from __future__ import annotations

import argparse
import base64
import os
import sys
import time
from pathlib import Path

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI.parents[1]))

from commun import (DONNEES, Demo, ajouter_options, dollars, entier, extrait,  # noqa: E402
                    tableau, tarifs, titre, usage_en_dict)

PROCEDURE_MD = DONNEES / "PR-MAINT-0412_disques-de-frein.md"
PROCEDURE_PDF = DONNEES / "PR-MAINT-0412_disques-de-frein.pdf"
CONSIGNE = "Résume cette procédure en cinq points, pour un technicien qui la découvre."

ENCODAGES = [
    ("gpt2", "GPT-2 (le TP Transformer Explainer)"),
    ("cl100k_base", "GPT-3.5 et GPT-4"),
    ("o200k_base", "GPT-4o et GPT-5"),
]


def encodage(nom: str):
    # Le cache local permet de rejouer cette étape sans réseau.
    os.environ.setdefault("TIKTOKEN_CACHE_DIR", str(ICI / "cache-tiktoken"))
    import tiktoken
    return tiktoken.get_encoding(nom)


# ---------------------------------------------------------------------------
# Étape 1 : trois tokenizers
# ---------------------------------------------------------------------------

def calcul_tokenizers() -> dict:
    fr = (ICI / "paragraphe_fr.txt").read_text(encoding="utf-8")
    en = (ICI / "paragraphe_en.txt").read_text(encoding="utf-8")
    refs = (ICI / "references.txt").read_text(encoding="utf-8").strip()
    lignes = []
    for nom, usage in ENCODAGES:
        enc = encodage(nom)
        lignes.append({
            "encodage": nom,
            "modeles": usage,
            "fr": len(enc.encode(fr)),
            "en": len(enc.encode(en)),
            "references": [enc.decode([t]) for t in enc.encode(refs)],
        })
    return {"mots_fr": len(fr.split()), "mots_en": len(en.split()), "references": refs, "lignes": lignes}


def afficher_tokenizers(r: dict) -> None:
    titre(f"Le même paragraphe : {r['mots_fr']} mots en français, {r['mots_en']} en anglais")
    lignes = []
    for l in r["lignes"]:
        surcout = 100 * (l["fr"] - l["en"]) / l["en"]
        lignes.append([l["encodage"], l["modeles"], entier(l["fr"]), entier(l["en"]), f"{surcout:+.0f} %"])
    tableau(["Tokenizer", "Utilisé par", "Français", "Anglais", "Surcoût du français"], lignes)

    titre("Une ligne de références")
    print(r["references"])
    for l in r["lignes"]:
        print(f"\n{l['encodage']} : {len(l['references'])} tokens")
        print(" | ".join(t.strip() or "␣" for t in l["references"]))


# ---------------------------------------------------------------------------
# Étape 2 : Markdown contre PDF
# ---------------------------------------------------------------------------

def envois() -> list:
    texte = PROCEDURE_MD.read_text(encoding="utf-8")
    pdf = base64.b64encode(PROCEDURE_PDF.read_bytes()).decode("ascii")

    def fichier_pdf(detail: str) -> dict:
        return {
            "type": "input_file",
            "filename": PROCEDURE_PDF.name,
            "file_data": f"data:application/pdf;base64,{pdf}",
            "detail": detail,  # low ou high : agit sur les images des pages, pas sur le texte extrait
        }

    return [
        ("Markdown", [{"role": "user", "content": [
            {"type": "input_text", "text": f"{CONSIGNE}\n\n{texte}"}]}]),
        ("PDF, detail low", [{"role": "user", "content": [
            fichier_pdf("low"), {"type": "input_text", "text": CONSIGNE}]}]),
        ("PDF, detail high", [{"role": "user", "content": [
            fichier_pdf("high"), {"type": "input_text", "text": CONSIGNE}]}]),
    ]


def calcul_cout(demo: Demo, volume: int) -> dict:
    nom_tokenizer = os.environ.get("TOKENIZER", "o200k_base")
    texte = PROCEDURE_MD.read_text(encoding="utf-8")
    estimation = len(encodage(nom_tokenizer).encode(f"{CONSIGNE}\n\n{texte}"))
    print(f"Estimation locale avant tout appel ({nom_tokenizer}) : {entier(estimation)} tokens d'entrée\n")

    import openai

    client = demo.client()
    resultats = []
    for libelle, entree in envois():
        print(f"Envoi : {libelle}…", flush=True)
        debut = time.perf_counter()
        try:
            reponse = client.responses.create(model=demo.modele, input=entree)
        except openai.BadRequestError as exc:  # par exemple : un modèle qui n'accepte pas les PDF
            message = exc.body.get("message", str(exc)) if isinstance(exc.body, dict) else str(exc)
            resultats.append({"format": libelle, "duree": round(time.perf_counter() - debut, 2),
                              "erreur": extrait(message, 120)})
            continue
        resultats.append({
            "format": libelle,
            "duree": round(time.perf_counter() - debut, 2),
            "usage": usage_en_dict(reponse.usage),
            "extrait": extrait(reponse.output_text, 220),
        })
    return {
        "tokenizer": nom_tokenizer,
        "estimation": estimation,
        "tarifs": tarifs(),
        "volume": volume,
        "envois": resultats,
    }


def rejouer_cout(r: dict) -> None:
    print(f"Estimation locale avant tout appel ({r['tokenizer']}) : {entier(r['estimation'])} tokens d'entrée\n")
    for envoi in r["envois"]:
        print(f"Envoi : {envoi['format']}…", flush=True)
        time.sleep(min(envoi["duree"], 3))


def cout_appel(usage: dict, prix: dict):
    if prix.get("entree") is None or prix.get("sortie") is None:
        return None
    return usage["entree"] * prix["entree"] / 1e6 + usage["sortie"] * prix["sortie"] / 1e6


def afficher_cout(r: dict) -> None:
    prix = r["tarifs"]
    titre("Ce que l'API a facturé")
    lignes = []
    for envoi in r["envois"]:
        if "erreur" in envoi:
            lignes.append([envoi["format"], "refusé", "", "", "", "", ""])
            continue
        u = envoi["usage"]
        cout = cout_appel(u, prix)
        lignes.append([
            envoi["format"],
            entier(u["entree"]),
            entier(u["sortie"]),
            entier(u.get("raisonnement", 0)),
            dollars(cout),
            dollars(cout * r["volume"], 2) if cout is not None else "",
            dollars(u["facture"], 5) if u.get("facture") is not None else "",
        ])
    tableau(["Format", "Entrée", "Sortie", "dont raisonnement", "Un appel",
             f"{entier(r['volume'])} documents", "Débité par OpenRouter"], lignes)
    for envoi in r["envois"]:
        if "erreur" in envoi:
            print(f"{envoi['format']} : refusé par le modèle ({envoi['erreur']})")

    if prix.get("entree") is not None and prix.get("sortie") is not None:
        def virgule(x):
            return f"{x:g}".replace(".", ",")
        source = {"OpenRouter": "publiés par OpenRouter", "demos/.env": "relevés dans demos/.env"}.get(
            prix.get("source"), "")
        print(f"\nTarifs utilisés, {source} : {virgule(prix['entree'])} $ par million de tokens en entrée, "
              f"{virgule(prix['sortie'])} $ en sortie.")

    if "usage" not in r["envois"][0]:
        return  # le Markdown a été refusé : plus de référence pour comparer, le refus est affiché plus haut
    markdown = r["envois"][0]["usage"]["entree"]
    print(f"\nEstimation locale : {entier(r['estimation'])} tokens · facturé en Markdown : {entier(markdown)}"
          f" (l'écart vient de l'enveloppe du message, et du tokenizer si le modèle n'utilise pas {r['tokenizer']}).")
    for envoi in r["envois"][1:]:
        if "usage" in envoi:
            ecart = 100 * (envoi["usage"]["entree"] - markdown) / markdown
            print(f"{envoi['format']} : {ecart:+.0f} % de tokens d'entrée par rapport au Markdown.")

    titre("Début de la réponse, en Markdown")
    print(r["envois"][0]["extrait"])


# ---------------------------------------------------------------------------

def main() -> None:
    parseur = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parseur.add_argument("etape", choices=["tokenizers", "cout"], nargs="?", default="cout")
    parseur.add_argument("--volume", type=int, default=3000,
                         help="nombre de documents pour l'extrapolation du coût (3000 par défaut)")
    ajouter_options(parseur)
    args = parseur.parse_args()
    demo = Demo(__file__, args)

    if args.etape == "tokenizers":
        r = demo.executer("tokenizers", calcul_tokenizers)
        afficher_tokenizers(r)
    else:
        r = demo.executer("cout", lambda: calcul_cout(demo, args.volume), rejouer_cout)
        afficher_cout(r)


if __name__ == "__main__":
    main()
