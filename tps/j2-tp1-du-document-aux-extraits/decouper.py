"""TP 1 du jour 2 : du document aux extraits.

    uv run python decouper.py

Complétez les quatre fonctions marquées « À compléter », puis relancez le script après
chacune. Le reste est fourni : le script découpe le corpus de trois façons, vérifie que
la preuve de chaque question de référence tient dans un seul extrait, fait de même sur les
textes tirés du PDF à la démo, et écrit extraits.jsonl, l'entrée du TP 2.

Ni vecteur, ni base, ni appel au modèle : ce TP fonctionne sans clé et sans réseau.
"""

import json
import statistics
import sys
from pathlib import Path

import tiktoken

TP = Path(__file__).resolve().parent
if TP.name == "formateur":
    TP = TP.parent
sys.path.insert(0, str(TP.parent))
import outils_j2 as o  # noqa: E402

# Le tokenizer de text-embedding-3-small, le modèle d'embeddings du TP 2.
ENCODAGE = tiktoken.get_encoding("cl100k_base")
TAILLE = 400
RECOUVREMENT = 60


def compter_tokens(texte):
    return len(ENCODAGE.encode(texte))


# ---------------------------------------------------------------------------
# À compléter
# ---------------------------------------------------------------------------


def decouper_taille_fixe(texte, taille=TAILLE):
    """Découpe le texte en morceaux de `taille` tokens : les tokens 0 à 399, puis 400 à
    799, etc. Le dernier morceau peut être plus court. Renvoie la liste des textes.

    ENCODAGE.encode(texte) donne la liste des tokens ; ENCODAGE.decode(tokens) refait
    le texte."""
    tokens = ENCODAGE.encode(texte)
    return [
        ENCODAGE.decode(tokens[debut : debut + taille])
        for debut in range(0, len(tokens), taille)
    ]


def decouper_chevauchement(texte, taille=TAILLE, recouvrement=RECOUVREMENT):
    """Comme decouper_taille_fixe, mais chaque morceau reprend les `recouvrement`
    derniers tokens du précédent : les tokens 0 à 399, puis 340 à 739, etc.
    Arrêtez-vous au morceau qui atteint la fin du texte. Renvoie la liste des textes."""
    tokens = ENCODAGE.encode(texte)
    pas = taille - recouvrement
    morceaux = []
    for debut in range(0, len(tokens), pas):
        morceaux.append(ENCODAGE.decode(tokens[debut : debut + taille]))
        if debut + taille >= len(tokens):
            break
    return morceaux


def decouper_sections(texte):
    """Une section par extrait. Une section commence à chaque ligne qui commence par
    « ## » et comprend cette ligne de titre. Le texte qui précède le premier « ## »
    (le titre du document et son en-tête) forme une section appelée « En-tête ».
    Une section vide est ignorée. Les sous-titres « ### » restent dans leur section.

    Renvoie une liste de couples (titre de la section, texte de la section), par exemple
    ("6. Critères d'acceptation", "## 6. Critères d'acceptation\\n\\n| Constat | ...")."""
    sections = []
    titre, lignes = "En-tête", []
    for ligne in texte.splitlines():
        if ligne.startswith("## "):
            if "\n".join(lignes).strip():
                sections.append((titre, "\n".join(lignes).strip()))
            titre, lignes = ligne[3:].strip(), [ligne]
        else:
            lignes.append(ligne)
    if "\n".join(lignes).strip():
        sections.append((titre, "\n".join(lignes).strip()))
    return sections


def decrire(document, numero, section, texte):
    """Un extrait et ses métadonnées, comme sur la slide S9.

    document : l'entrée du catalogue, un dictionnaire (fichier, reference, titre, type,
               version, statut, droits, date) ;
    numero   : le rang de l'extrait dans son document, à partir de 0 ;
    section  : le titre de la section, ou None pour les découpages en taille fixe.

    Renvoie un dictionnaire avec les clés id, source, reference, titre, section, version,
    statut, droits et texte. L'identifiant s'écrit {reference}-v{version}-s{numero},
    par exemple PR-MAINT-0412-v3-s6. La source est le nom du fichier."""
    return {
        "id": f"{document['reference']}-v{document['version']}-s{numero}",
        "source": document["fichier"],
        "reference": document["reference"],
        "titre": document["titre"],
        "section": section,
        "version": document["version"],
        "statut": document["statut"],
        "droits": document["droits"],
        "texte": texte,
    }


# ---------------------------------------------------------------------------
# Fourni : découper, mesurer, écrire
# ---------------------------------------------------------------------------

MODES = ["taille fixe", "chevauchement", "sections"]


def decouper(texte, mode, taille=TAILLE, recouvrement=RECOUVREMENT):
    """Les extraits d'un texte, sous la forme de couples (section, texte)."""
    if mode == "sections":
        return decouper_sections(texte)
    if mode == "taille fixe":
        return [(None, m) for m in decouper_taille_fixe(texte, taille)]
    return [(None, m) for m in decouper_chevauchement(texte, taille, recouvrement)]


def morceaux_pour_mesure(
    document, texte, mode, taille=TAILLE, recouvrement=RECOUVREMENT
):
    """Les extraits avec le strict nécessaire pour la mesure : la référence, la version
    et le texte. Les métadonnées complètes sont le travail de decrire()."""
    return [
        {"reference": document["reference"], "version": document["version"], "texte": t}
        for _, t in decouper(texte, mode, taille, recouvrement)
    ]


def etat_preuve(morceaux, texte_entier, document, preuve):
    """« entière » si un même extrait contient tous les fragments ; « coupée » si le texte
    les contient tous, mais jamais dans un même extrait ; « absente » sinon."""
    if any(o.contient_preuve(m, preuve) for m in morceaux):
        return "entière"
    tout = {
        "reference": document["reference"],
        "version": document["version"],
        "texte": texte_entier,
    }
    return "coupée" if o.contient_preuve(tout, preuve) else "absente"


def a_completer(fonction):
    print(f"  [à compléter : {fonction}]\n")


def afficher_decoupages_et_preuves(documents, textes, questions):
    """Parties 1 et 2 du résultat : les trois découpages comparés, puis l'état de chaque
    preuve. Les deux parties s'appuient sur le même calcul."""
    print(
        f"1. Les trois découpages, sur les {len(documents)} documents du corpus "
        f"(taille fixe : {TAILLE} tokens ; chevauchement : {TAILLE} dont {RECOUVREMENT})\n"
    )
    resultats = {}
    for mode in MODES:
        try:
            morceaux = {
                d["fichier"]: morceaux_pour_mesure(d, textes[d["fichier"]], mode)
                for d in documents
            }
        except NotImplementedError:
            morceaux = None
        resultats[mode] = morceaux
    print(f"  {'':16}{'extraits':>9}{'tokens':>9}{'min':>7}{'médiane':>9}{'max':>7}")
    for mode, morceaux in resultats.items():
        if morceaux is None:
            print(f"  {mode:16}[à compléter]")
            continue
        tailles = [compter_tokens(m["texte"]) for ms in morceaux.values() for m in ms]
        print(
            f"  {mode:16}{len(tailles):>9}{sum(tailles):>9}{min(tailles):>7}"
            f"{statistics.median(tailles):>9.0f}{max(tailles):>7}"
        )
    tous = sum(compter_tokens(t) for t in textes.values())
    print(f"  {'(corpus entier)':16}{'':>9}{tous:>9}\n")

    print("2. La preuve de chaque question tient-elle dans un seul extrait ?\n")
    print(f"  {'':5}" + "".join(f"{m:>16}" for m in MODES))
    entieres = {m: 0 for m in MODES}
    avec_preuve = [q for q in questions if q["preuve"]]
    for q in questions:
        if not q["preuve"]:
            print(f"  {q['id']:5}{'pas de preuve attendue':>48}")
            continue
        p = q["preuve"]
        doc = next(
            d
            for d in documents
            if d["reference"] == p["reference"] and d["version"] == p["version"]
        )
        cases = []
        for mode in MODES:
            if resultats[mode] is None:
                cases.append("-")
                continue
            etat = etat_preuve(
                resultats[mode][doc["fichier"]], textes[doc["fichier"]], doc, p
            )
            entieres[mode] += etat == "entière"
            cases.append(etat)
        print(f"  {q['id']:5}" + "".join(f"{c:>16}" for c in cases))
    print(
        f"  {'total':5}"
        + "".join(
            f"{(str(entieres[m]) + ' / ' + str(len(avec_preuve))) if resultats[m] is not None else '-':>16}"
            for m in MODES
        )
    )
    print()


def afficher_autres_tailles(documents, textes, questions):
    """Partie 3 du résultat : les mêmes mesures à d'autres tailles d'extrait."""
    print("3. Et à d'autres tailles ? (chevauchement : 15 % de la taille)\n")
    avec_preuve = [q for q in questions if q["preuve"]]
    print(f"  {'taille':>8}  {'mode':15}{'extraits':>9}{'tokens':>8}   preuves coupées")
    for taille in (400, 300, 200, 150, 100):
        recouvrement = round(taille * 0.15)
        for mode in ("taille fixe", "chevauchement"):
            try:
                morceaux = {
                    d["fichier"]: morceaux_pour_mesure(
                        d, textes[d["fichier"]], mode, taille, recouvrement
                    )
                    for d in documents
                }
            except NotImplementedError:
                print(f"  {taille:>8}  {mode:15}[à compléter]")
                continue
            coupees = []
            for q in avec_preuve:
                p = q["preuve"]
                doc = next(
                    d
                    for d in documents
                    if d["reference"] == p["reference"] and d["version"] == p["version"]
                )
                if (
                    etat_preuve(
                        morceaux[doc["fichier"]], textes[doc["fichier"]], doc, p
                    )
                    != "entière"
                ):
                    coupees.append(q["id"])
            n = sum(len(ms) for ms in morceaux.values())
            tokens = sum(
                compter_tokens(m["texte"]) for ms in morceaux.values() for m in ms
            )
            print(
                f"  {taille:>8}  {mode:15}{n:>9}{tokens:>8}   {' '.join(coupees) or 'aucune'}"
            )
    print()


def afficher_textes_du_pdf(documents, questions):
    """Partie 4 du résultat : les mêmes mesures sur les textes tirés du PDF à la démo."""
    print("4. Les textes tirés du PDF à la démo\n")
    sources = [
        ("PR-MAINT-0412", "pypdf", "PR-MAINT-0412_pypdf.txt"),
        ("PR-MAINT-0412", "Docling", "PR-MAINT-0412_docling.md"),
        ("NS-2026-14", "pypdf", "NS-2026-14_pypdf.txt"),
        ("NS-2026-14", "Docling", "NS-2026-14_docling.md"),
    ]
    for ref, outil, fichier in sources:
        doc = next(
            d
            for d in documents
            if d["reference"] == ref and d["statut"] == "en vigueur"
        )
        texte = (TP / "pdf" / fichier).read_text(encoding="utf-8")
        qs = [
            q
            for q in questions
            if q["preuve"]
            and q["preuve"]["reference"] == ref
            and q["preuve"]["version"] == doc["version"]
        ]
        print(f"  {ref} lue par {outil} ({compter_tokens(texte)} tokens)")
        for mode in MODES:
            try:
                morceaux = morceaux_pour_mesure(doc, texte, mode)
            except NotImplementedError:
                print(f"    {mode:15}[à compléter]")
                continue
            tailles = [compter_tokens(m["texte"]) for m in morceaux] or [0]
            etats = ", ".join(
                f"{q['id']} {etat_preuve(morceaux, texte, doc, q['preuve'])}"
                for q in qs
            )
            print(
                f"    {mode:15}{len(morceaux):>3} extrait{'s' if len(morceaux) > 1 else ' '}, max {max(tailles):>4} tokens   {etats}"
            )
        print()


def verifier_et_ecrire_extraits(documents, textes):
    """Partie 5 du résultat : décrit les extraits découpés par sections, les contrôle
    et écrit extraits.jsonl."""
    print("5. Les extraits décrits, découpés par sections\n")
    try:
        extraits = [
            e
            for d in documents
            for e in (
                decrire(d, n, s, t)
                for n, (s, t) in enumerate(decouper_sections(textes[d["fichier"]]))
            )
        ]
    except NotImplementedError as e:
        a_completer(str(e) or "decouper_sections, decrire")
        return
    attendues = {
        "id",
        "source",
        "reference",
        "titre",
        "section",
        "version",
        "statut",
        "droits",
        "texte",
    }
    problemes = []
    manquantes = attendues - set(extraits[0])
    if manquantes:
        problemes.append("clés manquantes : " + ", ".join(sorted(manquantes)))
    ids = [e.get("id") for e in extraits]
    if len(set(ids)) != len(ids):
        problemes.append("des identifiants sont en double")
    par_id = {e.get("id"): e for e in extraits}
    controles = [
        ("PR-MAINT-0412-v3-s6", "section", "6. Critères d'acceptation"),
        ("PR-MAINT-0412-v3-s6", "statut", "en vigueur"),
        ("PR-MAINT-0412-v2-s2", "statut", "retirée"),
        ("NS-2026-14-v1-s3", "droits", "sécurité"),
    ]
    for id_, cle, valeur in controles:
        if par_id.get(id_, {}).get(cle) != valeur:
            problemes.append(f"{id_} : {cle} devrait valoir « {valeur} »")
    if problemes:
        print("  À corriger :\n    " + "\n    ".join(problemes) + "\n")
        return
    with o.EXTRAITS.open("w", encoding="utf-8") as f:
        for e in extraits:
            f.write(json.dumps(e, ensure_ascii=False) + "\n")
    compte = {}
    for e in extraits:
        compte[(e["statut"], e["droits"])] = (
            compte.get((e["statut"], e["droits"]), 0) + 1
        )
    print(f"  {len(extraits)} extraits écrits dans {o.EXTRAITS.name}")
    for (statut, droits), n in sorted(compte.items()):
        print(f"    {n:>4} extraits {statut}, droits {droits}")
    print("\n  Un exemple :")
    print(
        "  "
        + json.dumps(
            {k: v for k, v in par_id["PR-MAINT-0412-v3-s6"].items() if k != "texte"},
            ensure_ascii=False,
        )
    )
    print()


def main():
    documents = o.catalogue()
    textes = {
        d["fichier"]: (o.DOCUMENTS / d["fichier"]).read_text(encoding="utf-8")
        for d in documents
    }
    questions = o.questions()
    afficher_decoupages_et_preuves(documents, textes, questions)
    afficher_autres_tailles(documents, textes, questions)
    afficher_textes_du_pdf(documents, questions)
    verifier_et_ecrire_extraits(documents, textes)


if __name__ == "__main__":
    main()
