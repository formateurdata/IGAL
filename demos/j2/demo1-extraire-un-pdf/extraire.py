# /// script
# requires-python = ">=3.10"
# dependencies = ["pypdf>=6", "docling>=2.150,<3"]
# ///
"""Démo 1 du jour 2 : le même PDF, deux extracteurs.

Étapes :
  pypdf    la procédure PR-MAINT-0412 lue par pypdf : texte brut, page par page
  docling  la même procédure convertie en Markdown par Docling
  scan     la note de sécurité NS-2026-14 numérisée : pypdf, puis Docling avec OCR

Modes :
  python3 extraire.py <étape>                       répétition : affiche les sorties enregistrées
  uv run extraire.py <étape> --live                 direct : extrait réellement
  uv run extraire.py <étape> --live --enregistrer   direct, et réécrit les sorties

Les sorties (dossier sorties/) sont aussi les textes remis au TP 1. Elles ne
dépendent d'aucun LLM : elles sont fournies telles quelles.

Docling n'est installé que sur le poste du formateur : `uv run` l'installe dans
un environnement à part au premier lancement (PyTorch compris, quelques minutes).
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from commun import DONNEES, GRAS, NORMAL, ajouter_options, erreur  # noqa: E402

ICI = Path(__file__).resolve().parent
SORTIES = ICI / "sorties"
PROCEDURE = DONNEES / "PR-MAINT-0412_disques-de-frein.pdf"
NOTE = DONNEES / "NS-2026-14_capteurs-de-vitesse_numerise.pdf"

FICHIERS = {
    "pypdf": "PR-MAINT-0412_pypdf.txt",
    "docling": "PR-MAINT-0412_docling.md",
    "scan-pypdf": "NS-2026-14_pypdf.txt",
    "scan-docling": "NS-2026-14_docling.md",
}
JOURNAL = SORTIES / "extraction.json"


# ---------------------------------------------------------------------------
# Extraction (mode direct)
# ---------------------------------------------------------------------------

def avec_pypdf(pdf: Path) -> dict:
    from pypdf import PdfReader
    debut = time.perf_counter()
    pages = [page.extract_text() or "" for page in PdfReader(pdf).pages]
    texte = "".join(f"\n=== page {i} ===\n{t}\n" for i, t in enumerate(pages, 1))
    return {"texte": texte.lstrip("\n"), "duree": round(time.perf_counter() - debut, 2),
            "caracteres_par_page": [len(t) for t in pages]}


def avec_docling(pdf: Path) -> dict:
    from docling.document_converter import DocumentConverter
    print(f"[conversion de {pdf.name} par Docling : analyse de la mise en page, des tableaux, OCR ...]",
          flush=True)
    debut = time.perf_counter()
    document = DocumentConverter().convert(pdf).document
    return {"texte": document.export_to_markdown(), "duree": round(time.perf_counter() - debut, 1)}


def versions() -> dict:
    from importlib.metadata import version
    return {nom: version(nom) for nom in ("pypdf", "docling")}


def extraire(etape: str) -> dict:
    if etape == "pypdf":
        return {"pypdf": avec_pypdf(PROCEDURE)}
    if etape == "docling":
        return {"docling": avec_docling(PROCEDURE)}
    return {"scan-pypdf": avec_pypdf(NOTE), "scan-docling": avec_docling(NOTE)}


def enregistrer(resultats: dict) -> None:
    SORTIES.mkdir(exist_ok=True)
    journal = json.loads(JOURNAL.read_text(encoding="utf-8")) if JOURNAL.exists() else {}
    for cle, res in resultats.items():
        (SORTIES / FICHIERS[cle]).write_text(res["texte"], encoding="utf-8")
        journal[cle] = {k: v for k, v in res.items() if k != "texte"}
        journal[cle]["enregistre_le"] = datetime.now().strftime("%Y-%m-%d %H:%M")
    journal["versions"] = versions()
    JOURNAL.write_text(json.dumps(journal, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n[enregistré : sorties/{', sorties/'.join(FICHIERS[c] for c in resultats)}]")


# ---------------------------------------------------------------------------
# Relecture (mode répétition)
# ---------------------------------------------------------------------------

def relire(etape: str) -> dict:
    cles = {"pypdf": ["pypdf"], "docling": ["docling"], "scan": ["scan-pypdf", "scan-docling"]}[etape]
    if not JOURNAL.exists():
        erreur("pas de sorties enregistrées : uv run extraire.py <étape> --live --enregistrer", code=2)
    journal = json.loads(JOURNAL.read_text(encoding="utf-8"))
    resultats = {}
    for cle in cles:
        fichier = SORTIES / FICHIERS[cle]
        if not fichier.exists() or cle not in journal:
            erreur(f"sortie absente : sorties/{FICHIERS[cle]}", code=2)
        resultats[cle] = dict(journal[cle], texte=fichier.read_text(encoding="utf-8"))
    v = journal.get("versions", {})
    print(f"{GRAS}[répétition · extraction enregistrée le {resultats[cles[0]]['enregistre_le']}"
          f" · pypdf {v.get('pypdf', '?')} · docling {v.get('docling', '?')}]{NORMAL}")
    return resultats


# ---------------------------------------------------------------------------
# Affichage
# ---------------------------------------------------------------------------

def titre(texte: str) -> None:
    print(f"\n{GRAS}{texte}{NORMAL}\n" + "-" * min(len(texte), 78))


def zone(texte: str, debut: str, fin: str) -> list[str]:
    """Les lignes comprises entre deux repères (le repère de début compris)."""
    lignes = texte.splitlines()
    try:
        i = next(k for k, l in enumerate(lignes) if debut in l)
        j = next(k for k in range(i + 1, len(lignes)) if fin in lignes[k])
    except StopIteration:
        return lignes
    return lignes[i:j]


def numeroter(lignes: list[str]) -> None:
    for k, ligne in enumerate(lignes, 1):
        print(f"{k:3d} | {ligne}")


def montrer_pypdf(res: dict, complet: bool) -> None:
    if complet:
        titre("Le texte rendu par pypdf, page par page")
        print(res["texte"])
    titre("Le tableau des seuils, tel que pypdf le rend (lignes numérotées)")
    numeroter(zone(res["texte"], "Critères d", "7. Fin"))
    print(f"\nExtraction en {res['duree']} s. Caractères par page : {res['caracteres_par_page']}")
    print("À observer : plus de colonnes ; une cellule coupée sur plusieurs lignes ; des mots coupés"
          " par un tiret (« nou- veau »).")


def montrer_docling(res: dict, complet: bool) -> None:
    if complet:
        titre("Le Markdown produit par Docling")
        print(res["texte"])
    titre("Les titres reconnus par Docling")
    for ligne in res["texte"].splitlines():
        if ligne.startswith("#"):
            print("  " + ligne)
    titre("Le tableau des seuils, en Markdown")
    print("\n".join(l for l in zone(res["texte"], "Critères d", "7. Fin") if l.strip()))
    print(f"\nConversion en {res['duree']} s, chargement des modèles compris.")
    print("À observer : une ligne du tableau = un constat, un seuil, une décision. Les titres sont"
          " balisés : le TP 1 pourra découper par sections.")


def montrer_scan(resultats: dict, complet: bool) -> None:
    brut = resultats["scan-pypdf"]
    titre("La note NS-2026-14 numérisée, lue par pypdf")
    print(f"Caractères extraits par page : {brut['caracteres_par_page']}")
    if not brut["texte"].replace("=== page 1 ===", "").strip():
        print("Aucun texte : la page est une image. Pour un RAG, ce document n'existe pas.")
    ocr = resultats["scan-docling"]
    titre("La même note, lue par Docling avec OCR")
    print(ocr["texte"] if complet else "\n".join(ocr["texte"].splitlines()[:40]))
    print(f"\nConversion en {ocr['duree']} s.")
    print("À observer : le texte et le tableau sont retrouvés ; relire les identifiants et les"
          " espaces : une OCR se relit.")


def main() -> None:
    parseur = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parseur.add_argument("etape", choices=["pypdf", "docling", "scan"])
    parseur.add_argument("--complet", action="store_true", help="afficher les textes entiers")
    ajouter_options(parseur)
    args = parseur.parse_args()
    if args.enregistrer and not args.live:
        erreur("--enregistrer s'utilise avec --live.")

    if args.live:
        print(f"{GRAS}[direct · extraction sur ce poste]{NORMAL}")
        resultats = extraire(args.etape)
        if args.enregistrer:
            enregistrer(resultats)
    else:
        resultats = relire(args.etape)

    if args.etape == "pypdf":
        montrer_pypdf(resultats["pypdf"], args.complet)
    elif args.etape == "docling":
        montrer_docling(resultats["docling"], args.complet)
    else:
        montrer_scan(resultats, args.complet)


if __name__ == "__main__":
    main()
