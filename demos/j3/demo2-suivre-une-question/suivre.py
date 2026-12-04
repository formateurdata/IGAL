# /// script
# requires-python = ">=3.10"
# dependencies = [
#   "openai>=2.0", "pydantic>=2.9", "pyjwt[crypto]>=2.10", "httpx>=0.28",
#   "neo4j>=5.28", "psycopg[binary]>=3.2",
#   "opentelemetry-sdk>=1.30", "opentelemetry-exporter-otlp-proto-http>=1.30",
# ]
# ///
"""Démo 2 du jour 3 : suivre une question de bout en bout.

Étapes, dans l'ordre de la démo :
  connexion   les deux comptes se connectent à Keycloak par SSO (flux « device » :
              un lien et un code, la connexion se fait dans le navigateur)
  jeton       le jeton du technicien, décodé : ses habilitations
  question    la question de la rame 12, posée par chacun ; deux réponses
  retirer     l'habilitation sécurité retirée au chef d'équipe dans Keycloak ;
              la question avant, puis après le renouvellement du jeton
  trace       la trace de la dernière question, lue dans Jaeger
  panne       la GMAO arrêtée (docker compose stop postgres) : la question, puis sa trace
  retablir    rend l'habilitation sécurité au chef d'équipe (après la démo)

Modes :
  python3 suivre.py <étape>                       répétition : rejoue la sortie enregistrée
  uv run suivre.py <étape> --live                 direct
  uv run suivre.py <étape> --live --enregistrer   direct, et enregistre pour le plan B
  --qui technicien|chef                           pour jeton et question (par défaut : les deux)
  --mot-de-passe                                  connexion sans navigateur (répétition, essais)

Modèle : MODELE par OpenRouter (OPENROUTER_API_KEY dans demos/.env) ; l'API OpenAI en secours.
Services : `docker compose --profile j3 up -d` dans demos/, `uv run ../charger_gmao.py`,
puis `uv run preparer.py`. Les jetons sont gardés dans jetons.json, jamais affichés.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI.parents[1]))
sys.path.insert(0, str(ICI))
from commun import GRAS, NORMAL, Demo, ajouter_options, charger_env, erreur, titre  # noqa: E402

charger_env()  # avant les adresses ci-dessous, qui peuvent venir de demos/.env
KEYCLOAK = os.environ.get("KEYCLOAK_URL", "http://localhost:8080")
EMETTEUR = f"{KEYCLOAK}/realms/atelier"
CLIENT_ID = "assistant-maintenance"
JAEGER = os.environ.get("JAEGER_URL", "http://localhost:16686")
JETONS = ICI / "jetons.json"
DERNIERE_TRACE = ICI / "derniere-trace.txt"

COMPTES = {"technicien": "technicien.atelier2", "chef": "chef.equipe.atelier2"}
QUESTION = "La rame 12 peut-elle reprendre le service ?"


# ---------------------------------------------------------------------------
# Keycloak
# ---------------------------------------------------------------------------

def http():
    import httpx
    return httpx.Client(timeout=10)


def jeton_par_device(qui: str) -> dict:
    """Le flux « device » (RFC 8628) : l'utilisateur se connecte dans son navigateur."""
    with http() as h:
        r = h.post(f"{EMETTEUR}/protocol/openid-connect/auth/device", data={"client_id": CLIENT_ID})
        r.raise_for_status()
        d = r.json()
        print(f"{GRAS}{qui}{NORMAL} ({COMPTES[qui]}) : ouvrez {d['verification_uri_complete']}")
        if qui == "chef":
            print("  dans une fenêtre de navigation privée : la session SSO du premier compte y serait reprise")
        print(f"  code affiché : {d['user_code']} · en attente de la connexion…")
        attente, fin = d.get("interval", 5), time.time() + d["expires_in"]
        while time.time() < fin:
            time.sleep(attente)
            r = h.post(f"{EMETTEUR}/protocol/openid-connect/token", data={
                "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                "device_code": d["device_code"], "client_id": CLIENT_ID})
            if r.status_code == 200:
                return r.json()
            code = r.json().get("error")
            if code == "slow_down":
                attente += 5
            elif code != "authorization_pending":
                erreur(f"connexion refusée par Keycloak : {code}")
    erreur("le code a expiré : relancez la connexion.")


def jeton_par_mot_de_passe(qui: str) -> dict:
    """Sans navigateur, pour les répétitions : le mot de passe de démonstration."""
    with http() as h:
        r = h.post(f"{EMETTEUR}/protocol/openid-connect/token", data={
            "grant_type": "password", "client_id": CLIENT_ID, "username": COMPTES[qui],
            "password": os.environ.get("KEYCLOAK_MOT_DE_PASSE_COMPTES", "igal-demo"), "scope": "openid"})
        if r.status_code != 200:
            erreur(f"Keycloak refuse la connexion de {COMPTES[qui]} : {r.text[:200]}")
        return r.json()


def renouveler(qui: str) -> None:
    jetons = lire_jetons()
    with http() as h:
        r = h.post(f"{EMETTEUR}/protocol/openid-connect/token", data={
            "grant_type": "refresh_token", "client_id": CLIENT_ID,
            "refresh_token": jetons[qui]["refresh_token"]})
        if r.status_code != 200:
            erreur(f"renouvellement refusé : {r.json().get('error')}. Relancez : uv run suivre.py connexion --live")
    garder_jeton(qui, r.json())


def garder_jeton(qui: str, reponse: dict) -> None:
    jetons = lire_jetons() if JETONS.exists() else {}
    jetons[qui] = {"access_token": reponse["access_token"], "refresh_token": reponse.get("refresh_token"),
                   "obtenu_le": datetime.now().isoformat(timespec="seconds")}
    JETONS.write_text(json.dumps(jetons, indent=2), encoding="utf-8")
    JETONS.chmod(0o600)


def lire_jetons() -> dict:
    if not JETONS.exists():
        erreur("aucun jeton : lancez d'abord uv run suivre.py connexion --live")
    return json.loads(JETONS.read_text(encoding="utf-8"))


def contenu(jeton: str) -> dict:
    """La partie lisible du jeton (sans vérifier la signature : c'est le rôle de l'assistant)."""
    import base64
    morceau = jeton.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(morceau + "=" * (-len(morceau) % 4)))


def admin_roles(action: str) -> None:
    """Retire ou rend le rôle securite au chef d'équipe, par l'API d'administration."""
    with http() as h:
        r = h.post(f"{KEYCLOAK}/realms/master/protocol/openid-connect/token", data={
            "grant_type": "password", "client_id": "admin-cli", "username": "admin",
            "password": os.environ.get("KEYCLOAK_ADMIN_MOT_DE_PASSE", "igal-demo")})
        r.raise_for_status()
        entetes = {"Authorization": f"Bearer {r.json()['access_token']}"}
        base = f"{KEYCLOAK}/admin/realms/atelier"
        utilisateur = h.get(f"{base}/users", params={"username": COMPTES["chef"], "exact": "true"},
                            headers=entetes).json()[0]["id"]
        client = h.get(f"{base}/clients", params={"clientId": CLIENT_ID}, headers=entetes).json()[0]["id"]
        role = h.get(f"{base}/clients/{client}/roles/securite", headers=entetes).json()
        url = f"{base}/users/{utilisateur}/role-mappings/clients/{client}"
        r = h.request("DELETE" if action == "retirer" else "POST", url, json=[role], headers=entetes)
        r.raise_for_status()
        restants = [x["name"] for x in h.get(url, headers=entetes).json()]
    verbe = "retiré à" if action == "retirer" else "rendu à"
    print(f"Keycloak : rôle securite {verbe} {COMPTES['chef']} · rôles dans Keycloak : {sorted(restants)}")


# ---------------------------------------------------------------------------
# Jaeger
# ---------------------------------------------------------------------------

def afficher_trace(trace_id: str) -> None:
    """La cascade de la trace, telle que Jaeger l'a reçue."""
    donnees = None
    with http() as h:
        for _ in range(10):
            r = h.get(f"{JAEGER}/api/traces/{trace_id}")
            if r.status_code == 200 and r.json().get("data"):
                donnees = r.json()["data"][0]
                break
            time.sleep(0.5)
    if donnees is None:
        erreur(f"Jaeger ne connaît pas la trace {trace_id} : est-il lancé ? ({JAEGER})")
    spans = donnees["spans"]
    enfants, racine = {}, None
    for s in spans:
        parents = [r["spanID"] for r in s.get("references", []) if r["refType"] == "CHILD_OF"]
        if parents:
            enfants.setdefault(parents[0], []).append(s)
        else:
            racine = s
    debut, total = racine["startTime"], racine["duration"]
    largeur = 36

    def etiquettes(s):
        return {t["key"]: t["value"] for t in s.get("tags", [])}

    def liste(valeur):
        """Jaeger rend les attributs de type liste en texte JSON."""
        try:
            return ", ".join(json.loads(valeur)) if isinstance(valeur, str) and valeur.startswith("[") else valeur
        except ValueError:
            return valeur

    def ligne(s, profondeur):
        t = etiquettes(s)
        gauche = int((s["startTime"] - debut) / total * largeur)
        barre = max(1, round(s["duration"] / total * largeur))
        piste = (" " * gauche + "█" * barre).ljust(largeur)[:largeur]
        nom = ("  " * profondeur + s["operationName"])[:40].ljust(40)
        duree = f"{s['duration'] / 1e6:6.2f} s".replace(".", ",")
        notes = []
        if "gen_ai.usage.input_tokens" in t:
            notes.append(f"tokens {t['gen_ai.usage.input_tokens']} + {t.get('gen_ai.usage.output_tokens', 0)}")
        if "app.filtre.habilitations" in t:
            notes.append(f"filtre droits IN [{liste(t['app.filtre.habilitations'])}]")
        if t.get("otel.status_code") == "ERROR" or t.get("error") is True:
            notes.append(f"ERREUR : {t.get('otel.status_description', '')}")
        print(f"{nom} {piste} {duree}  {' · '.join(notes)}")
        for e in sorted(enfants.get(s["spanID"], []), key=lambda x: x["startTime"]):
            ligne(e, profondeur + 1)

    t = etiquettes(racine)
    print(f"Trace {trace_id} · user.id {t.get('user.id', '?')} · habilitations {liste(t.get('app.habilitations', '?'))}")
    print(f"{len(spans)} spans · {JAEGER}/trace/{trace_id}\n")
    ligne(racine, 0)


# ---------------------------------------------------------------------------
# Les étapes
# ---------------------------------------------------------------------------

def poser(demo, qui: str, question: str = QUESTION) -> dict:
    from assistant import Assistant
    titre(f"{qui} · {COMPTES[qui]} · « {question} »")
    if contenu(lire_jetons()[qui]["access_token"])["exp"] - time.time() < 30:
        # comme le ferait l'application : un jeton expiré est renouvelé avant la question
        renouveler(qui)
        print("Jeton expiré : renouvelé par l'application, habilitations relues dans Keycloak")
    assistant = Assistant(demo)
    try:
        resultat = assistant.repondre(lire_jetons()[qui]["access_token"], question)
    finally:
        assistant.fermer()
    DERNIERE_TRACE.write_text(resultat["trace_id"], encoding="utf-8")
    return resultat


def etape_connexion(demo, args):
    for qui in ("technicien", "chef"):
        reponse = jeton_par_mot_de_passe(qui) if args.mot_de_passe else jeton_par_device(qui)
        garder_jeton(qui, reponse)
        c = contenu(reponse["access_token"])
        print(f"  connecté : {c['preferred_username']} · habilitations {c.get('habilitations', [])}"
              f" · jeton valable {c['exp'] - c['iat']} s\n")


def etape_jeton(demo, args):
    for qui in ([args.qui] if args.qui else ["technicien"]):
        c = contenu(lire_jetons()[qui]["access_token"])
        titre(f"Le jeton de {COMPTES[qui]}, décodé (la signature n'est pas affichée)")
        garder = ["iss", "aud", "azp", "sub", "preferred_username", "habilitations", "iat", "exp"]
        print(json.dumps({k: c[k] for k in garder if k in c}, ensure_ascii=False, indent=2))
        print(f"\nhabilitations {c.get('habilitations', [])} → filtre Neo4j droits IN "
              f"{sorted({'maintenance': 'maintenance', 'securite': 'sécurité'}[r] for r in c.get('habilitations', []))}")


def etape_question(demo, args):
    for qui in ([args.qui] if args.qui else ["technicien", "chef"]):
        poser(demo, qui)


def etape_retirer(demo, args):
    renouveler("chef")  # un jeton neuf : il reste valable pendant toute l'étape
    titre("1. Le droit retiré dans Keycloak")
    admin_roles("retirer")
    print("\n2. La même question, avec le jeton en cours (encore valable)")
    poser(demo, "chef")
    titre("3. Le jeton renouvelé")
    renouveler("chef")
    c = contenu(lire_jetons()["chef"]["access_token"])
    print(f"Nouveau jeton : habilitations {c.get('habilitations', [])}")
    poser(demo, "chef")


def etape_trace(demo, args):
    if not DERNIERE_TRACE.exists():
        erreur("aucune trace : posez d'abord une question.")
    titre("La trace de la dernière question, lue dans Jaeger")
    afficher_trace(DERNIERE_TRACE.read_text(encoding="utf-8").strip())


def etape_panne(demo, args):
    import psycopg
    url = os.environ.get("GMAO_URL", "postgresql://assistant_lecture:lecture-seule@localhost:5432/igal")
    try:
        psycopg.connect(url, connect_timeout=2).close()
        erreur("la GMAO répond encore. Arrêtez-la d'abord, dans demos/ : docker compose stop postgres")
    except psycopg.OperationalError:
        pass
    print("La GMAO est arrêtée (docker compose stop postgres).")
    resultat = poser(demo, args.qui or "chef")
    titre("Sa trace, lue dans Jaeger")
    afficher_trace(resultat["trace_id"])


def etape_retablir(demo, args):
    admin_roles("rendre")
    if JETONS.exists() and "chef" in lire_jetons():
        renouveler("chef")
        print(f"Jeton du chef d'équipe renouvelé : habilitations "
              f"{contenu(lire_jetons()['chef']['access_token']).get('habilitations', [])}")
    print("Relancez la GMAO si besoin, dans demos/ : docker compose start postgres")


ETAPES = {"connexion": etape_connexion, "jeton": etape_jeton, "question": etape_question,
          "retirer": etape_retirer, "trace": etape_trace, "panne": etape_panne, "retablir": etape_retablir}


# ---------------------------------------------------------------------------
# Enregistrement et répétition : la sortie de l'étape, avec son rythme
# ---------------------------------------------------------------------------

def capturer(fonction) -> dict:
    debut, evenements = time.perf_counter(), []
    sortie = sys.stdout

    class Copie:
        def write(self, texte):
            if texte:
                evenements.append([round(time.perf_counter() - debut, 3), texte])
            return sortie.write(texte)

        def flush(self):
            sortie.flush()

        def isatty(self):
            return sortie.isatty()

    sys.stdout = Copie()
    try:
        fonction()
    finally:
        sys.stdout = sortie
    return {"evenements": evenements, "total": round(time.perf_counter() - debut, 3)}


def rejouer(resultat: dict) -> None:
    """Rejoue la sortie ; les attentes de plus d'une seconde (connexion, réseau) sont raccourcies."""
    precedent = 0.0
    for instant, texte in resultat["evenements"]:
        time.sleep(min(max(instant - precedent, 0), 1.0))
        precedent = instant
        print(texte, end="", flush=True)


def main() -> None:
    parseur = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parseur.add_argument("etape", choices=ETAPES)
    parseur.add_argument("--qui", choices=COMPTES)
    parseur.add_argument("--mot-de-passe", action="store_true")
    ajouter_options(parseur)
    args = parseur.parse_args()
    demo = Demo(__file__, args)
    if args.live and args.etape in ("question", "retirer", "panne"):
        demo.client()  # le bandeau du mode direct, avant la capture
    nom = args.etape + (f"-{args.qui}" if args.qui and args.etape in ("jeton", "question", "panne") else "")
    demo.executer(nom, lambda: capturer(lambda: ETAPES[args.etape](demo, args)), rejouer)


if __name__ == "__main__":
    main()
