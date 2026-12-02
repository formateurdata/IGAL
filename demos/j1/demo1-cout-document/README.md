# Démo 1 · Combien coûte un document ? (S23, 15 min)

**Ce que l'architecte retient :** on chiffre un usage avant de le construire. Le chiffre dépend du tokenizer, du format du document et du volume.

**Ce que la démo apporte par rapport au TP Transformer Explainer :** le TP utilise le tokenizer de GPT-2 (2019). La démo montre les tokenizers actuels, puis la facture réelle d'un appel API.

## Matériel

| Fichier | Rôle |
|---|---|
| `paragraphe_fr.txt`, `paragraphe_en.txt` | le même paragraphe de procédure, en français et en anglais, à coller dans Tiktokenizer |
| `references.txt` | une ligne de références de l'exploitant (note, ordre de travail, rame, pièces) |
| `../../donnees/PR-MAINT-0412_disques-de-frein.md` et `.pdf` | la même procédure de maintenance, en Markdown et en PDF de 3 pages produit depuis la même source |
| `cout_document.py` | l'estimation locale, puis les trois envois à l'API |

## Déroulé

### 1. Trois tokenizers (4 min)

Ouvrir [Tiktokenizer](https://tiktokenizer.vercel.app). Dans la liste, choisir les **encodages** (`gpt2`, `o200k_base`) plutôt que les modèles de chat : un modèle de chat ajoute l'enveloppe des messages au décompte.

1. Coller `paragraphe_fr.txt` avec `gpt2`, puis `o200k_base`. Relever les deux décomptes.
2. Coller `paragraphe_en.txt`, mêmes encodages.
3. Choisir `meta-llama/Meta-Llama-3-8B` et recoller le français : un modèle ouvert, un autre décompte.
4. Coller `references.txt` avec `o200k_base` : les numéros sont découpés en morceaux (`202` `6`, `087` `1`).

Décomptes mesurés avec tiktoken, sur le paragraphe de 151 mots :

| Tokenizer | Utilisé par | Français | Anglais | Surcoût du français |
|---|---|---|---|---|
| gpt2 | GPT-2, le TP | 329 | 188 | +75 % |
| cl100k_base | GPT-3.5 et GPT-4 | 269 | 185 | +45 % |
| o200k_base | GPT-4o et GPT-5 | 224 | 183 | +22 % |

À faire observer :

- Le français coûte toujours plus, mais l'écart dépend du tokenizer : un devis se fait modèle par modèle.
- Les références sont coupées en morceaux sans signification. Une recherche par similarité retrouve mal une référence exacte : nous y reviendrons au jour 2, avec la recherche hybride.

Plan B, sans navigateur ni réseau : `python3 cout_document.py tokenizers`.

### 2. Estimer avant d'appeler, puis trois envois (8 min)

```bash
uv run cout_document.py cout --live
```

Montrer dans le code, avant de lancer :

- la lecture de la clé dans `demos/.env`, jamais écrite dans le code ;
- la fonction `envois()` : le Markdown part en `input_text` ; le PDF part en `input_file`, encodé en base64, avec le paramètre `detail`.

Le script affiche :

1. l'estimation locale, faite avec tiktoken avant tout appel ;
2. pour chaque envoi : les tokens d'entrée et de sortie lus dans la réponse de l'API (dont les tokens de raisonnement, facturés mais invisibles), le coût d'un appel et le coût pour 3 000 documents (`--volume` pour changer) ;
3. l'écart du PDF par rapport au Markdown.

À faire observer :

- L'estimation locale et le décompte facturé du Markdown sont proches : l'écart est l'enveloppe du message.
- Le PDF coûte nettement plus en entrée, et `detail` à `high` plus encore.
- Si la sortie domine la facture, l'écart en dollars est faible sur un appel. Il devient décisif quand on envoie dix pages à chaque question, comme dans un RAG.

### 3. Question à la salle (3 min)

« Le PDF coûte plus de tokens que le Markdown : pourquoi ? »

Réponse : pour un PDF, l'API transmet au modèle le texte extrait **et une image de chaque page**. `detail` règle la définition de ces images, pas le texte. C'est pour cela que la chaîne documentaire du jour 2 convertira les PDF en texte avant de les donner au modèle.

## Points de vigilance

- Le modèle de `demos/.env` doit accepter les PDF en entrée.
- Quand `detail` est omis, sa valeur par défaut dépend du modèle. Le script le fixe explicitement à `low` puis `high`.
- Les tarifs sont ceux qu'OpenRouter publie pour le modèle, lus au moment de l'appel ; `PRIX_ENTREE` et `PRIX_SORTIE` dans `demos/.env` les remplacent. La dernière colonne donne le montant qu'OpenRouter a réellement débité : il doit recouper le calcul.
- Tous les modèles n'acceptent pas les fichiers en entrée : un modèle qui refuse le PDF voit ses deux envois PDF refusés, et le script l'affiche.

## Plan B

```bash
python3 cout_document.py tokenizers
python3 cout_document.py cout
```
