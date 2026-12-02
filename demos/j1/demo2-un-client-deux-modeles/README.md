# Démo 2 · Un client, deux modèles (S29, 20 min)

**Ce que l'architecte retient :** écrire l'appel est la partie facile. Les vraies décisions portent sur la latence, le format des réponses, les erreurs et la réversibilité.

## Matériel

| Fichier | Rôle |
|---|---|
| `client_llm.py` | les trois étapes : `flux`, `structure`, `reprise` |
| `intervention.py` | la fiche d'intervention (Pydantic) et les contrôles métier |
| `../../commun.py` | `config_api()` : la clé, l'adresse d'OpenRouter, l'identifiant du modèle |
| `../../donnees/RI-2026-0871_rapport.md` | rapport d'intervention de la rame 12 |
| `../../donnees/RI-2026-0874_rapport.md` | rapport qui cite une rame 27, absente de la flotte |

Les deux modèles passent par OpenRouter, avec la même clé : `MODELE`, un modèle d'OpenAI, et `MODELE_COMPARAISON`, un modèle chinois (GLM de Zhipu, ou DeepSeek), tous deux dans `demos/.env`. `uv run ../../verifier-environnement.py` vérifie que les deux identifiants existent et affiche leurs prix.

## Déroulé

### 1. La réponse en flux (5 min)

```bash
uv run client_llm.py flux --live
```

Un résumé de deux lignes, puis un compte rendu détaillé de 250 mots au plus, affichés au fil de l'eau. Le bilan donne le temps au premier token, la durée totale, les tokens de sortie et le débit. Noter les mesures au tableau.

À faire observer, en revenant à S20 :

- La durée totale suit la longueur de la réponse ; le temps au premier token bouge peu.
- Avec un modèle qui raisonne, le temps au premier token inclut le raisonnement : la colonne « dont raisonnement » l'explique.
- Ce que mesure le script : le temps jusqu'au premier texte affiché, et un débit estimé (tokens de sortie divisés par la durée après ce premier texte). Ce sont des mesures d'un essai : comparer plusieurs essais avant de conclure.

### 2. La sortie structurée (4 min)

```bash
uv run client_llm.py structure --live
```

Montrer `intervention.py` avant de lancer : la classe `Intervention` est passée à `responses.parse(..., text_format=Intervention)`, et l'API renvoie un objet Python validé.

- RI-2026-0871 : la fiche est conforme, les contrôles métier l'acceptent.
- RI-2026-0874 : la fiche est conforme au schéma, mais cite la rame 27. La fonction `controler()` la rejette : la flotte compte 18 rames.

Message : le schéma garantit la forme, pas le fond. Le fond se vérifie dans l'application, avec les données de référence.

### 3. La reprise sur erreur, puis la bascule (5 min)

```bash
uv run client_llm.py reprise --live
```

Un transport HTTP de démonstration répond `429 Too Many Requests` à la place d'OpenRouter : ces refus sont simulés et ne coûtent rien. Les requêtes qui aboutissent, celle qui passe après deux refus et celle de la bascule, sont de vrais appels, facturés.

- Erreur passagère : deux refus, puis la requête passe. Le SDK a réessayé seul, avec une attente qui croît (environ 0,4 s, puis 0,9 s).
- Quota épuisé : quatre refus. Le SDK abandonne et lève `RateLimitError`. C'est l'application qui décide : elle bascule vers le modèle de comparaison, chez un autre fournisseur.

Discussion : la bascule envoie le même rapport à un autre fournisseur, dans un autre pays. Elle se décide à l'avance, selon la sensibilité des données, pas au moment de la panne.

Et une limite à dire : les deux modèles passent par le même intermédiaire, OpenRouter. S'il tombe, la bascule tombe avec lui. C'est le rôle du secours `OPENAI_API_KEY`, en accès direct à OpenAI : un second chemin, pas seulement un second modèle.

### 4. Le second modèle (5 min)

Ouvrir `commun.py`, fonction `config_api()` : d'un modèle à l'autre, seul l'identifiant change. Même client, même clé, même code.

```bash
uv run client_llm.py flux --live --comparaison
uv run client_llm.py structure --live --comparaison
```

Comparer avec les mesures notées au tableau : temps au premier token, débit, longueur réelle du compte rendu par rapport aux 250 mots demandés, prix affichés par `verifier-environnement.py`. Puis les fiches : conformes au schéma, mais justes sur le fond ? Comparer statut, pièces et rame avec les rapports.

### 5. Question à la salle (1 min)

« Qu'est-ce qui a changé dans le code pour passer d'un modèle à l'autre ? »

Réponse : une ligne, l'identifiant du modèle. La latence, la qualité, le respect du fond et l'endroit où partent les données, eux, peuvent changer beaucoup : on requalifie toujours un modèle avant de le remplacer. Et « compatible OpenAI » ne veut pas dire « toutes les fonctions » : un modèle peut ignorer la sortie structurée, ou refuser les PDF de la démo 1.

## Plan B

```bash
python3 client_llm.py flux
python3 client_llm.py structure
python3 client_llm.py reprise
python3 client_llm.py flux --comparaison
python3 client_llm.py structure --comparaison
```

Le flux est rejoué avec ses délais d'origine : le temps au premier token projeté est celui de la répétition.
