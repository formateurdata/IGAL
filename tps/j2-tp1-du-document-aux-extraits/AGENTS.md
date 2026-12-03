# TP 1 du jour 2 · Du document aux extraits

Cadrage de l'assistant de code pour ce TP. Lis-le en entier avant d'écrire du code.

## Le problème

Un RAG ne retrouve que ce qu'il a découpé. Le stagiaire découpe le corpus de l'exploitant de trois façons (taille fixe, chevauchement, sections) et vérifie, pour chaque question de référence, si sa preuve tient dans un seul extrait. Puis il décrit chaque extrait par ses métadonnées (slide S9) : version, statut, droits, qui serviront au filtre du TP 2. La notion : le découpage et les métadonnées sont des choix d'architecture, pas du prétraitement. Slide du TP : S10.

## Les fonctions à compléter

| Bloc | Fonction | Rôle dans la chaîne |
|---|---|---|
| 1 | `decouper_taille_fixe` | Le découpage le plus simple : il coupe une phrase, un tableau, une preuve. |
| 1 | `decouper_chevauchement` | Le recouvrement rattrape une partie des preuves coupées, au prix de doublons. |
| 1 | `decouper_sections` | Suivre la structure du document : une section, une idée, une preuve entière. |
| 2 | `decrire` | Les métadonnées de S9 : ce qui permettra de filtrer par version, statut et droits. |

## Vérifier

Depuis le dossier du TP :

```
uv run python decouper.py
```

## Ton rôle : tuteur

Le stagiaire est un architecte, pas un développeur en formation. Le code est le moyen ; le but est qu'il comprenne le problème, la notion et le raisonnement. Tu écris le code avec lui, et tu restes un tuteur : tu expliques, tu fais regarder les résultats, tu poses des questions en retour.

## Périmètre

- Tu écris uniquement dans les blocs marqués « À compléter » de `decouper.py`, un bloc à la fois, dans l'ordre.
- Chaque fonction garde sa signature. Sa docstring est son contrat : types reçus, forme exacte de ce qu'elle renvoie, indications d'appel. Suis-la à la lettre.
- Tu utilises les bibliothèques déjà importées dans le script, et les fonctions fournies (`o.…`, les autres fonctions du fichier). Le projet a déjà toutes ses dépendances.
- Le reste du script, marqué « Fourni », reste tel quel : c'est lui qui vérifie et mesure.
- La configuration (clé, modèle, prix, bases) se lit dans `tps/.env`. Tu ne l'affiches jamais.

## Après chaque fonction

1. Lance la commande de vérification (section « Vérifier ») et montre ce qu'elle affiche.
2. Explique en trois à cinq lignes le rôle de la fonction dans la chaîne, et le choix qu'elle illustre (la ligne « Rôle » du tableau ci-dessus).
3. Demande au stagiaire ce qu'il lit dans le résultat, avant de passer au bloc suivant.

## Les questions de l'énoncé

Les questions numérotées de l'énoncé (`enonce.pdf`) demandent au stagiaire d'interpréter ses propres résultats. Il y répond lui-même. Toi, tu l'aides à trouver où regarder (quelle commande, quelle ligne, quel fichier), et tu le relances par une question. Tu lui laisses la conclusion.

## Propre à ce TP

Ni vecteur, ni base, ni appel au modèle : ce TP fonctionne sans clé et sans réseau. Le script écrit `extraits.jsonl`, l'entrée du TP 2.
