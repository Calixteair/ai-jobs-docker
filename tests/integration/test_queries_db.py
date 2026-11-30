"""KPI de app/queries.py recoupés avec pandas, sur la vraie base (issue #25).

La base est celle démarrée par `make db-up`, jointe en TCP depuis pytest comme le fera
l'application : DB_TEST_HOST / DB_TEST_PORT (127.0.0.1:3307 en local, hôte « docker »
en CI Jenkins), identifiants de l'utilisateur applicatif lus dans le conteneur.
Référence : les mêmes indicateurs calculés par pandas sur les tables du nettoyage.
"""

import os
import subprocess

import cleaning
import db
import pandas as pd
import pytest
import queries
from queries import Filters

pytestmark = pytest.mark.integration

COMPOSE = ["docker", "compose", "-f", "compose.yaml", "-f", "compose.test.yaml"]


def container_env(name: str) -> str:
    return subprocess.run(
        [*COMPOSE, "exec", "-T", "db", "printenv", name],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


@pytest.fixture(scope="module")
def engine():
    # Même chemin que l'application : configuration lue par db.py, moteur SQLAlchemy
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


@pytest.fixture(scope="module")
def jobs() -> pd.DataFrame:
    tables, _ = cleaning.clean(pd.read_csv(cleaning.DEFAULT_CSV))
    return tables["jobs"]


def expected_kpis(jobs: pd.DataFrame, filters: Filters) -> dict[str, float]:
    """Calcul pandas de référence : on filtre le DataFrame, puis on agrège."""
    keep = pd.Series(True, index=jobs.index)
    for name, column in queries.FILTER_COLUMNS.items():
        values = getattr(filters, name)
        if values:
            keep &= jobs[column].isin(values)
    selected = jobs[keep]
    return {
        "nb_offres": len(selected),
        "salaire_moyen": selected["annual_salary_usd"].mean(),
        "salaire_median": selected["annual_salary_usd"].median(),
        "demand_score_moyen": selected["demand_score"].mean(),
    }


def assert_kpis_match(engine, jobs, filters: Filters):
    with engine.connect() as conn:
        result = queries.kpis(conn, filters).iloc[0]
    expected = expected_kpis(jobs, filters)
    assert result["nb_offres"] == expected["nb_offres"], filters
    for column in queries.KPI_COLUMNS[1:]:
        # Valeurs non arrondies des deux côtés : égales aux erreurs de calcul flottant près
        assert result[column] == pytest.approx(expected[column], rel=1e-9, nan_ok=True), (
            column,
            filters,
        )


def test_kpis_without_filter(engine, jobs):
    assert_kpis_match(engine, jobs, Filters())
    with engine.connect() as conn:
        assert queries.kpis(conn, Filters()).iloc[0]["nb_offres"] == 1500


@pytest.mark.parametrize("name", list(queries.FILTER_COLUMNS))
def test_each_value_of_each_filter(engine, jobs, name):
    # Chaque filtre seul, pour chacune de ses valeurs (14 pays, 25 métiers…) : 70 requêtes
    column = queries.FILTER_COLUMNS[name]
    for value in sorted(jobs[column].unique()):
        assert_kpis_match(engine, jobs, Filters(**{name: [value]}))


@pytest.mark.parametrize(
    "filters",
    [
        Filters(countries=["USA", "UK", "Germany"]),
        Filters(countries=["USA"], remote_work=["Hybrid"]),
        Filters(experience_levels=["Lead (10+ yrs)"], industries=["Finance"]),
        Filters(
            countries=["France", "Germany", "Netherlands"],
            experience_levels=["Entry (0-2 yrs)", "Mid (3-5 yrs)"],
            remote_work=["Fully Remote", "Hybrid"],
        ),
        Filters(job_categories=["AI Engineering"], job_titles=["LLM Engineer", "Prompt Engineer"]),
        # Les 6 filtres à la fois
        Filters(
            countries=["USA", "India"],
            experience_levels=["Senior (6-9 yrs)", "Lead (10+ yrs)"],
            industries=["Finance", "Healthcare", "Technology"],
            remote_work=["Hybrid", "On-site"],
            job_categories=["AI Engineering", "Data Science"],
            job_titles=["LLM Engineer", "Data Scientist", "AI Engineer"],
        ),
    ],
    ids=[
        "trois_pays",
        "pays_et_mode",
        "niveau_et_secteur",
        "trois_filtres_multi",
        "categorie_et_metiers",
        "six_filtres",
    ],
)
def test_combined_filters(engine, jobs, filters):
    assert_kpis_match(engine, jobs, filters)


def test_no_matching_job(engine, jobs):
    # Métier qui n'existe pas dans cette catégorie : aucune offre, moyennes vides
    filters = Filters(job_categories=["Governance"], job_titles=["LLM Engineer"])
    with engine.connect() as conn:
        result = queries.kpis(conn, filters).iloc[0]
    assert result["nb_offres"] == 0
    assert result[queries.KPI_COLUMNS[1:]].isna().all()
    assert expected_kpis(jobs, filters)["nb_offres"] == 0
