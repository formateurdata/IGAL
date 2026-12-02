"""Calcule les scores (logits) de GPT-2 small pour les phrases du TP.

Ce script a produit gpt2_logits.npz et gpt2_vocab.json. Les stagiaires n'ont pas besoin
de le lancer : il sert à vérifier les données, ou à en produire pour d'autres phrases.
Il télécharge le modèle GPT-2 small (environ 550 Mo) depuis Hugging Face, puis le fait
tourner sur le processeur.

    uv run --no-project --python 3.12 --with torch --with transformers --with numpy \
        python preparer_logits.py

Le site Transformer Explainer fait tourner le même modèle, converti au format ONNX : ses
pourcentages peuvent différer des nôtres d'un dixième de point.
"""

import json
from pathlib import Path

import numpy as np
import torch
from transformers import GPT2LMHeadModel, GPT2TokenizerFast

DOSSIER = Path(__file__).parent
MODELE = "openai-community/gpt2"
PHRASES = [
    "Data visualization empowers users to",
    "The capital of France is",
]


def main():
    tokenizer = GPT2TokenizerFast.from_pretrained(MODELE)
    modele = GPT2LMHeadModel.from_pretrained(MODELE).eval()
    print("Paramètres :", sum(p.numel() for p in modele.parameters()))

    logits = []
    for phrase in PHRASES:
        ids = tokenizer(phrase, return_tensors="pt").input_ids
        with torch.no_grad():
            # Les scores du token suivant : ceux calculés à la position du dernier token.
            logits.append(modele(ids).logits[0, -1].numpy().astype(np.float32))
        print(phrase, "->", [tokenizer.decode([i]) for i in ids[0]])

    np.savez_compressed(
        DOSSIER / "gpt2_logits.npz",
        phrases=np.array(PHRASES),
        logits=np.stack(logits),
    )
    vocabulaire = [tokenizer.decode([i]) for i in range(len(tokenizer))]
    (DOSSIER / "gpt2_vocab.json").write_text(
        json.dumps(vocabulaire, ensure_ascii=False), encoding="utf-8"
    )
    print("Écrit :", DOSSIER / "gpt2_logits.npz", "et", DOSSIER / "gpt2_vocab.json")


if __name__ == "__main__":
    main()
