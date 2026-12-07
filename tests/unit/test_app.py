"""Tests de l'interface (app/app.py) avec streamlit.testing, sans MySQL.

La base est remplacée par une petite table jobs SQLite en mémoire : les requêtes de
queries.py s'y exécutent réellement, les KPI affichés se vérifient donc à la main.
"""

from pathlib import Path

import db
import pytest
import streamlit as st
from sqlalchemy import create_engine, text
from sqlalchemy.pool import StaticPool
from streamlit.testing.v1 import AppTest

APP = str(Path(__file__).resolve().parents[2] / "app" / "app.py")
CONFIG = db.DbConfig(
    host="db",
    port=3306,
    database="ai_jobs",
    user="ai_jobs_app",
    password="secret-de-test",
    connect_retries=1,
    retry_delay_s=0,
)

# Colonnes lues par les filtres et les KPI (experience_rank : tri des niveaux d'expérience)
COLUMNS = (
    "job_id",
    "country",
    "experience_level",
    "experience_rank",
    "industry",
    "remote_work",
    "job_category",
    "job_title",
    "annual_salary_usd",
    "demand_score",
)
ROWS = [
    (
        "J1",
        "USA",
        "Entry (0-2 yrs)",
        1,
        "Finance",
        "Hybrid",
        "AI Engineering",
        "LLM Engineer",
        200000,
        90,
    ),
    (
        "J2",
        "USA",
        "Lead (10+ yrs)",
        4,
        "Healthcare",
        "On-site",
        "Data Science",
        "Data Scientist",
        330000,
        70,
    ),
    (
        "J3",
        "France",
        "Entry (0-2 yrs)",
        1,
        "Finance",
        "Fully Remote",
        "AI Engineering",
        "AI Engineer",
        100000,
        80,
    ),
    (
        "J4",
        "India",
        "Mid (3-5 yrs)",
        2,
        "Retail",
        "Hybrid",
        "Governance",
        "AI Ethics Officer",
        150000,
        60,
    ),
]

NBSP = "\N{NO-BREAK SPACE}"


def memory_engine():
    # StaticPool : une seule connexion, partagée avec le fil d'exécution du script Streamlit
    # (sinon chaque fil ouvrirait sa propre base en mémoire, vide).
    engine = create_engine(
        "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    engine.connect().close()  # renseigne la version du serveur
    return engine


SKILLS = [(1, "Python"), (2, "SQL")]
# Python : J1, J2, J3 ; SQL : J1 ; J4 ne demande aucune compétence
JOB_SKILLS = [("J1", 1), ("J1", 2), ("J2", 1), ("J3", 1)]


@pytest.fixture
def engine():
    """Base en mémoire avec quatre offres et deux compétences."""
    engine = memory_engine()
    with engine.begin() as conn:
        conn.execute(text(f"CREATE TABLE jobs ({', '.join(COLUMNS)})"))
        conn.execute(
            text(f"INSERT INTO jobs VALUES ({', '.join(':' + c for c in COLUMNS)})"),
            [dict(zip(COLUMNS, row, strict=True)) for row in ROWS],
        )
        conn.execute(text("CREATE TABLE skills (skill_id, name)"))
        conn.execute(
            text("INSERT INTO skills VALUES (:i, :n)"), [{"i": i, "n": n} for i, n in SKILLS]
        )
        conn.execute(text("CREATE TABLE job_skills (job_id, skill_id)"))
        conn.execute(
            text("INSERT INTO job_skills VALUES (:j, :s)"),
            [{"j": j, "s": s} for j, s in JOB_SKILLS],
        )
    return engine


@pytest.fixture
def connected(monkeypatch, engine):
    monkeypatch.setattr(db, "connect", lambda: (engine, CONFIG))


@pytest.fixture(autouse=True)
def clear_connection_cache():
    st.cache_resource.clear()
    yield
    st.cache_resource.clear()


def run_app() -> AppTest:
    return AppTest.from_file(APP, default_timeout=30).run()


def kpi_values(at: AppTest) -> dict[str, str]:
    return {metric.label: metric.value for metric in at.metric}


def select(at: AppTest, name: str, *values: str) -> AppTest:
    return at.sidebar.multiselect(key=f"filter_{name}").set_value(list(values)).run()


def chart_titles(at: AppTest) -> list[str]:
    """Titres des graphiques (titres de niveau 4), dans l'ordre d'affichage."""
    return [m.value.removeprefix("#### ") for m in at.markdown if m.value.startswith("#### ")]


def table_under(at: AppTest, title: str):
    """Tableau « Voir les données » du graphique `title`."""
    return at.dataframe[chart_titles(at).index(title)].value


# --------------------------------------------------------------------------- #
# Connexion
# --------------------------------------------------------------------------- #


def test_connected_app_shows_status(connected):
    at = run_app()

    assert not at.exception
    assert not at.error
    assert "Base connectée" in at.sidebar.success[0].value
    assert CONFIG.password not in str(at.sidebar)


def test_unavailable_database_shows_message_and_retry(monkeypatch):
    def unavailable():
        raise db.DatabaseUnavailable("La base n'a pas répondu après 1 tentative(s).")

    monkeypatch.setattr(db, "connect", unavailable)

    at = run_app()

    assert not at.exception
    assert "Base de données injoignable" in at.error[0].value
    assert at.button[0].label == "Réessayer"


def test_retry_reconnects_once_database_is_back(monkeypatch, engine):
    calls = []

    def flaky():
        calls.append(1)
        if len(calls) == 1:
            raise db.DatabaseUnavailable("indisponible")
        return engine, CONFIG

    monkeypatch.setattr(db, "connect", flaky)

    at = run_app()
    at.button[0].click().run()

    assert not at.error
    assert "Base connectée" in at.sidebar.success[0].value


def test_missing_configuration_is_explained(monkeypatch):
    def misconfigured():
        raise db.DatabaseConfigError("Variable(s) d'environnement manquante(s) : DB_USER.")

    monkeypatch.setattr(db, "connect", misconfigured)

    at = run_app()

    assert not at.exception
    assert "Configuration incomplète" in at.error[0].value


def test_unreadable_data_shows_message_and_reconnects_on_retry(monkeypatch):
    """Base joignable mais sans table jobs : message lisible, puis nouvelle connexion."""
    calls = []

    def connect():
        calls.append(1)
        return memory_engine(), CONFIG

    monkeypatch.setattr(db, "connect", connect)

    at = run_app()

    assert not at.exception
    assert "Lecture des données impossible" in at.error[0].value
    assert not at.metric

    at.button[0].click().run()

    assert len(calls) == 2  # la connexion n'est pas restée en cache


# --------------------------------------------------------------------------- #
# Filtres (issue #28)
# --------------------------------------------------------------------------- #


def test_filters_offer_the_values_found_in_the_database(connected):
    at = run_app()

    filters = {widget.label: widget.options for widget in at.sidebar.multiselect}
    assert filters == {
        "Pays": ["France", "India", "USA"],
        # De Entry à Lead (experience_rank), pas l'ordre alphabétique
        "Niveau d'expérience": ["Entry (0-2 yrs)", "Mid (3-5 yrs)", "Lead (10+ yrs)"],
        "Secteur": ["Finance", "Healthcare", "Retail"],
        # Ordre alphabétique sous SQLite ; MySQL suit l'ordre de l'ENUM (On-site en premier)
        "Mode de travail": ["Fully Remote", "Hybrid", "On-site"],
        "Catégorie de métier": ["AI Engineering", "Data Science", "Governance"],
        "Métier": ["AI Engineer", "AI Ethics Officer", "Data Scientist", "LLM Engineer"],
    }
    assert all(widget.value == [] for widget in at.sidebar.multiselect)


def test_reset_button_clears_every_filter(connected):
    at = run_app()
    select(at, "countries", "USA")
    select(at, "remote_work", "Hybrid")
    assert kpi_values(at)["Offres"] == "1"

    at.sidebar.button[0].click().run()

    assert all(widget.value == [] for widget in at.sidebar.multiselect)
    assert kpi_values(at)["Offres"] == "4"


# --------------------------------------------------------------------------- #
# KPI (issue #29)
# --------------------------------------------------------------------------- #


def test_kpis_cover_every_job_when_no_filter_is_set(connected):
    at = run_app()

    assert not at.exception
    assert not at.warning
    assert kpi_values(at) == {
        "Offres": "4",
        "Salaire annuel moyen": f"195{NBSP}000{NBSP}$",  # (200 + 330 + 100 + 150) k / 4
        "Salaire annuel médian": f"175{NBSP}000{NBSP}$",  # milieu de 150 k et 200 k
        "Score de demande moyen": f"75,0{NBSP}/{NBSP}100",  # (90 + 70 + 80 + 60) / 4
    }


def test_kpis_follow_a_filter(connected):
    at = run_app()

    select(at, "countries", "USA")

    assert kpi_values(at) == {
        "Offres": "2",
        "Salaire annuel moyen": f"265{NBSP}000{NBSP}$",
        "Salaire annuel médian": f"265{NBSP}000{NBSP}$",
        "Score de demande moyen": f"80,0{NBSP}/{NBSP}100",
    }


def test_values_of_one_filter_are_alternatives(connected):
    at = run_app()

    select(at, "countries", "France", "India")

    assert kpi_values(at)["Offres"] == "2"
    assert kpi_values(at)["Salaire annuel moyen"] == f"125{NBSP}000{NBSP}$"


def test_filters_are_combined(connected):
    at = run_app()

    select(at, "countries", "USA")
    select(at, "experience_levels", "Lead (10+ yrs)")

    assert kpi_values(at)["Offres"] == "1"
    assert kpi_values(at)["Salaire annuel médian"] == f"330{NBSP}000{NBSP}$"


def test_no_matching_job_is_explained_without_numbers(connected):
    at = run_app()

    select(at, "countries", "France")
    select(at, "remote_work", "On-site")

    assert not at.exception
    assert "Aucune offre" in at.warning[0].value
    assert kpi_values(at) == {
        "Offres": "0",
        "Salaire annuel moyen": "—",
        "Salaire annuel médian": "—",
        "Score de demande moyen": "—",
    }


# --------------------------------------------------------------------------- #
# Visualisations (issue #30) : les figures elles-mêmes sont testées dans test_charts.py
# --------------------------------------------------------------------------- #

BY_JOB = "Quels métiers paient le plus ?"
BY_COUNTRY = "Où les salaires sont-ils les plus élevés ?"
REMOTE_WORK = "Sur site, hybride ou à distance ?"
SKILLS_CHART = "Quelles compétences sont les plus demandées ?"
BY_EXPERIENCE = "Combien l'expérience rapporte-t-elle ?"


def test_five_charts_are_drawn_each_with_its_data_table(connected):
    at = run_app()

    assert not at.exception
    assert chart_titles(at) == [BY_JOB, BY_COUNTRY, REMOTE_WORK, SKILLS_CHART, BY_EXPERIENCE]
    assert len(at.get("plotly_chart")) == 5
    assert len(at.dataframe) == 5


def test_charts_follow_the_filters(connected):
    at = run_app()

    select(at, "countries", "USA")  # J1 (Hybrid, 200 k) et J2 (On-site, 330 k)

    by_country = table_under(at, BY_COUNTRY)
    assert by_country.to_dict("records") == [
        {
            "Pays": "USA",
            "Offres": 2,
            "Salaire moyen ($)": 265000,
            "Salaire médian ($)": 265000,
            "Salaire min ($)": 200000,
            "Salaire max ($)": 330000,
        }
    ]
    modes = table_under(at, REMOTE_WORK)
    assert dict(zip(modes["Mode de travail"], modes["Part des offres (%)"], strict=True)) == {
        "Hybrid": 50,
        "On-site": 50,
    }


def test_experience_levels_stay_in_career_order(connected):
    at = run_app()

    levels = table_under(at, BY_EXPERIENCE)["Niveau d'expérience"]

    assert list(levels) == ["Entry (0-2 yrs)", "Mid (3-5 yrs)", "Lead (10+ yrs)"]


def test_table_values_are_rounded_for_display(connected):
    at = run_app()

    select(at, "countries", "USA", "France")  # J1, J2, J3 : SQL demandé par 1 offre sur 3

    assert table_under(at, SKILLS_CHART).to_dict("records") == [
        {"Compétence": "Python", "Offres": 3, "Part des offres (%)": 100.0},
        {"Compétence": "SQL", "Offres": 1, "Part des offres (%)": 33.3},
    ]


def test_no_chart_when_no_job_matches(connected):
    at = run_app()

    select(at, "countries", "France")
    select(at, "remote_work", "On-site")

    assert not at.exception
    assert chart_titles(at) == []
    assert not at.get("plotly_chart")
    assert not at.dataframe


def test_chart_without_data_says_so(connected):
    """J4 ne demande aucune compétence : rien à tracer, mais les autres graphiques restent."""
    at = run_app()

    select(at, "countries", "India")

    assert not at.exception
    assert len(at.get("plotly_chart")) == 4
    assert any("Aucune donnée à afficher" in info.value for info in at.info)
