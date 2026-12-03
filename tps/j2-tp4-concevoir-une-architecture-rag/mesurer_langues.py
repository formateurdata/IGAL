"""TP 4 du jour 2 : une mesure pour appuyer un choix d'architecture.

    uv run python mesurer_langues.py

Question posée : une question écrite en français retrouve-t-elle un extrait de la
documentation du constructeur écrit en anglais ou en allemand ?

Le script réutilise votre code du TP 2 (rag.py) : vectoriser() pour les embeddings,
mots() pour BM25. Il vectorise les 8 extraits fictifs du constructeur et les 6 questions,
puis mesure, pour chaque question, le rang de l'extrait qui y répond :

1. parmi les 8 extraits du constructeur, par la recherche vectorielle puis par BM25 ;
2. dans un index mélangé : les extraits du corpus de l'exploitant (TP 1), en français,
   plus les 8 extraits du constructeur, par la recherche vectorielle.

Rien n'est écrit dans l'index du TP 2 : les vecteurs restent en mémoire.
"""

import json
import sys
from pathlib import Path

import numpy as np
from rank_bm25 import BM25Okapi

TP = Path(__file__).resolve().parent
sys.path.insert(0, str(TP.parent))
sys.path.insert(0, str(TP.parent / "j2-tp2-premier-rag"))
import outils_j2 as o  # noqa: E402
import rag  # noqa: E402  le rag.py du TP 2


def lire_jsonl(chemin):
    with chemin.open(encoding="utf-8") as f:
        return [json.loads(ligne) for ligne in f if ligne.strip()]


def normer(vecteurs):
    v = np.array(vecteurs, dtype=float)
    return v / np.linalg.norm(v, axis=1, keepdims=True)


def rang(ids_classes, attendu):
    return ids_classes.index(attendu) + 1 if attendu in ids_classes else None


def lu(r):
    return f"{r}" if r else "-"


def main():
    constructeur = lire_jsonl(TP / "extraits_constructeur.jsonl")
    questions = json.loads((TP / "questions_langues.json").read_text(encoding="utf-8"))["questions"]
    corpus = [e for e in o.lire_extraits() if e["statut"] == "en vigueur" and e["droits"] == "maintenance"]

    try:
        v_const, t1 = rag.vectoriser([e["texte"] for e in constructeur])
        v_quest, t2 = rag.vectoriser([q["question"] for q in questions])
        v_corpus, t3 = rag.vectoriser([e["texte"] for e in corpus])
    except NotImplementedError:
        o.arreter("complétez d'abord le bloc 1 (vectoriser) de rag.py, au TP 2.")
    v_const, v_quest, v_corpus = normer(v_const), normer(v_quest), normer(v_corpus)
    bm25 = BM25Okapi([rag.mots(e["texte"]) for e in constructeur])
    ids_const = [e["id"] for e in constructeur]

    print(f"Embeddings : {rag.EMBEDDINGS} · {len(constructeur)} extraits du constructeur "
          f"({sum(e['langue'] == 'en' for e in constructeur)} en anglais, "
          f"{sum(e['langue'] == 'de' for e in constructeur)} en allemand) · {len(questions)} questions en français\n")

    print("1. Parmi les 8 extraits du constructeur : rang de l'extrait attendu\n")
    print(f"  {'':4}{'langue':>7}{'vectoriel':>11}{'BM25':>6}   question")
    trouves = {"vectoriel": 0, "BM25": 0}
    for i, q in enumerate(questions):
        attendu = q["extrait_attendu"]
        langue = next(e["langue"] for e in constructeur if e["id"] == attendu)
        sims = v_const @ v_quest[i]
        r_vec = rang([ids_const[j] for j in np.argsort(-sims)], attendu)
        scores = bm25.get_scores(rag.mots(q["question"]))
        r_bm25 = rang([ids_const[j] for j in np.argsort(-scores) if scores[j] > 0], attendu)
        trouves["vectoriel"] += r_vec == 1
        trouves["BM25"] += r_bm25 == 1
        print(f"  {q['id']:4}{langue:>7}{lu(r_vec):>11}{lu(r_bm25):>6}   {q['question']}")
    print(f"\n  Extrait attendu au rang 1 : vectoriel {trouves['vectoriel']} / {len(questions)}, "
          f"BM25 {trouves['BM25']} / {len(questions)}. « - » : BM25 ne lui donne aucun point.\n")

    print(f"2. Dans un index mélangé : {len(corpus)} extraits français de l'exploitant "
          f"et les 8 du constructeur, recherche vectorielle\n")
    tous = corpus + constructeur
    v_tous = np.vstack([v_corpus, v_const])
    print(f"  {'':4}{'rang':>5}   premier résultat")
    for i, q in enumerate(questions):
        ordre = np.argsort(-(v_tous @ v_quest[i]))
        r = rang([tous[j]["id"] for j in ordre], q["extrait_attendu"])
        premier = tous[ordre[0]]
        print(f"  {q['id']:4}{lu(r):>5}   {o.reference(premier)} ({premier.get('langue', 'fr')})")

    tokens = t1 + t2 + t3
    print(f"\n{tokens} tokens vectorisés, soit {tokens * rag.CONFIG['prix_embeddings'] / 1e6:.5f} $.")


if __name__ == "__main__":
    main()
