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
    return subprocess.run(
        [*COMPOSE, "exec", "-T", "db", "printenv", name],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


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
