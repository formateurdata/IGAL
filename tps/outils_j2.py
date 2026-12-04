"""Outils communs aux TP du jour 2 : le corpus, les questions de référence, la configuration.

Ce module n'utilise que la bibliothèque standard. Le paquet openai n'est importé que par
client(), au premier appel à l'API.

La configuration se lit dans les variables d'environnement, ou dans le fichier tps/.env
(lignes NOM=valeur), sans jamais écraser une variable déjà définie :

    OPENROUTER_API_KEY  la clé OpenRouter fournie pour la formation : une seule clé pour
                        les modèles de tous les fournisseurs, par une API compatible OpenAI
    MODELE              l'identifiant OpenRouter du modèle qui rédige les réponses,
                        « fournisseur/modèle » (par exemple openai/gpt-6-luna) ; sans
                        fournisseur, c'est un modèle d'OpenAI
    EMBEDDINGS          le modèle d'embeddings, text-embedding-3-small par défaut
    PRIX_EMBEDDINGS     son prix en dollars par million de tokens, 0.02 par défaut
    OPENAI_API_KEY      en secours, si OpenRouter est indisponible : une clé OpenAI. Elle ne
                        sert que si OPENROUTER_API_KEY est vide, et seulement pour les modèles
                        d'OpenAI : le préfixe « openai/ » est retiré ici.
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

TPS = Path(__file__).resolve().parent
CORPUS = TPS / "j2-corpus"
DOCUMENTS = CORPUS / "documents"
EXTRAITS = TPS / "j2-tp1-du-document-aux-extraits" / "extraits.jsonl"
INDEX = TPS / "j2-tp2-premier-rag" / "index"
COLLECTION = "corpus"
OPENROUTER = "https://openrouter.ai/api/v1"

# Les habilitations de chaque profil d'utilisateur. Dans une application, elles viennent
# de l'annuaire de l'entreprise, à partir de l'identité de l'utilisateur connecté.
PROFILS = {
    "technicien": ["maintenance"],
    "securite": ["maintenance", "sécurité"],
}


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

def charger_env() -> None:
    """Lit tps/.env sans écraser les variables déjà définies. N'affiche aucune valeur."""
    fichier = TPS / ".env"
    if not fichier.exists():
        return
    for ligne in fichier.read_text(encoding="utf-8").splitlines():
        ligne = ligne.strip()
        if not ligne or ligne.startswith("#") or "=" not in ligne:
            continue
        nom, valeur = ligne.split("=", 1)
        valeur = re.sub(r"\s+#.*$", "", valeur)  # un commentaire en fin de ligne ne fait pas partie de la valeur
        valeur = valeur.strip().strip('"').strip("'")
        if valeur:
            os.environ.setdefault(nom.strip(), valeur)


def config() -> dict:
    """La clé, l'adresse et les modèles. OpenRouter si OPENROUTER_API_KEY est remplie ;
    sinon l'API OpenAI, si OPENAI_API_KEY l'est."""
    charger_env()
    try:
        prix = float(os.environ.get("PRIX_EMBEDDINGS", "0.02").replace(",", "."))
    except ValueError:
        prix = 0.02
    cle_openai = os.environ.get("OPENAI_API_KEY", "")
    cle_openrouter = os.environ.get("OPENROUTER_API_KEY", "")
    par_openrouter = bool(cle_openrouter) or not cle_openai

    def nom(modele: str) -> str:
        if par_openrouter:
            return f"openai/{modele}" if modele and "/" not in modele else modele
        return modele.removeprefix("openai/")

    return {
        "fournisseur": "OpenRouter" if par_openrouter else "OpenAI",
        "cle": cle_openrouter if par_openrouter else cle_openai,
        "base_url": OPENROUTER if par_openrouter else None,
        "modele": nom(os.environ.get("MODELE", "")),
        "embeddings": nom(os.environ.get("EMBEDDINGS", "text-embedding-3-small")),
        "prix_embeddings": prix,
    }


def arreter(message: str) -> None:
    print(f"\nArrêt : {message}", file=sys.stderr)
    sys.exit(1)


def client():
    """Le client du paquet openai : vers OpenRouter, ou vers l'API OpenAI en secours."""
    c = config()
    if not c["cle"]:
        arreter("aucune clé. Créez tps/.env avec la ligne OPENROUTER_API_KEY=<la clé fournie pour "
                "la formation>.")
    if c["fournisseur"] == "OpenAI" and "/" in c["modele"]:
        arreter(f"{c['modele']} n'est servi que par OpenRouter : renseignez OPENROUTER_API_KEY.")
    from openai import OpenAI
    return OpenAI(api_key=c["cle"], base_url=c["base_url"])


def modele() -> str:
    m = config()["modele"]
    if not m:
        arreter("MODELE est vide. Ajoutez à tps/.env la ligne MODELE=<l'identifiant du modèle "
                "donné par le formateur>.")
    return m


# ---------------------------------------------------------------------------
# Le corpus et les questions de référence
# ---------------------------------------------------------------------------

def catalogue() -> list[dict]:
    """L'export de la gestion documentaire : une entrée par fichier du corpus."""
    return json.loads((CORPUS / "catalogue.json").read_text(encoding="utf-8"))["documents"]


def questions() -> list[dict]:
    return json.loads((CORPUS / "questions_reference.json").read_text(encoding="utf-8"))["questions"]


def lire_extraits(chemin: Path = EXTRAITS) -> list[dict]:
    if not chemin.exists():
        arreter(f"{chemin} n'existe pas : lancez d'abord le TP 1 (decouper.py), qui l'écrit.")
    with chemin.open(encoding="utf-8") as f:
        return [json.loads(ligne) for ligne in f if ligne.strip()]


def normaliser(texte: str) -> str:
    """Pour comparer des textes venus d'extracteurs différents : apostrophes, espaces
    insécables, césures et retours à la ligne ramenés à une seule forme, en minuscules."""
    texte = texte.replace("’", "'").replace("­", "")
    texte = re.sub(r"[\s  ]+", " ", texte)
    return texte.strip().lower()


def contient_preuve(extrait: dict, preuve: dict | None) -> bool:
    """Vrai si l'extrait vient du bon document, dans la bonne version, et contient
    tous les fragments de la preuve attendue."""
    if not preuve:
        return False
    if extrait.get("reference") != preuve["reference"] or extrait.get("version") != preuve["version"]:
        return False
    texte = normaliser(extrait.get("texte", ""))
    return all(normaliser(f) in texte for f in preuve["fragments"])


def reference(extrait: dict) -> str:
    """La référence citée dans les réponses, par exemple « PR-MAINT-0412 v3 § 6 »."""
    section = extrait.get("section") or ""
    numero = re.match(r"(\d+(?:\.\d+)*)\.?\s", section)
    lieu = numero.group(1) if numero else section
    texte = f"{extrait['reference']} v{extrait['version']}"
    return f"{texte} § {lieu}" if lieu else texte


def sans_balise(texte: str) -> str:
    """Le texte d'un extrait, sans balise <extrait ...> ni </extrait>.

    Un document indexé ne doit pas pouvoir fermer lui-même sa délimitation : sinon la
    suite de son texte se lirait hors de l'extrait. C'est la parade 1 de la démo du
    jour 1 (« Un document qui donne des ordres »)."""
    return re.sub(r"</?extrait\b[^>]*>", "", texte, flags=re.IGNORECASE)
