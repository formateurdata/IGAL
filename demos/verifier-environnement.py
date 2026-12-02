"""Vérifie, la veille de la session, que les démos peuvent tourner en direct et en répétition.

  uv run verifier-environnement.py      vérification complète
  python3 verifier-environnement.py     vérifie seulement les plans B (sans dépendance)

Le script n'affiche jamais la clé. Il lit chez OpenRouter le crédit restant de la clé et
la liste des modèles : il ne consomme aucun token.
"""

from __future__ import annotations

import importlib
import json
import os
import socket
import sys
import urllib.request
from urllib.parse import urlsplit
from pathlib import Path

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI))

from commun import DONNEES, GRAS, NORMAL, OPENROUTER, avec_prefixe, charger_env  # noqa: E402

PLANS_B = {
    "j1/demo1-cout-document": ["tokenizers.json", "cout.json"],
    "j1/demo2-un-client-deux-modeles": ["flux.json", "structure.json", "reprise.json",
                                        "flux-comparaison.json", "structure-comparaison.json"],
    "j1/demo3-document-qui-donne-des-ordres": ["propre.json", "piege.json", "parade1.json",
                                               "parade2.json", "parade3.json"],
    "j2/demo2-a-grande-echelle": ["exact.json", "hnsw.json", "cout.json", "filtre.json"],
    "j2/demo3-orchestration-qui-casse": ["parallele.json", "echouer.json", "reessayer.json", "degrader.json",
                                         "boucle.json", "budget.json", "traces.json"],
    "j3/demo1-graphe-par-un-llm": ["extraire.json", "graphe.json", "doublons.json", "faits.json", "cout.json"],
    "j3/demo2-suivre-une-question": ["connexion.json", "jeton.json", "question.json", "retirer.json",
                                     "trace.json", "panne.json"],
    "j3/demo3-lot-de-nuit": ["fichiers.json", "cout.json", "q5.json"],
}

# Démo 1 du jour 2 : les textes extraits, fournis, qui servent aussi au TP 1
SORTIES_J2_DEMO1 = ["PR-MAINT-0412_pypdf.txt", "PR-MAINT-0412_docling.md", "NS-2026-14_pypdf.txt",
                    "NS-2026-14_docling.md", "extraction.json"]

FICHIERS = [
    "PR-MAINT-0412_disques-de-frein.md", "PR-MAINT-0412_disques-de-frein.pdf",
    "RI-2026-0871_rapport.md", "RI-2026-0871_rapport_piege.md", "RI-2026-0874_rapport.md",
    "gmao_ordres_de_travail.json", "flotte.json",
    "NS-2026-14_capteurs-de-vitesse.md", "NS-2026-14_capteurs-de-vitesse_numerise.pdf",
]

bilan = {"ok": 0, "a_faire": 0}


def ligne(ok: bool, texte: str) -> None:
    bilan["ok" if ok else "a_faire"] += 1
    print(f"  [{'ok' if ok else 'A FAIRE'}] {texte}")


def info(texte: str) -> None:
    """Une indication qui n'entre pas dans le bilan (élément facultatif)."""
    print(f"  [info] {texte}")


def section(texte: str) -> None:
    print(f"\n{GRAS}{texte}{NORMAL}")


PAQUETS = ["openai", "pydantic", "tiktoken", "httpx", "langchain", "langgraph", "chromadb"]


def mode_direct_possible() -> bool:
    if sys.version_info < (3, 12):
        return False
    try:
        for nom in PAQUETS:
            importlib.import_module(nom)
    except ImportError:
        return False
    return True


def verifier_paquets() -> None:
    section("Python et paquets (mode direct)")
    ligne(True, f"Python {sys.version.split()[0]}")
    for nom in PAQUETS:
        ligne(True, f"{nom} {getattr(importlib.import_module(nom), '__version__', '')}")


def verifier_configuration() -> None:
    section("Configuration (demos/.env)")
    ligne((ICI / ".env").exists(), "demos/.env présent (sinon : le créer sur le modèle de demos/README.md)")
    openrouter, openai = bool(os.environ.get("OPENROUTER_API_KEY")), bool(os.environ.get("OPENAI_API_KEY"))
    ligne(openrouter or openai, "une clé : OPENROUTER_API_KEY, ou en secours OPENAI_API_KEY")
    if openrouter and openai:
        info("OPENAI_API_KEY renseignée : secours, sert seulement si OPENROUTER_API_KEY est vide")
    elif openai:
        info("mode secours, OpenAI en direct : modèles d'OpenAI seulement ; pas de MODELE_COMPARAISON "
             "(jour 1, démo 2) ni d'API Batch d'OpenRouter (jour 3, démo 3)")
    ligne(bool(os.environ.get("MODELE")), f"MODELE = {os.environ.get('MODELE', '')}")
    ligne(bool(os.environ.get("MODELE_COMPARAISON")),
          f"MODELE_COMPARAISON = {os.environ.get('MODELE_COMPARAISON', '')} (jour 1, démo 2)")
    for nom in ["PRIX_ENTREE", "PRIX_SORTIE"]:
        if os.environ.get(nom):
            info(f"{nom} = {os.environ[nom]} : remplace le prix publié par OpenRouter")


def lire_openrouter(chemin: str, cle: str | None = None):
    entetes = {"Authorization": f"Bearer {cle}"} if cle else {}
    with urllib.request.urlopen(urllib.request.Request(f"{OPENROUTER}{chemin}", headers=entetes), timeout=10) as r:
        return json.load(r)["data"]


def verifier_openrouter() -> None:
    section("OpenRouter")
    cle = os.environ.get("OPENROUTER_API_KEY", "")
    if not cle:
        if os.environ.get("OPENAI_API_KEY"):
            info("mode secours OpenAI : vérification d'OpenRouter sautée")
        else:
            ligne(False, "pas de clé : vérification sautée")
        return
    try:
        fiche = lire_openrouter("/key", cle)
        reste = fiche.get("limit_remaining")
        ligne(True, "la clé fonctionne" + (f" ; plafond restant sur cette clé : {reste:.2f} $ (pas le solde du compte)"
                                           if reste is not None else " ; pas de plafond fixé sur cette clé"))
    except OSError as exc:
        ligne(False, f"la clé est refusée ou OpenRouter injoignable : {str(exc)[:120]}")
        return
    try:
        modeles = {m["id"]: m for m in lire_openrouter("/models")}
    except OSError as exc:
        ligne(False, f"liste des modèles illisible : {str(exc)[:120]}")
        return
    for variable in ["MODELE", "MODELE_COMPARAISON"]:
        nom = avec_prefixe(os.environ.get(variable, ""))
        if not nom:
            continue
        m = modeles.get(nom)
        if m is None:
            ligne(False, f"{variable} : {nom} absent de la liste d'OpenRouter")
            continue
        p = m.get("pricing", {})
        points = m.get("endpoints")
        ligne(points is None or "/api/v1/responses" in points,
              f"{variable} : {nom} existe ; {float(p.get('prompt', 0)) * 1e6:.3g} $ en entrée, "
              f"{float(p.get('completion', 0)) * 1e6:.3g} $ en sortie par million de tokens")
        if points is None:
            info(f"{variable} : le catalogue ne dit pas si l'API Responses est servie ; le vérifier à la répétition")
    lot = modeles.get(avec_prefixe(os.environ.get("MODELE", "")) + ":batch")
    ligne(lot is not None, "variante :batch du modèle principal disponible (jour 3, démo 3)")
    plongement = avec_prefixe(os.environ.get("EMBEDDINGS", "text-embedding-3-small"))
    try:
        ligne(plongement in {m["id"] for m in lire_openrouter("/embeddings/models")},
              f"modèle d'embeddings {plongement} disponible")
    except OSError:
        ligne(False, "liste des modèles d'embeddings illisible")


def verifier_tiktoken() -> None:
    section("Tokenizers (démo 1, hors ligne)")
    os.environ.setdefault("TIKTOKEN_CACHE_DIR", str(ICI / "j1/demo1-cout-document/cache-tiktoken"))
    import tiktoken
    for nom in ["gpt2", "cl100k_base", "o200k_base"]:
        try:
            tiktoken.get_encoding(nom)
            ligne(True, f"{nom} disponible")
        except Exception as exc:  # pas de cache et pas de réseau
            ligne(False, f"{nom} : {exc}")


def verifier_postgres() -> None:
    section("Postgres et pgvector (jour 2, démo 2)")
    url = urlsplit(os.environ.get("PG_URL", "postgresql://igal:igal@localhost:5432/igal"))
    hote, port = url.hostname or "localhost", url.port or 5432
    try:
        with socket.create_connection((hote, port), timeout=2):
            ligne(True, f"Postgres joignable sur {hote}:{port} (PG_URL)")
    except OSError:
        ligne(False, "Postgres injoignable : lancer Docker Desktop, puis `docker compose up -d` dans demos/")
    mesures = ICI / "j2/demo2-a-grande-echelle/preparation/mesures.json"
    ligne(mesures.exists(), "préparation faite (uv run echelle.py preparer --live)")


def neo4j(statement: str, port: int = 7474):
    """Une requête Cypher par l'API HTTP de Neo4j (sans pilote) ; None si la base ne répond pas."""
    import base64
    mot_de_passe = os.environ.get("NEO4J_MOT_DE_PASSE", "igal-demo")
    requete = urllib.request.Request(
        f"http://localhost:{port}/db/neo4j/query/v2", data=json.dumps({"statement": statement}).encode(),
        headers={"Content-Type": "application/json",
                 "Authorization": "Basic " + base64.b64encode(f"neo4j:{mot_de_passe}".encode()).decode()})
    try:
        with urllib.request.urlopen(requete, timeout=5) as r:
            return json.load(r)["data"]["values"]
    except OSError:
        return None


def verifier_j3() -> None:
    section("Jour 3 : services Docker (docker compose --profile j3 up -d)")
    for nom, port in [("Postgres (GMAO)", 5432), ("Neo4j, graphe du SI", 7687),
                      ("Keycloak", 8080), ("Jaeger, interface", 16686), ("Jaeger, réception OTLP", 4318)]:
        try:
            with socket.create_connection(("localhost", port), timeout=2):
                ligne(True, f"{nom} joignable sur localhost:{port}")
        except OSError:
            ligne(False, f"{nom} injoignable sur localhost:{port}")
    try:
        with socket.create_connection(("localhost", 7688), timeout=2):
            info("Neo4j du graphe extrait allumé (démo 1) : l'éteindre après la démo, docker compose stop neo4j-llm")
    except OSError:
        info("Neo4j du graphe extrait éteint : l'allumer juste avant la démo 1, docker compose up -d neo4j-llm")
    try:
        with urllib.request.urlopen("http://localhost:8080/realms/atelier", timeout=5):
            ligne(True, "Keycloak : domaine « atelier » importé")
    except OSError:
        ligne(False, "Keycloak : domaine « atelier » absent (le conteneur l'importe au démarrage)")
    section("Jour 3 : préparation de la veille")
    valeurs = neo4j("MATCH (e:Extrait) RETURN count(e), count(e.embedding)")
    if valeurs is None:
        ligne(False, "graphe du SI : Neo4j ne répond pas sur http://localhost:7474")
    else:
        extraits, vecteurs = valeurs[0]
        ligne(extraits == 117 and vecteurs == 117,
              f"graphe du SI : {extraits} extraits, {vecteurs} vecteurs (démo 2 : uv run preparer.py)")
    rames = neo4j("MATCH (r:Rame) RETURN count(r)")
    ligne(bool(rames) and rames[0][0] == 18, "GMAO chargée dans le graphe : 18 rames (uv run j3/charger_gmao.py, puis preparer.py)")
    lot = ICI / "j3/demo3-lot-de-nuit/lot"
    ligne((lot / "requetes.jsonl").exists(), "lot de nuit envoyé (démo 3 : uv run lot_de_nuit.py envoyer)")
    ligne((lot / "reponses.jsonl").exists(), "lot de nuit rapatrié (démo 3 : uv run lot_de_nuit.py etat)")


def enregistrement(chemin: Path) -> tuple[bool, str]:
    """Un plan B utilisable : présent, du JSON lisible, avec un résultat et sa date."""
    if not chemin.exists():
        return False, "absent"
    try:
        contenu = json.loads(chemin.read_text(encoding="utf-8"))
    except ValueError:
        return False, "JSON illisible : refaire l'enregistrement"
    if not isinstance(contenu, dict) or "resultat" not in contenu:
        return False, "sans résultat : refaire l'enregistrement"
    origine = f", {contenu['modele']}" if contenu.get("modele") else ""
    return True, f"enregistré le {str(contenu.get('enregistre_le', '?'))[:16]}{origine}"


def verifier_plans_b() -> None:
    section("Documents de l'exploitant")
    for nom in FICHIERS:
        ligne((DONNEES / nom).exists(), nom)
    section("Plans B (enregistrements de votre répétition)")
    for dossier, fichiers in PLANS_B.items():
        for nom in fichiers:
            ok, etat = enregistrement(ICI / dossier / "enregistrements" / nom)
            ligne(ok, f"{dossier}/enregistrements/{nom} : {etat}")
    for nom in SORTIES_J2_DEMO1:
        ligne((ICI / "j2/demo1-extraire-un-pdf/sorties" / nom).exists(), f"j2/demo1-extraire-un-pdf/sorties/{nom}")


def main() -> None:
    charger_env()
    if mode_direct_possible():
        verifier_paquets()
        verifier_configuration()
        verifier_openrouter()
        verifier_tiktoken()
        verifier_postgres()
        verifier_j3()
    else:
        section("Mode répétition seulement")
        print("  Python 3.12 et les paquets du mode direct ne sont pas disponibles ici :")
        print("  seuls les documents et les plans B sont vérifiés. Pour tout vérifier :")
        print("  uv run verifier-environnement.py")
    verifier_plans_b()
    print(f"\n{GRAS}Bilan : {bilan['ok']} points prêts, {bilan['a_faire']} à faire.{NORMAL}")


if __name__ == "__main__":
    main()
