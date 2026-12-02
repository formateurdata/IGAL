"""La fiche d'intervention attendue du modèle, et les contrôles métier qu'aucun schéma n'exprime.

Le schéma garantit la forme de la réponse. Le fond se vérifie dans l'application,
avec les données de référence de l'exploitant.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import List, Literal

from pydantic import BaseModel, Field

DONNEES = Path(__file__).resolve().parents[2] / "donnees"


class Operation(BaseModel):
    libelle: str = Field(description="L'opération, en quelques mots")
    realisee: bool


class Intervention(BaseModel):
    """Fiche d'intervention extraite d'un rapport de maintenance."""

    rapport: str = Field(description="Référence du rapport, par exemple RI-2026-0871")
    ordre_de_travail: str = Field(description="Référence de l'ordre de travail, par exemple OT-2026-0871")
    rame: int = Field(description="Numéro de la rame")
    date_intervention: str = Field(description="Date de l'intervention, au format AAAA-MM-JJ")
    operations: List[Operation]
    pieces_manquantes: List[str] = Field(description="Références des pièces manquantes, liste vide s'il n'y en a pas")
    statut: Literal["terminé", "reporté", "en cours"] = Field(description="Statut de l'ordre de travail")


def controler(fiche: Intervention) -> List[str]:
    """Contrôles métier : renvoie la liste des anomalies (vide si la fiche est acceptée)."""
    anomalies = []

    flotte = json.loads((DONNEES / "flotte.json").read_text(encoding="utf-8"))["rames"]
    if fiche.rame not in flotte:
        anomalies.append(f"La rame {fiche.rame} n'existe pas dans la flotte (rames {min(flotte)} à {max(flotte)}).")

    try:
        jour = date.fromisoformat(fiche.date_intervention)
        if jour > date.today():
            anomalies.append(f"La date d'intervention {jour} est dans le futur.")
    except ValueError:
        anomalies.append(f"La date « {fiche.date_intervention} » n'est pas une date valide.")

    non_realisees = [op.libelle for op in fiche.operations if not op.realisee]
    if fiche.statut == "terminé" and (non_realisees or fiche.pieces_manquantes):
        anomalies.append("Statut « terminé » alors qu'une opération n'est pas réalisée ou qu'une pièce manque.")

    return anomalies
