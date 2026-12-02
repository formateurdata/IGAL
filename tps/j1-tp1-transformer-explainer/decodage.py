"""TP 1 du jour 1 · Du score au token, en numpy.

Pour deux phrases, GPT-2 small a calculé un score (logit) pour chacun des 50 257 tokens
de son vocabulaire : les scores du token suivant. Ils sont rangés dans donnees/. Vous
écrivez ce que fait le site Transformer Explainer après le dernier bloc : les
probabilités, la température, le top-k, le top-p et le tirage au sort.

Complétez les quatre fonctions marquées « À compléter », puis lancez, depuis ce dossier :

    uv run python decodage.py

Le script vérifie vos fonctions et compare vos résultats aux relevés faits sur le site.
Lancez-le après chaque fonction : ce qui n'est pas encore écrit est signalé.
"""

import json
import sys
import warnings
from pathlib import Path

import numpy as np

DONNEES = Path(__file__).resolve().parent / "donnees"


# ------------------------------------------------------------------------- À compléter


def probabilites(logits, temperature):
    """Transforme les scores en probabilités : le softmax de logits / temperature.

    logits : tableau numpy de 50 257 scores.
    Renvoie un tableau de même taille, de valeurs positives, de somme 1.
    """
    # À compléter
    raise NotImplementedError


def top_k(probas, k):
    """Garde les k tokens les plus probables et met les autres à 0, puis renormalise
    pour que la somme fasse de nouveau 1."""
    # À compléter
    raise NotImplementedError


def top_p(probas, p):
    """Garde les tokens les plus probables, du premier jusqu'à celui qui fait atteindre
    ou dépasser p au total des probabilités (ce dernier est gardé). Met les autres à 0,
    puis renormalise."""
    # À compléter
    raise NotImplementedError


def tirer(probas, generateur):
    """Tire au sort l'identifiant d'un token, chacun avec sa probabilité.

    generateur : un générateur numpy, créé par np.random.default_rng(graine).
    Renvoie un entier entre 0 et 50 256.
    """
    # À compléter
    raise NotImplementedError


# ------------------------------------------------------------------------- Vérification
# Rien à modifier en dessous de cette ligne.

# Relevés faits sur le site le 25 novembre 2026, phrase « Data visualization empowers users to ».
SITE_TOP_K = [("visualize", 54.7), ("create", 20.9), ("see", 12.1), ("make", 6.3), ("easily", 6.1)]
SITE_TEMPERATURES = {0.2: ("97,6 %", "< 0,01 %"), 2: ("20,9 %", "6,0 %"), 10: ("11,7 %", "9,1 %")}
SITE_TOP_P = {0.5: "3 candidats : 62,4 / 23,8 / 13,8 %", 0.9: "une vingtaine, 38,9 % en tête"}
GRAINE = 2026


def charger():
    donnees = np.load(DONNEES / "gpt2_logits.npz")
    vocabulaire = json.loads((DONNEES / "gpt2_vocab.json").read_text(encoding="utf-8"))
    return dict(zip(donnees["phrases"].tolist(), donnees["logits"])), vocabulaire


def nombre(x):
    return f"{x:g}".replace(".", ",")


def pc(x, decimales=1):
    return f"{100 * x:.{decimales}f}".replace(".", ",") + " %"


def titre(texte):
    print()
    print(texte)
    print("-" * len(texte))


def essayer(nom, calcul):
    """Lance un calcul. Renvoie None, avec un message, si la fonction n'est pas écrite ou
    si elle échoue."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            return calcul()
    except NotImplementedError:
        print(f"  [à compléter] la fonction {nom} n'est pas encore écrite.")
    except Exception as erreur:  # le message aide à corriger : on l'affiche
        print(f"  [erreur] {nom} : {type(erreur).__name__} : {erreur}")
    return None


def probas_valides(q, nom):
    if q is None:
        return False
    q = np.asarray(q)
    if q.shape != (50257,):
        print(f"  [erreur] {nom} renvoie un tableau de forme {q.shape}, au lieu de (50257,).")
        return False
    if np.isnan(q).any():
        print(f"  [erreur] {nom} renvoie des nan. Voir « Le softmax stable », dans Pour aller plus loin.")
        return False
    if (q < 0).any() or abs(q.sum() - 1) > 1e-4:
        print(f"  [erreur] {nom} : la somme vaut {q.sum():.6f}, au lieu de 1.")
        return False
    return True


def verifier(module):
    logits_par_phrase, vocab = charger()
    nom_token = lambda i: vocab[i].strip() or repr(vocab[i])
    z = logits_par_phrase["Data visualization empowers users to"]
    print("GPT-2 small, « Data visualization empowers users to »")
    print(f"{z.size:,} scores, de {nombre(round(float(z.min()), 1))} à {nombre(round(float(z.max()), 1))}, en {z.dtype}".replace(",", " ", 1))

    titre("1. Probabilités")
    toutes_valides = True
    for t in (1.0, 0.8, 0.2, 2.0, 10.0):
        q = essayer("probabilites", lambda: module.probabilites(z, t))
        if q is None:
            return
        ok = probas_valides(q, f"probabilites(logits, {t})")
        toutes_valides &= ok
        if ok:
            i = int(np.argmax(q))
            print(f"  température {nombre(t):>4} : somme {q.sum():.6f}, en tête {nom_token(i)} à {pc(q[i])}")
    if not toutes_valides:
        return

    titre("2. Top-k : température 0,8, k = 5")
    q = essayer("top_k", lambda: module.top_k(module.probabilites(z, 0.8), 5))
    if probas_valides(q, "top_k"):
        ordre = np.argsort(-q)[:5]
        print(f"  {'token':<12}{'vous':>9}{'site':>9}")
        for i, (mot, site) in zip(ordre, SITE_TOP_K):
            print(f"  {nom_token(i):<12}{pc(q[i]):>9}{pc(site / 100):>9}")
        print(f"  tokens gardés : {np.count_nonzero(q)}")
        print()
        print(f"  k = 10      {'1er, vous':>12}{'site':>9}{'10e, vous':>12}{'site':>10}")
        for t, (site1, site10) in SITE_TEMPERATURES.items():
            q = module.top_k(module.probabilites(z, t), 10)
            ordre = np.argsort(-q)
            print(f"  T = {nombre(t):<7}{pc(q[ordre[0]]):>12}{site1:>9}{pc(q[ordre[9]], 2):>12}{site10:>10}")

    titre("3. Top-p : température 0,8")
    for p in (0.5, 0.9):
        q = essayer("top_p", lambda: module.top_p(module.probabilites(z, 0.8), p))
        if not probas_valides(q, "top_p"):
            break
        ordre = np.argsort(-q)
        n = np.count_nonzero(q)
        tete = " / ".join(pc(q[i]) for i in ordre[:3])
        print(f"  p = {nombre(p)} : vous {n} candidats ({tete}...), dernier {pc(q[ordre[n - 1]], 2)}")
        print(f"            site {SITE_TOP_P[p]}")
    print("  Un écart avec le site ? Voir la question 4.3.")

    titre(f"4. Tirages : température 0,8, k = 5, graine {GRAINE} (question 4.4)")
    q = essayer("top_k", lambda: module.top_k(module.probabilites(z, 0.8), 5))
    if probas_valides(q, "top_k"):

        def tirages(graine, n):
            generateur = np.random.default_rng(graine)
            return [int(module.tirer(q, generateur)) for _ in range(n)]

        mille = essayer("tirer", lambda: tirages(GRAINE, 1000))
        if mille is not None:
            s1, s2, s3 = tirages(GRAINE, 10), tirages(GRAINE, 10), tirages(GRAINE + 1, 10)
            print("  1 000 tirages :")
            for i in np.argsort(-q)[:5]:
                c = mille.count(int(i))
                print(f"    {nom_token(i):<12}{c:>5} fois ({pc(c / 1000)}), probabilité {pc(q[i])}")
            print("  Dix tirages, graine", GRAINE, ":", " ".join(nom_token(i) for i in s1))
            print("  Les mêmes, relancés  :", " ".join(nom_token(i) for i in s2), "(identiques)" if s1 == s2 else "(différents)")
            print("  Graine", GRAINE + 1, "       :", " ".join(nom_token(i) for i in s3))

    titre("5. « The capital of France is » (question 5.2)")
    zf = logits_par_phrase["The capital of France is"]
    paris = vocab.index(" Paris")
    for t in (0.8, 0.2):
        q = module.top_k(module.probabilites(zf, t), 5)
        ordre = np.argsort(-q)[:5]
        print(f"  T = {nombre(t)}, k = 5 : " + ", ".join(f"{nom_token(i)} {pc(q[i])}" for i in ordre))
    q = module.probabilites(zf, 1.0)
    rang = int(np.where(np.argsort(-q) == paris)[0][0]) + 1
    print(f"  Sans top-k, à T = 1 : « Paris » est {rang}e, à {pc(q[paris])}.")

    titre("6. Température 0")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        try:
            q = np.asarray(module.probabilites(z, 0))
            if np.isnan(q).any():
                print("  probabilites(logits, 0) renvoie des nan.")
            elif np.count_nonzero(q) == 1:
                print(f"  probabilites(logits, 0) garde un seul token : {nom_token(int(np.argmax(q)))}, à 100 %.")
            else:
                print(f"  probabilites(logits, 0) garde {np.count_nonzero(q)} tokens.")
        except Exception as erreur:
            print(f"  probabilites(logits, 0) lève {type(erreur).__name__} : {erreur}")
    print("  Que devrait-il se passer ? Voir la question 4.4.")


if __name__ == "__main__":
    verifier(sys.modules[__name__])
