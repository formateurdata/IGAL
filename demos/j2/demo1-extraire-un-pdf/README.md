# Démo 1 · Le même PDF, deux extracteurs (S8, 10 min)

**Ce que l'architecte retient :** la qualité d'un RAG se joue avant les vecteurs. Un extracteur qui perd la structure d'un tableau, ou qui ne voit pas une page numérisée, rend la preuve introuvable, quel que soit le modèle.

## Matériel

| Fichier | Rôle |
|---|---|
| `../../donnees/PR-MAINT-0412_disques-de-frein.pdf` | la procédure du jour 1, en PDF : texte, titres, tableau des seuils |
| `../../donnees/NS-2026-14_capteurs-de-vitesse_numerise.pdf` | la note de sécurité NS-2026-14, signée puis numérisée : une image, aucun texte |
| `extraire.py` | les trois étapes |
| `sorties/` | les textes obtenus, remis au TP 1 |

pypdf lit le texte posé sur les pages. Docling (open source, IBM) analyse la mise en page avec des modèles, reconnaît les tableaux, lance une OCR sur les images, et produit du Markdown. Docling est déclaré dans le script lui-même : `uv run` l'installe dans un environnement à part, sur le poste du formateur seulement.

## Déroulé

### 1. pypdf sur la procédure

```bash
uv run extraire.py pypdf --live
```

Le script affiche le tableau des seuils tel que pypdf le rend, lignes numérotées (`--complet` affiche tout le texte, page par page).

À faire observer :

- les colonnes ont disparu : rien ne sépare le constat, le seuil et la décision ;
- une cellule est coupée sur plusieurs lignes : « Immobilisation de la rame et » (ligne 9), « information du responsable » (ligne 10), « de la maintenance » (ligne 11) ;
- des mots sont coupés par un tiret : « nou- veau », « sui- vante ».

Question : « Dans ce texte, comment un programme saurait-il où finit chaque cellule ? » Réponse : il ne le peut pas. Un lecteur humain le devine par le sens ; un découpage automatique, non. Au TP 1, un découpage en taille fixe coupera cette ligne en deux.

### 2. Docling sur la même procédure

```bash
uv run extraire.py docling --live
```

À faire observer :

- le tableau est rendu en Markdown : une ligne = un constat, un seuil, une décision ;
- les titres sont balisés `##` : le TP 1 pourra découper par sections ;
- Docling n'est pas parfait non plus : le titre « 8. Historique des versions » n'est pas reconnu comme un titre, et les mots coupés restent coupés (« nou­ veau »).

### 3. La note de sécurité numérisée

Ouvrir d'abord `NS-2026-14_capteurs-de-vitesse_numerise.pdf` dans l'aperçu : c'est une page lisible pour un humain. Essayer de sélectionner du texte : impossible, c'est une image.

```bash
uv run extraire.py scan --live
```

À faire observer :

- pypdf : 0 caractère. Pour un RAG, cette note de sécurité n'existe pas ;
- Docling, avec OCR : le texte et le tableau des rames concernées sont retrouvés ;
- une OCR se relit : dans la sortie enregistrée, « GMAOavant » (espace perdu), « 2. 2.Remplacer » (numéro doublé), « 1,2 et 4 ». Les identifiants (CV-2210, NS-2026-14, lot 2025-11) sont justes ici ; une erreur sur l'un d'eux casserait la recherche exacte de la slide 15.

### 4. Les fichiers produits

Montrer `sorties/` : les deux textes de la procédure (pypdf et Docling) sont remis au TP 1, qui les découpera et vérifiera lequel garde la preuve entière.

## Points de vigilance

- **Premier lancement :** `uv run extraire.py docling --live` installe Docling et PyTorch (environ 1 Go), puis télécharge ses modèles. À faire la veille, avec le réseau.
- **Durée d'une conversion par Docling :** 10 à 15 s, chargement des modèles compris, sur un Mac M1 Max. Le moteur d'OCR est RapidOCR, choisi par Docling (Docling 2.154).
- **Les sorties sont fournies telles quelles :** elles ne dépendent d'aucun LLM. `--live --enregistrer` les réécrit, par exemple après une mise à jour de Docling. Le TP 1 utilise les fichiers de `sorties/` : les recopier dans le dossier du TP s'ils changent.
- **Régénérer la note numérisée :** `uv run ../../donnees/construire_scan.py` (pandoc, typst et pdftoppm).

## Plan B

```bash
for etape in pypdf docling scan; do python3 extraire.py $etape; done
```
