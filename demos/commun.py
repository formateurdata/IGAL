"""Outils communs aux démonstrations de la formation Architecte IA générative.

Chaque démo a deux modes :

- direct (--live) : appelle réellement le modèle, par OpenRouter ;
- répétition (par défaut) : rejoue la sortie enregistrée lors de votre propre
  répétition, sans réseau ni clé. Un python3 nu suffit.

`--live --enregistrer` appelle le modèle et enregistre la sortie : c'est ce
qui constitue le plan B de chaque démo.

Ce module n'utilise que la bibliothèque standard. Les paquets openai, pydantic,
tiktoken et httpx ne sont importés qu'en mode direct, dans les scripts.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

DOSSIER_DEMOS = Path(__file__).resolve().parent
DONNEES = DOSSIER_DEMOS / "donnees"

_COULEUR = sys.stdout.isatty()
GRAS = "\033[1m" if _COULEUR else ""
NORMAL = "\033[0m" if _COULEUR else ""


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

def charger_env() -> None:
    """Lit demos/.env (lignes CLE=valeur) sans écraser les variables déjà définies."""
    fichier = DOSSIER_DEMOS / ".env"
    if not fichier.exists():
        return
    for ligne in fichier.read_text(encoding="utf-8").splitlines():
        ligne = ligne.strip()
        if not ligne or ligne.startswith("#") or "=" not in ligne:
            continue
        cle, valeur = ligne.split("=", 1)
        valeur = valeur.strip().strip('"').strip("'")
        if valeur:
            os.environ.setdefault(cle.strip(), valeur)


OPENROUTER = "https://openrouter.ai/api/v1"


def avec_prefixe(modele: str) -> str:
    """OpenRouter nomme les modèles « fournisseur/modèle » : sans fournisseur, c'est OpenAI."""
    return f"openai/{modele}" if modele and "/" not in modele else modele


def config_api(comparaison: bool = False) -> dict:
    """La clé, l'adresse et le modèle.

    Par défaut, OpenRouter : une seule clé pour les modèles de tous les fournisseurs, et une
    API compatible OpenAI. Le modèle principal est MODELE ; --comparaison prend
    MODELE_COMPARAISON (par exemple GLM ou DeepSeek). Le code ne change pas d'un modèle à
    l'autre : seul l'identifiant change.

    En secours, si OPENROUTER_API_KEY est vide : l'API OpenAI directe, avec OPENAI_API_KEY,
    pour les modèles d'OpenAI seulement.
    """
    variable = "MODELE_COMPARAISON" if comparaison else "MODELE"
    modele = os.environ.get(variable, "")
    cle_openrouter = os.environ.get("OPENROUTER_API_KEY", "")
    if cle_openrouter or not os.environ.get("OPENAI_API_KEY"):
        return {"base_url": OPENROUTER, "modele": avec_prefixe(modele), "cle": cle_openrouter,
                "fournisseur": "OpenRouter", "variable": variable}
    return {
        "base_url": None,  # l'URL par défaut du SDK : https://api.openai.com/v1
        "modele": modele.removeprefix("openai/"),
        "cle": os.environ["OPENAI_API_KEY"],
        "fournisseur": "OpenAI",
        "variable": variable,
    }


def modele_embeddings(config: dict) -> str:
    """EMBEDDINGS (text-embedding-3-small par défaut), nommé comme le fournisseur l'attend."""
    modele = os.environ.get("EMBEDDINGS", "text-embedding-3-small")
    return avec_prefixe(modele) if config["fournisseur"] == "OpenRouter" else modele.removeprefix("openai/")


def prix_openrouter(modele: str) -> dict:
    """Les prix publiés par OpenRouter pour ce modèle, en dollars par million de tokens.

    La liste des modèles est publique : aucune clé n'est envoyée. Renvoie {} sans réseau.
    """
    import urllib.request
    try:
        with urllib.request.urlopen(f"{OPENROUTER}/models", timeout=10) as r:
            modeles = json.load(r)["data"]
    except (OSError, ValueError, KeyError):
        return {}
    for m in modeles:
        if m["id"] == modele:
            p = m.get("pricing", {})
            return {cle: round(float(p[nom]) * 1e6, 6) for cle, nom in
                    [("entree", "prompt"), ("cache", "input_cache_read"), ("sortie", "completion")] if p.get(nom)}
    return {}


def tarifs(modele: str | None = None) -> dict:
    """Les tarifs du modèle, en dollars par million de tokens.

    PRIX_ENTREE et PRIX_SORTIE dans demos/.env l'emportent ; sinon, les prix publiés par
    OpenRouter pour le modèle principal (ou celui passé en argument).
    """
    def lire(nom):
        try:
            return float(os.environ.get(nom, "").replace(",", "."))
        except ValueError:
            return None
    fixes = {"entree": lire("PRIX_ENTREE"), "sortie": lire("PRIX_SORTIE")}
    if fixes["entree"] is not None and fixes["sortie"] is not None:
        return {**fixes, "source": "demos/.env"}
    publies = prix_openrouter(modele or avec_prefixe(os.environ.get("MODELE", "")))
    if publies:
        return {"entree": publies.get("entree"), "sortie": publies.get("sortie"),
                "cache": publies.get("cache"), "source": "OpenRouter"}
    return {**fixes, "source": None}


def erreur(message: str, code: int = 1) -> None:
    print(f"\n{GRAS}Arrêt :{NORMAL} {message}", file=sys.stderr)
    sys.exit(code)


HOTES_LOCAUX = {"localhost", "127.0.0.1", "::1"}


def cible_locale(cible: str, effacement: str) -> None:
    """Avant d'effacer : vérifie que la base visée tourne sur ce poste.

    `cible` est une URL (postgresql://..., bolt://...) ou un nom d'hôte. Une base distante
    (AuraDB, Neon, un serveur partagé) peut contenir autre chose que la démo : le script
    s'arrête, sauf si DEMOS_EFFACER_DISTANT=1 est défini, en connaissance de cause.
    """
    hote = (urlsplit(cible).hostname if "://" in cible else cible) or "localhost"
    if hote in HOTES_LOCAUX or hote.startswith("/") or os.environ.get("DEMOS_EFFACER_DISTANT") == "1":
        return
    erreur(f"{effacement} : la base visée est sur {hote}, pas sur ce poste.\n"
           "Vérifiez l'URL dans demos/.env. Pour effacer quand même : DEMOS_EFFACER_DISTANT=1")


# ---------------------------------------------------------------------------
# Modes direct et répétition
# ---------------------------------------------------------------------------

def ajouter_options(parseur: argparse.ArgumentParser, comparaison: bool = False) -> None:
    parseur.add_argument("--live", action="store_true",
                         help="appeler réellement le modèle (sinon : rejouer l'enregistrement)")
    parseur.add_argument("--enregistrer", action="store_true",
                         help="avec --live : enregistrer la sortie pour le plan B")
    if comparaison:
        parseur.add_argument("--comparaison", action="store_true",
                             help="le modèle de comparaison, MODELE_COMPARAISON (sinon : MODELE)")


class Demo:
    """Exécute une étape en direct, ou la rejoue depuis son enregistrement."""

    def __init__(self, fichier_script: str, args: argparse.Namespace):
        charger_env()
        self.live = args.live
        self.enregistrer = args.enregistrer
        self.comparaison = getattr(args, "comparaison", False)
        self.dossier = Path(fichier_script).resolve().parent / "enregistrements"
        self.config = config_api(self.comparaison)
        self.modele = self.config["modele"]
        self.appelle_un_modele = False
        if self.enregistrer and not self.live:
            erreur("--enregistrer s'utilise avec --live.")

    def client(self, **options):
        """Le client du paquet openai, pointé sur OpenRouter (ou, en secours, sur OpenAI)."""
        if not self.modele:
            erreur(f"aucun modèle configuré : renseignez {self.config['variable']} dans demos/.env.")
        if not self.config["cle"]:
            erreur("OPENROUTER_API_KEY est vide (et OPENAI_API_KEY aussi) : "
                   "créez demos/.env sur le modèle donné dans demos/README.md.")
        if self.config["fournisseur"] == "OpenAI" and "/" in self.modele:
            erreur(f"{self.modele} n'est servi que par OpenRouter : renseignez OPENROUTER_API_KEY.")
        if not self.appelle_un_modele:
            print(f"{GRAS}[direct · {self.modele} · via {self.config['fournisseur']}]{NORMAL}")
            self.appelle_un_modele = True
        from openai import OpenAI
        return OpenAI(base_url=self.config["base_url"], api_key=self.config["cle"], **options)

    def executer(self, nom: str, calcul, rejouer=None):
        """En direct : calcule (et enregistre si demandé). En répétition : relit et rejoue."""
        fichier = self.dossier / (f"{nom}-comparaison.json" if self.comparaison else f"{nom}.json")
        if self.live:
            resultat = calcul()
            if self.enregistrer:
                self.dossier.mkdir(exist_ok=True)
                contenu = {
                    "enregistre_le": datetime.now().strftime("%Y-%m-%d %H:%M"),
                    "fournisseur": self.config["fournisseur"] if self.appelle_un_modele else None,
                    "modele": self.modele if self.appelle_un_modele else None,
                    "resultat": resultat,
                }
                fichier.write_text(json.dumps(contenu, ensure_ascii=False, indent=2), encoding="utf-8")
                print(f"\n[enregistré pour le plan B : {fichier.relative_to(DOSSIER_DEMOS)}]")
            return resultat
        if not fichier.exists():
            erreur(
                f"pas d'enregistrement {fichier.relative_to(DOSSIER_DEMOS)}.\n"
                "Lancez d'abord une répétition : uv run <script> ... --live --enregistrer"
            , code=2)
        contenu = json.loads(fichier.read_text(encoding="utf-8"))
        origine = f" · {contenu['modele']} via {contenu['fournisseur']}" if contenu.get("modele") else ""
        print(f"{GRAS}[répétition · sortie enregistrée le {contenu['enregistre_le']}{origine}]{NORMAL}")
        resultat = contenu["resultat"]
        if rejouer:
            rejouer(resultat)
        return resultat


# ---------------------------------------------------------------------------
# Réponses en flux
# ---------------------------------------------------------------------------

def usage_en_dict(usage) -> dict:
    """Le décompte facturé, lu dans la réponse de l'API."""
    if usage is None:
        return {}
    sortie = getattr(usage, "output_tokens_details", None)
    entree = getattr(usage, "input_tokens_details", None)
    return {
        "entree": usage.input_tokens,
        "sortie": usage.output_tokens,
        "raisonnement": (getattr(sortie, "reasoning_tokens", 0) or 0) if sortie else 0,
        "cache": (getattr(entree, "cached_tokens", 0) or 0) if entree else 0,
        # OpenRouter ajoute le montant débité, en dollars ; l'API OpenAI directe ne le donne pas
        "facture": getattr(usage, "cost", None),
    }


def lire_flux(client, modele: str, **parametres) -> dict:
    """Affiche la réponse au fil de l'eau et mesure le temps au premier token."""
    debut = time.perf_counter()
    premier = None
    evenements = []
    with client.responses.stream(model=modele, **parametres) as flux:
        for evenement in flux:
            if evenement.type == "response.output_text.delta":
                instant = time.perf_counter() - debut
                if premier is None:
                    premier = instant
                evenements.append([round(instant, 3), evenement.delta])
                print(evenement.delta, end="", flush=True)
        finale = flux.get_final_response()
    total = time.perf_counter() - debut
    print()
    return {
        "premier_token": round(premier if premier is not None else total, 3),
        "total": round(total, 3),
        "usage": usage_en_dict(finale.usage),
        "evenements": evenements,
    }


def rejouer_flux(resultat: dict) -> None:
    """Rejoue une réponse enregistrée avec ses délais d'origine."""
    debut = time.perf_counter()
    for instant, texte in resultat["evenements"]:
        attente = instant - (time.perf_counter() - debut)
        if attente > 0:
            time.sleep(attente)
        print(texte, end="", flush=True)
    reste = resultat["total"] - (time.perf_counter() - debut)
    if reste > 0:
        time.sleep(reste)
    print()


# ---------------------------------------------------------------------------
# Affichage
# ---------------------------------------------------------------------------

def titre(texte: str) -> None:
    print(f"\n{GRAS}{texte}{NORMAL}")
    print("-" * min(len(texte), 78))


def tableau(entetes: list, lignes: list) -> None:
    """Affiche un tableau aligné ; les nombres sont alignés à droite."""
    cellules = [[str(c) for c in entetes]] + [[str(c) for c in ligne] for ligne in lignes]
    largeurs = [max(len(ligne[i]) for ligne in cellules) for i in range(len(entetes))]

    def formater(ligne, gras=False):
        morceaux = []
        for i, cellule in enumerate(ligne):
            nombre = cellule.replace(" ", "").replace(",", "").replace("%", "").replace("$", "").lstrip("+-").isdigit()
            morceaux.append(cellule.rjust(largeurs[i]) if nombre else cellule.ljust(largeurs[i]))
        texte = "  ".join(morceaux)
        return f"{GRAS}{texte}{NORMAL}" if gras else texte

    print(formater(cellules[0], gras=True))
    for ligne in cellules[1:]:
        print(formater(ligne))


def entier(n) -> str:
    """12345 -> '12 345'"""
    return f"{n:,}".replace(",", " ")


def dollars(montant, decimales: int = 4) -> str:
    if montant is None:
        return "tarif non renseigné"
    return f"{montant:.{decimales}f} $".replace(".", ",")


def extrait(texte: str, longueur: int = 160) -> str:
    texte = " ".join(texte.split())
    return texte if len(texte) <= longueur else texte[: longueur - 1] + "…"
