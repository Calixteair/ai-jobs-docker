"""Fixtures communes aux tests d'intégration de app/queries.py (issues #25, #26).

La base est celle démarrée par `make db-up`, jointe en TCP depuis pytest comme le fera
l'application : DB_TEST_HOST / DB_TEST_PORT (127.0.0.1:3307 en local, hôte « docker »
en CI Jenkins), identifiants de l'utilisateur applicatif lus dans le conteneur.
Référence des calculs : les tables produites par le nettoyage, filtrées avec pandas.
"""

import os
import subprocess
from collections.abc import Callable

import cleaning
import db
import pandas as pd
import pytest
import queries
from queries import Filters

COMPOSE = ["docker", "compose", "-f", "compose.yaml", "-f", "compose.test.yaml"]


def container_env(name: str) -> str:
    """Variable d'environnement du conteneur de la base (identifiants de l'utilisateur applicatif).

    Sans Docker ou sans base démarrée, le test échoue avec un message qui dit quoi faire.
    Échec plutôt que pytest.skip : en CI, des tests d'intégration sautés en silence
    laisseraient passer une base absente pour une base valide.
    """
    command = [*COMPOSE, "exec", "-T", "db", "printenv", name]
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=60)
    except FileNotFoundError:
        pytest.fail(
            "Docker est introuvable : installez-le ou lancez Docker Desktop.", pytrace=False
        )
    except subprocess.TimeoutExpired:
        pytest.fail("Docker ne répond pas (60 s) : vérifiez que le démon tourne.", pytrace=False)
    if result.returncode != 0 or not result.stdout.strip():
        pytest.fail(
            f"Impossible de lire {name} dans le conteneur de la base : est-elle démarrée ?"
            f" Lancer « make db-up » (ou « make test-int », qui la démarre).\n"
            f"docker compose : {result.stderr.strip() or 'variable vide'}",
            pytrace=False,
        )
    return result.stdout.strip()


@pytest.fixture(scope="session")
def engine():
    """Moteur SQLAlchemy créé par db.py, comme dans l'application."""
    config = db.load_config(
        {
            "DB_HOST": os.environ.get("DB_TEST_HOST", "127.0.0.1"),
            "DB_PORT": os.environ.get("DB_TEST_PORT", "3307"),
            "DB_NAME": container_env("MYSQL_DATABASE"),
            "DB_USER": container_env("MYSQL_USER"),
            "DB_PASSWORD": container_env("MYSQL_PASSWORD"),
        }
    )
    engine = db.create_db_engine(config)
    yield engine
    engine.dispose()


@pytest.fixture(scope="session")
def tables() -> dict[str, pd.DataFrame]:
    """jobs, skills et job_skills tels que le nettoyage les produit (et l'image les importe)."""
    produced, _ = cleaning.clean(pd.read_csv(cleaning.DEFAULT_CSV))
    return produced


@pytest.fixture(scope="session")
def apply_filters() -> Callable[[pd.DataFrame, Filters], pd.DataFrame]:
    """Les offres retenues par des filtres, calculées par pandas (référence indépendante du SQL)."""

    def apply(jobs: pd.DataFrame, filters: Filters) -> pd.DataFrame:
        keep = pd.Series(True, index=jobs.index)
        for name, column in queries.FILTER_COLUMNS.items():
            values = getattr(filters, name)
            if values:
                keep &= jobs[column].isin(values)
        return jobs[keep]

    return apply
