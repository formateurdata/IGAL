"""TP 3 du jour 3 : mesurer la latence et le coût du RAG, puis les réduire.

    uv run python banc.py banc --concurrence 1        puis 4, puis 8 ; --cache pour le cache de réponses
    uv run python banc.py bilan                       le tableau de toutes les mesures
    uv run python banc.py prefixe [--date-en-tete]    le cache de préfixe du fournisseur
    uv run python banc.py cache                       le cache de réponses, avec les deux profils

Complétez les trois blocs marqués « À compléter », dans l'ordre. Le reste est fourni.
Le RAG mesuré est celui du jour 2 : la collection ChromaDB, 5 extraits, le prompt de S19,
suivi du guide de rédaction (guide_redaction.md). La recherche est faite avant le banc :
on mesure l'appel au modèle de réponse.

Les mesures vont dans mesures/ (un fichier JSONL par passage), le cache de réponses dans
cache.sqlite. Les prix se lisent dans tps/.env (voir l'énoncé).
"""

import argparse
import asyncio
import hashlib
import json
import math
import sqlite3
import sys
import time
from datetime import datetime
from pathlib import Path

TP = Path(__file__).resolve().parent
if TP.name == "formateur":
    TP = TP.parent
sys.path.insert(0, str(TP.parent))
import outils_j2 as j2  # noqa: E402
import outils_j3 as o  # noqa: E402

MESURES = TP / "mesures"
CACHE = TP / "cache.sqlite"
VERSION_INDEX = "j2-corpus-117 text-embedding-3-small"
VERSION_PROMPT = "j2-S19 + guide de rédaction v1"

# Les consignes fixes en tête : le prompt du jour 2, puis le guide de rédaction (plus de
# 1 024 tokens à eux deux). Les extraits et la question viennent après, dans l'entrée.
CONSIGNES = o.PROMPT + "\n\n" + (TP / "guide_redaction.md").read_text(encoding="utf-8")


def consignes(date_en_tete=False):
    if date_en_tete:
        return f"Nous sommes le {datetime.now():%d/%m/%Y, %H:%M:%S}.\n" + CONSIGNES
    return CONSIGNES


def entree(question, extraits):
    blocs = [
        f'<extrait ref="{o.reference(e)}">\n{e["texte"]}\n</extrait>' for e in extraits
    ]
    return "\n\n".join(blocs) + f"\n\nQuestion : {question}"


def questions():
    return json.loads((TP / "questions_banc.json").read_text(encoding="utf-8"))[
        "questions"
    ]


def preparer(liste):
    """La recherche du jour 2 pour chaque question, faite une fois, avant le banc."""
    return {
        q["id"]: entree(
            q["question"],
            o.chercher_vecteurs(q["question"], o.PROFILS[q["profil"]], k=5),
        )
        for q in liste
    }


# ---------------------------------------------------------------------------
# Bloc 1 · À compléter : un appel en flux, mesuré
# ---------------------------------------------------------------------------


async def appeler(client, texte, instructions):
    """Envoie un appel en flux au modèle de réponse et le mesure.

    flux = await client.responses.create(model=o.modele(), instructions=instructions,
                                         input=texte, stream=True)
    async for evenement in flux:   les événements arrivent un à un ; evenement.type vaut :
      - "response.output_text.delta" : un morceau du texte, dans evenement.delta ;
      - "response.completed" : la fin ; evenement.response.usage donne input_tokens,
        output_tokens, et input_tokens_details.cached_tokens (les tokens servis par le cache
        de préfixe ; input_tokens_details peut manquer : comptez alors 0).

    Mesurez avec time.perf_counter() : le temps au premier morceau de texte (ttft), et la
    durée jusqu'à la fin. Une erreur 429 lève openai.RateLimitError : ne la laissez pas
    remonter, notez-la. Une autre erreur de l'API (openai.APIError) : notez son nom.

    Renvoie {"ttft": secondes ou None, "duree": secondes, "entree": tokens, "sortie": tokens,
             "en_cache": tokens, "erreur": None, "429" ou le nom de l'erreur, "texte": la réponse}."""
    import openai

    mesure = {
        "ttft": None,
        "duree": None,
        "entree": 0,
        "sortie": 0,
        "en_cache": 0,
        "erreur": None,
        "texte": "",
    }
    morceaux = []
    debut = time.perf_counter()
    try:
        flux = await client.responses.create(
            model=o.modele(), instructions=instructions, input=texte, stream=True
        )
        async for evenement in flux:
            if evenement.type == "response.output_text.delta":
                if mesure["ttft"] is None:
                    mesure["ttft"] = time.perf_counter() - debut
                morceaux.append(evenement.delta)
            elif evenement.type == "response.completed":
                u = evenement.response.usage
                details = getattr(u, "input_tokens_details", None)
                mesure.update(
                    entree=u.input_tokens,
                    sortie=u.output_tokens,
                    en_cache=getattr(details, "cached_tokens", 0) or 0,
                )
    except openai.RateLimitError:
        mesure["erreur"] = "429"
    except openai.APIError as e:
        mesure["erreur"] = type(e).__name__
    mesure["duree"] = time.perf_counter() - debut
    mesure["texte"] = "".join(morceaux)
    return mesure


# ---------------------------------------------------------------------------
# Bloc 2 · À compléter : le percentile et le coût
# ---------------------------------------------------------------------------


def percentile(valeurs, p):
    """Le percentile p (de 0 à 100) d'une liste de nombres, par la méthode du rang le plus
    proche : trier, puis prendre la valeur de rang ceil(p / 100 × n), les rangs comptés à
    partir de 1 (math.ceil). None si la liste est vide.
    Exemple : percentile([3, 1, 2, 5, 4], 50) vaut 3 ; percentile(de 1 à 20, 95) vaut 19."""
    if not valeurs:
        return None
    tries = sorted(valeurs)
    return tries[max(1, math.ceil(p / 100 * len(tries))) - 1]


def cout(mesure, prix):
    """Le coût d'un appel, en dollars. Les prix sont en dollars par million de tokens :
    prix["entree"], prix["entree_cache"] (les tokens d'entrée servis par le cache de préfixe)
    et prix["sortie"]. Les tokens d'entrée hors cache valent mesure["entree"] - mesure["en_cache"]."""
    hors_cache = mesure["entree"] - mesure["en_cache"]
    return (
        hors_cache * prix["entree"]
        + mesure["en_cache"] * prix["entree_cache"]
        + mesure["sortie"] * prix["sortie"]
    ) / 1e6


# ---------------------------------------------------------------------------
# Bloc 3 · À compléter : la clé du cache de réponses
# ---------------------------------------------------------------------------


def cle_cache(question, habilitations):
    """La clé du cache de réponses (S27) : l'empreinte SHA-256 d'un texte qui réunit
    - la question normalisée : j2.normaliser(question) (minuscules, espaces ramenés à un seul),
      sans la ponctuation ni les espaces de fin (« ? », « . », « ! ») ;
    - les habilitations, triées et jointes par des virgules : l'ordre ne doit rien changer ;
    - VERSION_INDEX et VERSION_PROMPT.
    Joignez ces morceaux par des retours à la ligne, puis :
    hashlib.sha256(texte.encode("utf-8")).hexdigest()"""
    question = j2.normaliser(question).rstrip(" ?.!")
    morceaux = [
        question,
        ",".join(sorted(habilitations)),
        VERSION_INDEX,
        VERSION_PROMPT,
    ]
    return hashlib.sha256("\n".join(morceaux).encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# Fourni : le cache de réponses, dans SQLite
# ---------------------------------------------------------------------------


def base_cache():
    base = sqlite3.connect(CACHE)
    base.execute("""CREATE TABLE IF NOT EXISTS reponses (
        cle TEXT PRIMARY KEY, question TEXT, profil TEXT, reponse TEXT, cree_le TEXT)""")
    return base


def lire_cache(cle):
    with base_cache() as base:
        ligne = base.execute(
            "SELECT reponse, profil FROM reponses WHERE cle = ?", (cle,)
        ).fetchone()
    return ligne


def ecrire_cache(cle, question, profil, reponse):
    with base_cache() as base:
        base.execute(
            "INSERT OR REPLACE INTO reponses VALUES (?, ?, ?, ?, ?)",
            (
                cle,
                question,
                profil,
                reponse,
                datetime.now().isoformat(timespec="seconds"),
            ),
        )


def vider_cache():
    with base_cache() as base:
        base.execute("DELETE FROM reponses")


# ---------------------------------------------------------------------------
# Fourni : le banc, le bilan, le préfixe, le scénario du cache
# ---------------------------------------------------------------------------


async def lancer(liste, textes, concurrence, instructions, avec_cache):
    """Pose toutes les questions, au plus `concurrence` à la fois (asyncio.Semaphore)."""
    client = o.client_async()
    semaphore = asyncio.Semaphore(concurrence)

    async def une(q):
        async with semaphore:
            cle = (
                cle_cache(q["question"], o.PROFILS[q["profil"]]) if avec_cache else None
            )
            if cle and lire_cache(cle):
                return {
                    "id": q["id"],
                    "ttft": 0.0,
                    "duree": 0.0,
                    "entree": 0,
                    "sortie": 0,
                    "en_cache": 0,
                    "erreur": None,
                    "servi_par_le_cache": True,
                }
            m = await appeler(client, textes[q["id"]], instructions)
            if cle and not m["erreur"]:
                ecrire_cache(cle, q["question"], q["profil"], m["texte"])
            texte = m.pop("texte")
            return {
                "id": q["id"],
                **m,
                "caracteres": len(texte),
                "servi_par_le_cache": False,
            }

    debut = time.perf_counter()
    mesures = await asyncio.gather(*(une(q) for q in liste))
    total = time.perf_counter() - debut
    await client.close()
    return mesures, total


def resumer(mesures, total, prix):
    appels = [m for m in mesures if not m["servi_par_le_cache"]]
    reussis = [m for m in appels if not m["erreur"]]
    servis = [m for m in mesures if m["servi_par_le_cache"]] + reussis
    entree = sum(m["entree"] for m in reussis)
    cout_moyen = sum(cout(m, prix) for m in reussis) / len(servis) if servis else None
    return {
        "questions": len(mesures),
        "erreurs_429": sum(m["erreur"] == "429" for m in appels),
        "autres_erreurs": sum(
            bool(m["erreur"]) and m["erreur"] != "429" for m in appels
        ),
        "ttft_p50": percentile(
            [m["ttft"] for m in reussis if m["ttft"] is not None], 50
        ),
        "ttft_p95": percentile(
            [m["ttft"] for m in reussis if m["ttft"] is not None], 95
        ),
        "duree_p50": percentile([m["duree"] for m in reussis], 50),
        "duree_p95": percentile([m["duree"] for m in reussis], 95),
        "debit": len(servis) / total if total else None,
        "cout_par_question": cout_moyen,
        "budget_10000": cout_moyen * 10_000 if cout_moyen is not None else None,
        "part_tokens_en_cache": sum(m["en_cache"] for m in reussis) / entree
        if entree
        else 0,
        "part_servie_par_le_cache": sum(m["servi_par_le_cache"] for m in mesures)
        / len(mesures),
        "tokens_entree_moyen": entree / len(reussis) if reussis else None,
    }


def nombre(x, chiffres=2):
    return "-" if x is None else f"{x:.{chiffres}f}".replace(".", ",")


def afficher(nom, r):
    print(
        f"{nom:16} {r['questions']:3} {r['erreurs_429']:4} {nombre(r['ttft_p50']):>6} {nombre(r['ttft_p95']):>6} "
        f"{nombre(r['duree_p50']):>6} {nombre(r['duree_p95']):>6} {nombre(r['debit']):>7} "
        f"{nombre(r['cout_par_question'] and r['cout_par_question'] * 1000, 3):>8} "
        f"{nombre(r['budget_10000']):>8} {r['part_tokens_en_cache']:>6.0%} {r['part_servie_par_le_cache']:>6.0%}"
    )


ENTETE = (
    f"{'passage':16} {'qu.':>3} {'429':>4} {'ttft':>6} {'p95':>6} {'durée':>6} {'p95':>6} {'q/s':>7} "
    f"{'m$/qu.':>8} {'$/10k':>8} {'cache':>6} {'servi':>6}\n"
    f"{'':16} {'':3} {'':4} {'p50':>6} {'':>6} {'p50':>6} {'':>6} {'':>7} {'':>8} {'':>8} {'préf.':>6} "
    f"{'cache':>6}"
)


def cmd_banc(args):
    prix = o.prix()
    liste = questions()
    print(f"Recherche des extraits pour {len(liste)} questions...")
    textes = preparer(liste)
    if args.cache:
        vider_cache()
    print(
        f"Banc : concurrence {args.concurrence}, modèle {o.modele()} ({o.config()['fournisseur']})"
        f"{', cache de réponses' if args.cache else ''}."
    )
    mesures, total = asyncio.run(
        lancer(liste, textes, args.concurrence, consignes(), args.cache)
    )
    MESURES.mkdir(exist_ok=True)
    nom = f"banc-c{args.concurrence}{'-cache' if args.cache else ''}"
    horodatage = datetime.now().isoformat(timespec="seconds")
    with (MESURES / f"{nom}.jsonl").open("w", encoding="utf-8") as f:
        for m in mesures:
            f.write(
                json.dumps(
                    {
                        **m,
                        "concurrence": args.concurrence,
                        "modele": o.modele(),
                        "horodatage": horodatage,
                        "duree_totale": total,
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )
    print(
        f"{len(mesures)} mesures écrites dans mesures/{nom}.jsonl, en {nombre(total, 1)} s.\n"
    )
    print(ENTETE)
    afficher(nom, resumer(mesures, total, prix))
    print(
        f"\nPrix par million de tokens ({prix['source'] or 'S25'}) : {prix['entree']:g} $ en entrée,"
        f" {prix['entree_cache']:g} $ servis par le cache, {prix['sortie']:g} $ en sortie."
    )
    if prix["fictifs"]:
        print(
            f"Prix fictifs de S25 pour {', '.join(prix['fictifs'])} : OpenRouter injoignable, renseignez-les"
            " dans tps/.env."
        )


def cmd_bilan(args):
    prix = o.prix()
    fichiers = sorted(MESURES.glob("banc-*.jsonl"), key=lambda f: (len(f.stem), f.stem))
    if not fichiers:
        o.arreter(
            "aucune mesure : lancez d'abord « uv run python banc.py banc --concurrence 1 »."
        )
    print(ENTETE)
    for f in fichiers:
        mesures = [
            json.loads(ligne)
            for ligne in f.read_text(encoding="utf-8").splitlines()
            if ligne.strip()
        ]
        afficher(f.stem, resumer(mesures, mesures[0]["duree_totale"], prix))
    print(
        "\nttft et durée en secondes ; m$/qu. : millièmes de dollar par question ; "
        "$/10k : budget pour 10 000 questions par mois."
    )
    print(
        f"Prix par million de tokens ({prix['source'] or 'S25'}) : {prix['entree']:g} $ en entrée,"
        f" {prix['entree_cache']:g} $ servis par le cache, {prix['sortie']:g} $ en sortie."
    )
    if prix["fictifs"]:
        print(
            f"Prix fictifs de S25 pour {', '.join(prix['fictifs'])} : OpenRouter injoignable, renseignez-les"
            " dans tps/.env."
        )


def cmd_prefixe(args):
    liste = questions()[:6]
    textes = preparer(liste)

    async def suite():
        client = o.client_async()
        lignes = []
        for q in liste:
            m = await appeler(client, textes[q["id"]], consignes(args.date_en_tete))
            lignes.append((q["id"], m))
        await client.close()
        return lignes

    precision = ", précédées de la date et de l'heure" if args.date_en_tete else ""
    print(f"Six appels l'un après l'autre, consignes fixes en tête{precision}.\n")
    print(f"{'question':9} {'entrée':>7} {'en cache':>9} {'ttft':>6}")
    for nom, m in asyncio.run(suite()):
        if m["erreur"]:
            print(f"{nom:9} erreur {m['erreur']}")
        else:
            print(f"{nom:9} {m['entree']:7} {m['en_cache']:9} {nombre(m['ttft']):>6}")


def repondre_avec_cache(question, profil):
    """Renvoie (réponse, servie par le cache ?, profil de celui pour qui elle a été calculée)."""
    habilitations = o.PROFILS[profil]
    cle = cle_cache(question, habilitations)
    trouve = lire_cache(cle)
    if trouve:
        return trouve[0], True, trouve[1]
    extraits = o.chercher_vecteurs(question, habilitations, k=5)
    reponse = (
        o
        .client()
        .responses.create(
            model=o.modele(), instructions=consignes(), input=entree(question, extraits)
        )
        .output_text
    )
    ecrire_cache(cle, question, profil, reponse)
    return reponse, False, profil


def cmd_cache(args):
    question = next(q["question"] for q in questions() if q["id"] == "B08")
    vider_cache()
    print(
        f"Question : {question}\nLa note NS-2026-14, qui y répond, est réservée au profil sécurité.\n"
    )
    for profil in ("securite", "technicien"):
        reponse, servie, pour = repondre_avec_cache(question, profil)
        origine = (
            f"servie par le cache (calculée pour le profil {pour})"
            if servie
            else "calculée"
        )
        print(
            f"--- Profil {profil} : réponse {origine} ; cite NS-2026-14 : "
            f"{'OUI' if 'NS-2026-14' in reponse else 'non'}"
        )
        print(reponse.strip()[:600] + "\n")


def main():
    parseur = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sous = parseur.add_subparsers(dest="commande", required=True)
    p = sous.add_parser("banc")
    p.add_argument("--concurrence", type=int, default=1)
    p.add_argument(
        "--cache",
        action="store_true",
        help="servir les questions déjà posées par le cache de réponses",
    )
    sous.add_parser("bilan")
    p = sous.add_parser("prefixe")
    p.add_argument("--date-en-tete", action="store_true")
    sous.add_parser("cache")
    args = parseur.parse_args()
    {"banc": cmd_banc, "bilan": cmd_bilan, "prefixe": cmd_prefixe, "cache": cmd_cache}[
        args.commande
    ](args)


if __name__ == "__main__":
    main()
