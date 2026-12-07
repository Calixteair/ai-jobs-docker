"""Tests unitaires de queries.dataset_overview (page d'accueil, issue #27).

Petite base SQLite en mémoire. Le recoupement avec pandas sur les vraies données est
dans tests/integration/test_presentation_db.py.
"""

import pytest
import queries
from sqlalchemy import create_engine, text

JOBS = [
    ("J1", "LLM Engineer", "USA", "2025-11"),
    ("J2", "Data Scientist", "USA", "2026-01"),
    ("J3", "LLM Engineer", "Global", "2026-03"),
]
SKILLS = [(1, "Python"), (2, "SQL"), (3, "Cloud"), (4, "RAG")]


@pytest.fixture
def conn():
    engine = create_engine("sqlite://")
    with engine.begin() as c:
        c.execute(text("CREATE TABLE jobs (job_id, job_title, country, posting_period)"))
        c.execute(text("CREATE TABLE skills (skill_id, name)"))
    with engine.connect() as c:
        yield c


def fill(conn) -> None:
    conn.execute(
        text("INSERT INTO jobs VALUES (:i, :t, :c, :p)"),
        [{"i": i, "t": t, "c": c, "p": p} for i, t, c, p in JOBS],
    )
    conn.execute(text("INSERT INTO skills VALUES (:i, :n)"), [{"i": i, "n": n} for i, n in SKILLS])


def test_overview_counts_jobs_titles_countries_and_skills(conn):
    fill(conn)

    result = queries.dataset_overview(conn)

    assert result.to_dict("records") == [
        {
            "nb_offres": 3,
            "nb_metiers": 2,
            "nb_pays": 2,  # USA et « Global »
            "nb_competences": 4,
            "periode_debut": "2025-11",
            "periode_fin": "2026-03",
        }
    ]


def test_overview_of_an_empty_database_has_no_period(conn):
    row = queries.dataset_overview(conn).iloc[0]

    assert row["nb_offres"] == 0
    assert row["nb_competences"] == 0
    assert row["periode_debut"] is None
