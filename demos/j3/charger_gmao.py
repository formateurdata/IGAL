# /// script
# requires-python = ">=3.10"
# dependencies = ["psycopg[binary]>=3.2"]
# ///
"""Jour 3 : charge la GMAO fictive dans Postgres, la veille des démos.

  uv run charger_gmao.py

- exécute demos/donnees/gmao.sql : le schéma gmao, ses quatre tables et leurs lignes ;
- crée le rôle assistant_lecture, qui ne peut que lire ce schéma : c'est l'identité de
  service de l'assistant (slide S20) ;
- vérifie que ce rôle lit les tables et qu'une écriture lui est refusée.

Postgres : `docker compose --profile j3 up -d` dans demos/. Adresses lues dans demos/.env :
  PG_URL            le compte administrateur (par défaut celui de docker-compose.yml)
  GMAO_MOT_DE_PASSE le mot de passe du rôle assistant_lecture (par défaut : lecture-seule)
Relancer le script remet la GMAO dans son état du 20 novembre 2026.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from commun import DONNEES, GRAS, NORMAL, charger_env, cible_locale, erreur, tableau, titre  # noqa: E402

ROLE = "assistant_lecture"


def main() -> None:
    charger_env()
    import psycopg
    from psycopg import sql

    admin = os.environ.get("PG_URL", "postgresql://igal:igal@localhost:5432/igal")
    cible_locale(admin, "Remettre le schéma gmao à zéro")
    mot_de_passe = os.environ.get("GMAO_MOT_DE_PASSE", "lecture-seule")
    try:
        connexion = psycopg.connect(admin, autocommit=True, connect_timeout=5)
    except psycopg.OperationalError as e:
        erreur(f"Postgres ne répond pas ({e}).\nLancez : docker compose --profile j3 up -d")

    titre("1. Le schéma gmao et ses lignes")
    with connexion:
        connexion.execute((DONNEES / "gmao.sql").read_text(encoding="utf-8"))
        existe = connexion.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (ROLE,)).fetchone()
        creer = "ALTER ROLE {} WITH LOGIN PASSWORD {}" if existe else "CREATE ROLE {} WITH LOGIN PASSWORD {}"
        connexion.execute(sql.SQL(creer).format(sql.Identifier(ROLE), sql.Literal(mot_de_passe)))
        base = connexion.info.dbname
        for ordre in (
            "GRANT CONNECT ON DATABASE {base} TO {role}",
            "GRANT USAGE ON SCHEMA gmao TO {role}",
            "GRANT SELECT ON ALL TABLES IN SCHEMA gmao TO {role}",
            "ALTER ROLE {role} SET search_path = gmao",
        ):
            connexion.execute(sql.SQL(ordre).format(base=sql.Identifier(base), role=sql.Identifier(ROLE)))
        lignes = [[t, connexion.execute(sql.SQL("SELECT count(*) FROM gmao.{}").format(sql.Identifier(t))).fetchone()[0]]
                  for t in ("rames", "lots", "ordres_travail", "capteurs_poses")]
    tableau(["Table", "Lignes"], lignes)

    titre(f"2. Le rôle {ROLE}, en lecture seule")
    url = psycopg.conninfo.make_conninfo(admin, user=ROLE, password=mot_de_passe)
    with psycopg.connect(url, autocommit=True) as lecteur:
        rame = lecteur.execute(
            "SELECT o.ordre_travail, o.statut, c.essieu, c.lot FROM ordres_travail o "
            "JOIN capteurs_poses c ON c.rame = o.rame "
            "WHERE o.rame = 12 AND o.statut <> 'terminé' AND c.lot = '2025-11'").fetchone()
        print(f"Lecture : rame 12, {rame[0]} {rame[1]}, capteur de l'essieu {rame[2]} du lot {rame[3]}")
        try:
            lecteur.execute("UPDATE ordres_travail SET statut = 'terminé' WHERE ordre_travail = 'OT-2026-0871'")
            erreur(f"le rôle {ROLE} a pu écrire : vérifiez les droits du schéma gmao.")
        except psycopg.errors.InsufficientPrivilege as e:
            print(f"Écriture refusée, comme prévu : {str(e).strip()}")

    print(f"\n{GRAS}GMAO prête.{NORMAL} Connexion de l'assistant : "
          f"{psycopg.conninfo.make_conninfo(admin, user=ROLE, password='***')}")


if __name__ == "__main__":
    main()
