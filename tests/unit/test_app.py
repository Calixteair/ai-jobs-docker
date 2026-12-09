"""Tests de l'interface (app/app.py) avec streamlit.testing, sans MySQL.

La base est remplacée par une petite table jobs SQLite en mémoire : les requêtes de
queries.py s'y exécutent réellement, les KPI affichés se vérifient donc à la main.
"""

import json
import logging
import re
from pathlib import Path

import analyses
import assistant
import db
import httpx
import llm
import pytest
import queries
import streamlit as st
from sqlalchemy import create_engine, event, text
from sqlalchemy.exc import OperationalError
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

# Colonnes lues par les filtres, les KPI et les analyses (experience_rank : tri des niveaux)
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
    "ai_salary_premium_pct",
    "is_llm_role",
    "posting_period",
)
# Un seul rôle LLM : J1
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
        8.0,
        1,
        "2025-11",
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
        12.0,
        0,
        "2026-01",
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
        10.0,
        0,
        "2026-02",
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
        11.0,
        0,
        "2026-03",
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


@pytest.fixture
def statements(engine):
    """Requêtes SQL envoyées à la base, sans le SELECT 1 du contrôle de connexion."""
    seen = []

    @event.listens_for(engine, "before_cursor_execute")
    def record(conn, cursor, statement, parameters, context, executemany):
        if statement.strip() != "SELECT 1":
            seen.append(statement)

    return seen


@pytest.fixture(autouse=True)
def no_real_gateway(monkeypatch):
    """Sans fausse gateway, l'état des backends vise un port fermé : jamais un vrai service."""
    monkeypatch.setenv("LLM_GATEWAY_URL", "http://127.0.0.1:9")
    monkeypatch.delenv("LLM_MODE", raising=False)
    monkeypatch.delenv("AI_ENABLED", raising=False)


@pytest.fixture(autouse=True)
def clear_caches():
    """Connexion et résultats en cache ne passent pas d'un test à l'autre."""
    st.cache_resource.clear()
    st.cache_data.clear()
    yield
    st.cache_resource.clear()
    st.cache_data.clear()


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


def page_text(at: AppTest) -> str:
    """Tout le texte Markdown de la page."""
    return "\n".join(m.value for m in at.markdown)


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
    assert "L'application reste disponible" in at.error[0].value
    assert at.button[0].label == "Réessayer"
    # État de la connexion dans la barre latérale : KO
    assert "Base non connectée" in at.sidebar.error[0].value
    assert not at.sidebar.success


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
    assert "Base non connectée" in at.sidebar.error[0].value


def test_database_that_stops_answering_is_reported_at_the_next_display(
    monkeypatch, connected, statements, caplog
):
    """MySQL arrêté après le démarrage : ni « Base connectée », ni résultats du cache."""
    at = run_app()
    first_display = len(statements)

    monkeypatch.setattr(db, "is_alive", lambda engine: False)
    at.run()

    assert not at.exception
    assert "Base de données injoignable" in at.error[0].value
    assert "Base non connectée" in at.sidebar.error[0].value
    assert not at.sidebar.success
    assert not at.metric
    assert "ne répond plus" in caplog.text  # trace dans les logs

    monkeypatch.setattr(db, "is_alive", lambda engine: True)
    at.button[0].click().run()

    assert not at.error
    assert kpi_values(at)["Offres"] == "4"
    # Tout est relu dans la base : les résultats d'avant la coupure ont été oubliés
    assert len(statements) == 2 * first_display


def test_status_turns_to_disconnected_when_a_later_query_fails(monkeypatch, connected):
    """La base lâche après l'affichage de « Base connectée » : l'état est remplacé."""

    def kpis(conn, filters):
        raise OperationalError("SELECT …", {}, ConnectionError("connexion coupée"))

    monkeypatch.setattr(queries, "kpis", kpis)

    at = run_app()

    assert not at.exception
    assert "Lecture des données impossible" in at.error[0].value
    assert "Base non connectée" in at.sidebar.error[0].value
    assert not at.sidebar.success  # jamais les deux états à la fois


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

    at.sidebar.button(key="reset_filters").click().run()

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
    charts_shown = chart_titles(at)[:5]  # les titres suivants sont ceux des analyses
    assert charts_shown == [BY_JOB, BY_COUNTRY, REMOTE_WORK, SKILLS_CHART, BY_EXPERIENCE]
    assert all(not table_under(at, title).empty for title in charts_shown)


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
    assert "Analyses originales" not in [subheader.value for subheader in at.subheader]


def test_chart_without_data_says_so(connected):
    """J4 ne demande aucune compétence : rien à tracer, mais les autres graphiques restent."""
    at = run_app()

    select(at, "countries", "India")

    assert not at.exception
    assert len(at.get("plotly_chart")) == 5  # quatre graphiques sur cinq, et l'analyse n°1
    assert any("Aucune donnée à afficher" in info.value for info in at.info)


# --------------------------------------------------------------------------- #
# Analyses originales (issues #41, #42, #43) : les phrases d'interprétation sont
# testées dans test_analyses.py, les requêtes dans test_queries_analyses.py
# --------------------------------------------------------------------------- #

LLM_QUESTION = "1. Les rôles LLM sont-ils mieux payés que les autres ?"
SKILL_QUESTION = "2. Quelles compétences vont avec les meilleurs salaires ?"
READING_BLOCKS = (
    "**Données.**",
    "**Traitement.**",
    "**Interprétation**",
    "**À lire avec prudence**",
)


@pytest.fixture
def low_skill_threshold(monkeypatch):
    """Avec quatre offres, aucune compétence n'atteint le seuil réel de l'analyse n°2."""
    monkeypatch.setattr(analyses, "MIN_SKILL_OFFERS", 1)


def test_two_analyses_follow_the_charts(connected, low_skill_threshold):
    at = run_app()

    assert not at.exception
    assert "Analyses originales" in [subheader.value for subheader in at.subheader]
    assert chart_titles(at)[5:] == [LLM_QUESTION, SKILL_QUESTION]
    # Cinq graphiques et deux analyses, chacun avec son tableau de données
    assert len(at.get("plotly_chart")) == 7
    assert len(at.dataframe) == 7


def test_each_analysis_separates_data_method_and_interpretation(connected, low_skill_threshold):
    """Issue #43 : données, traitement, interprétation et réserves dans des blocs distincts."""
    text = page_text(run_app())

    for block in READING_BLOCKS:
        assert text.count(block) == 2, block
    assert "**Limites communes aux deux analyses**" in text


def test_llm_analysis_compares_llm_roles_with_the_other_roles(connected):
    at = run_app()

    # J1 (200 k, prime 8 %) contre J2, J3 et J4 (193 333 $ en moyenne, prime 11 %)
    text = page_text(at)
    assert f"4{NBSP}offres retenues par les filtres, dont 1{NBSP}rôle LLM" in text
    assert f"**200{NBSP}000{NBSP}\\$**, contre **193{NBSP}333{NBSP}\\$**" in text
    assert f"**+3,4{NBSP}%**" in text
    assert "pourtant plus faible" in text
    assert table_under(at, LLM_QUESTION).to_dict("records") == [
        {
            "Niveau d'expérience": level,
            "Type de rôle": role,
            "Offres": 1,
            "Salaire moyen ($)": salary,
            "Prime IA moyenne (%)": premium,
        }
        for level, role, salary, premium in (
            ("Entry (0-2 yrs)", "Autres rôles", 100000, 10.0),
            ("Entry (0-2 yrs)", "Rôles LLM", 200000, 8.0),
            ("Mid (3-5 yrs)", "Autres rôles", 150000, 11.0),
            ("Lead (10+ yrs)", "Autres rôles", 330000, 12.0),
        )
    ]


def test_dollar_amounts_are_not_read_as_formulas(connected, low_skill_threshold):
    """Streamlit affiche comme une formule ce qui est entre deux « $ » non échappés."""
    text = page_text(run_app())

    assert "\\$" in text  # les analyses citent des montants
    assert not re.search(r"(?<!\\)\$", text)


def test_llm_analysis_follows_the_filters(connected):
    at = run_app()

    select(at, "experience_levels", "Entry (0-2 yrs)")  # J1 (LLM, 200 k) et J3 (100 k)

    assert f"**+100,0{NBSP}%**" in page_text(at)


def test_llm_analysis_says_when_only_one_kind_of_role_is_left(connected):
    at = run_app()

    select(at, "job_titles", "LLM Engineer")

    assert not at.exception
    assert "un seul type de rôle" in page_text(at)
    assert f"1{NBSP}offre retenue par les filtres, dont 1{NBSP}rôle LLM" in page_text(at)


def test_skill_analysis_drops_skills_asked_by_too_few_jobs(connected):
    """Seuil réel : dix offres au moins. Python n'en a que trois, rien n'est comparé."""
    at = run_app()

    assert not at.exception
    text = page_text(at)
    assert "au moins 10 offres sont gardées : il en reste 0." in text
    assert "Moins de deux compétences sont demandées par au moins 10 offres" in text
    assert len(at.get("plotly_chart")) == 6  # l'analyse n°2 n'a pas de graphique


def test_skill_analysis_compares_each_skill_with_the_mean_salary(connected, low_skill_threshold):
    at = run_app()

    # Salaire moyen des quatre offres : 195 k. Python = J1, J2, J3 (210 k) ; SQL = J1 (200 k)
    assert table_under(at, SKILL_QUESTION).to_dict("records") == [
        {
            "Compétence": "Python",
            "Offres": 3,
            "Salaire moyen ($)": 210000,
            "Écart à la moyenne (%)": 7.7,
        },
        {
            "Compétence": "SQL",
            "Offres": 1,
            "Salaire moyen ($)": 200000,
            "Écart à la moyenne (%)": 2.6,
        },
    ]
    text = page_text(at)
    assert "**Python** est associée au salaire moyen le plus élevé" in text
    assert f"**+7,7{NBSP}%**" in text


# --------------------------------------------------------------------------- #
# Page d'accueil (issue #27) : contexte, source et limites du dataset
# --------------------------------------------------------------------------- #


def test_home_gives_context_source_and_limits_of_the_dataset(connected):
    text = page_text(run_app())

    for block in ("**Contexte.**", "**Source.**", "**Limites du dataset.**"):
        assert block in text
    assert "ai_jobs_market_2025_2026.csv" in text
    for limit in analyses.DATASET_LIMITS:
        assert limit in text


def test_home_figures_are_read_in_the_database(connected):
    text = page_text(run_app())

    # J1 à J4 : 4 métiers, 3 pays, publiées de 2025-11 à 2026-03 ; 2 compétences
    assert f"**4{NBSP}offres** publiées de novembre{NBSP}2025 à mars{NBSP}2026" in text
    assert f"4{NBSP}métiers, 3{NBSP}pays (« Global » compris) et 2{NBSP}compétences" in text


def test_home_figures_describe_the_whole_dataset_whatever_the_filters(connected):
    at = run_app()

    select(at, "countries", "USA")

    assert kpi_values(at)["Offres"] == "2"
    assert f"**4{NBSP}offres** publiées" in page_text(at)


# --------------------------------------------------------------------------- #
# Cache des requêtes (issue #32)
# --------------------------------------------------------------------------- #


def test_showing_the_same_page_again_does_not_query_the_database(connected, statements):
    at = run_app()
    first_display = len(statements)
    assert first_display > 0

    at.run()

    assert not at.exception
    assert len(statements) == first_display
    assert kpi_values(at)["Offres"] == "4"


def test_cache_key_includes_the_filters(connected, statements):
    at = run_app()
    without_filter = len(statements)

    select(at, "countries", "USA")

    # Nouveaux filtres : nouvelles requêtes, et un résultat différent de celui en cache
    assert len(statements) > without_filter
    assert kpi_values(at)["Offres"] == "2"


def test_filters_already_seen_are_answered_by_the_cache(connected, statements):
    at = run_app()
    select(at, "countries", "USA")
    seen = len(statements)

    select(at, "countries")  # retour à « aucun filtre »
    assert kpi_values(at)["Offres"] == "4"
    select(at, "countries", "USA")
    assert kpi_values(at)["Offres"] == "2"

    assert len(statements) == seen


def test_order_of_the_selected_values_does_not_change_the_cache_key(connected, statements):
    at = run_app()
    select(at, "countries", "USA", "France")
    seen = len(statements)

    select(at, "countries", "France", "USA")

    assert kpi_values(at)["Offres"] == "3"
    assert len(statements) == seen


def test_logs_tell_which_queries_reached_the_database(connected, caplog):
    """Issue #31 : une ligne par requête envoyée à MySQL, une ligne par affichage."""
    caplog.set_level(logging.INFO, logger="app")

    at = run_app()

    first = [record.getMessage() for record in caplog.records if record.name == "app"]
    assert any(message.startswith("Requête kpis exécutée en ") for message in first)
    assert first[-1] == "Page affichée : 4 offre(s), filtres : aucun"

    caplog.clear()
    select(at, "countries", "USA")
    select(at, "countries")

    again = [record.getMessage() for record in caplog.records if record.name == "app"]
    # Nouveaux filtres : des requêtes, puis la ligne de l'affichage. Retour à « aucun
    # filtre » : le cache répond, il ne reste que la ligne de l'affichage.
    assert again[0].startswith("Requête ")
    assert again[-2:] == [
        "Page affichée : 2 offre(s), filtres : {'Pays': ['USA']}",
        "Page affichée : 4 offre(s), filtres : aucun",
    ]


# --------------------------------------------------------------------------- #
# Assistant IA (issues #76, #77) : gateway remplacée par un faux transport
# --------------------------------------------------------------------------- #

DISCLAIMER = "Réponse générée par un modèle de langage, peut contenir des erreurs"


def sse(*texts: str) -> bytes:
    """Réponse en streaming au format OpenAI, telle que la gateway la relaie."""
    events = [{"choices": [{"delta": {"content": text}}]} for text in texts]
    return ("".join(f"data: {json.dumps(e)}\n\n" for e in events) + "data: [DONE]\n\n").encode()


# Réponse de GET /v1/backends : Ollama disponible, OpenRouter configuré
STATUS = {
    "modes": ["auto", "ollama", "openrouter"],
    "ollama": {"available": True, "model": "qwen2.5:0.5b"},
    "openrouter": {"configured": True, "model": "vendor/model", "requests_per_minute": 10},
}
OLLAMA_DOWN = STATUS | {"ollama": {"available": False, "model": "qwen2.5:0.5b"}}


class FakeGateway:
    """Fausse gateway : `gateway(handler, status=…)` rend la liste des générations reçues.

    GET /v1/backends répond `status` (None : la gateway ne répond pas) ; ces requêtes-là
    sont comptées à part, dans `status_requests`.
    """

    def __init__(self, monkeypatch):
        self.monkeypatch = monkeypatch
        self.status_requests: list[httpx.Request] = []

    def __call__(self, handler, status=STATUS) -> list[httpx.Request]:
        received = []

        def record(request):
            if request.url.path == "/v1/backends":
                self.status_requests.append(request)
                if status is None:
                    raise httpx.ConnectError("gateway absente", request=request)
                return httpx.Response(200, json=status)
            received.append(request)
            return handler(request)

        transport = httpx.MockTransport(record)
        self.monkeypatch.setattr(
            llm,
            "make_client",
            lambda config: httpx.Client(transport=transport, base_url="http://gw"),
        )
        return received


@pytest.fixture
def gateway(monkeypatch):
    return FakeGateway(monkeypatch)


def answering(*texts: str, backend: str = "ollama", model: str = "qwen2.5:0.5b"):
    return lambda request: httpx.Response(
        200, content=sse(*texts), headers={"X-LLM-Backend": backend, "X-LLM-Model": model}
    )


def raising(error: type[httpx.TransportError]):
    """Gateway qui ne répond pas : délai dépassé, connexion refusée…"""

    def handler(request):
        raise error("pas de réponse", request=request)

    return handler


def summarize(at: AppTest) -> AppTest:
    return at.button(key="assistant_summary").click().run()


def ask(at: AppTest, question: str) -> AppTest:
    at.text_area(key="assistant_question").input(question)
    return at.button(key="assistant_ask").click().run()


def test_assistant_zone_is_shown_with_its_warning(connected, gateway):
    received = gateway(answering("ok"))

    at = run_app()

    assert "Assistant IA" in [subheader.value for subheader in at.subheader]
    assert any(DISCLAIMER in caption.value for caption in at.caption)
    assert at.button(key="assistant_summary").label == "Résumer la sélection"
    # Rien n'est généré à l'affichage : seulement sur un clic
    assert received == []


def test_summary_is_generated_on_click_from_the_database_results(connected, gateway):
    received = gateway(answering("Les rôles LLM ", "paient **plus** : 200 000 $."))

    at = summarize(run_app())

    assert not at.exception
    assert not at.error
    # Réponse affichée telle quelle : gras et « $ » ne sont pas interprétés
    assert r"Les rôles LLM paient \*\*plus\*\* : 200 000 \$." in page_text(at)
    assert any("via Ollama (qwen2.5:0.5b)" in caption.value for caption in at.caption)
    body = json.loads(received[0].content)
    assert body["model"] == "auto"
    context = body["messages"][1]["content"]
    # Contexte = résultats MySQL des requêtes du dashboard (4 offres de la base de test)
    assert "Filtres actifs : aucun" in context
    assert "LLM Engineer" in context
    assert f"salaire annuel moyen 195{NBSP}000{NBSP}$" in context


def test_summary_follows_the_filters(connected, gateway):
    received = gateway(answering("ok"))

    at = select(run_app(), "countries", "France")
    summarize(at)

    context = json.loads(received[0].content)["messages"][1]["content"]
    assert "Filtres actifs : Pays = France." in context
    assert "Data Scientist" not in context  # offre des USA, hors filtre


def test_answer_stays_without_new_generation_until_filters_change(connected, gateway):
    received = gateway(answering("Réponse gardée."))

    at = summarize(run_app())
    at.run()  # nouvel affichage sans clic

    assert len(received) == 1
    assert "Réponse gardée." in page_text(at)

    select(at, "countries", "USA")
    assert "Réponse gardée." not in page_text(at)
    assert len(received) == 1


def test_free_question_is_sent_with_the_context(connected, gateway):
    received = gateway(answering("La France."))

    at = ask(run_app(), "Quel pays paie le moins ?")

    assert not at.exception
    assert "La France." in page_text(at)
    user = json.loads(received[0].content)["messages"][1]["content"]
    assert "<question>\nQuel pays paie le moins ?\n</question>" in user
    assert "<donnees>" in user


def test_empty_question_is_not_sent(connected, gateway):
    received = gateway(answering("ok"))

    at = ask(run_app(), "   ")

    assert received == []
    assert "Écrivez une question" in at.warning[0].value


def test_generated_text_never_reaches_the_database(connected, gateway, statements):
    """Le modèle ne génère pas de SQL exécuté : sa réponse est seulement affichée."""
    gateway(answering("DROP TABLE jobs; SELECT * FROM skills"))

    at = run_app()
    before = len(statements)
    summarize(at)

    assert len(statements) == before  # résultats déjà en cache, rien d'autre envoyé
    assert kpi_values(at)["Offres"] == "4"


def test_disabled_assistant_sends_no_request(connected, gateway, monkeypatch):
    monkeypatch.setenv("AI_ENABLED", "false")
    received = gateway(answering("ok"))

    at = run_app()

    assert any("Assistant IA désactivé" in info.value for info in at.info)
    assert not [b for b in at.button if b.key == "assistant_summary"]
    assert received == []
    assert kpi_values(at)["Offres"] == "4"  # le reste du dashboard est là


def test_invalid_configuration_is_explained(connected, monkeypatch):
    monkeypatch.setenv("LLM_MODE", "inconnu")

    at = run_app()

    assert not at.exception
    assert "Assistant IA mal configuré" in at.warning[0].value


@pytest.mark.parametrize(
    ("handler", "message"),
    [
        (
            lambda request: httpx.Response(503, json={"error": {"message": "Ollama absent"}}),
            "Assistant IA indisponible",
        ),
        (raising(httpx.ReadTimeout), "pas répondu à temps"),
        (raising(httpx.ConnectError), "injoignable"),
    ],
    ids=["503", "timeout", "gateway-absente"],
)
def test_gateway_errors_are_shown_without_breaking_the_page(connected, gateway, handler, message):
    gateway(handler)

    at = summarize(run_app())

    assert not at.exception
    assert message in at.error[0].value
    # Le reste de la page est toujours là, la base toujours « connectée »
    assert kpi_values(at)["Offres"] == "4"
    assert "Base connectée" in at.sidebar.success[0].value


def test_missing_prompt_is_shown_without_request(connected, gateway, monkeypatch, tmp_path):
    received = gateway(answering("ok"))
    monkeypatch.setattr(assistant, "PROMPT_FILE", tmp_path / "absent.txt")

    at = summarize(run_app())

    assert not at.exception
    assert "Prompt de l'assistant introuvable" in at.error[0].value
    assert received == []


def test_no_assistant_button_when_no_job_matches(connected, gateway):
    at = select(select(run_app(), "countries", "France"), "experience_levels", "Lead (10+ yrs)")

    assert any("rien à résumer" in info.value for info in at.info)
    assert not [b for b in at.button if b.key == "assistant_summary"]


# --------------------------------------------------------------------------- #
# Choix du backend et « via … » : mode choisi par l'utilisateur, état des deux backends
# --------------------------------------------------------------------------- #

MODE_LABELS = ["Ollama, secours OpenRouter", "Ollama seul", "OpenRouter seul"]


def sent_mode(request: httpx.Request) -> str:
    return json.loads(request.content)["model"]


def choose(at: AppTest, mode: str) -> AppTest:
    return at.sidebar.radio(key="llm_mode").set_value(mode).run()


def captions(at: AppTest) -> str:
    return "\n".join(caption.value for caption in at.caption)


def test_backend_selector_and_status_are_in_the_sidebar(connected, gateway):
    gateway(answering("ok"))

    at = run_app()

    radio = at.sidebar.radio(key="llm_mode")
    assert radio.options == MODE_LABELS
    assert radio.value == "auto"
    sidebar = "\n".join(caption.value for caption in at.sidebar.caption)
    assert "Ollama : :green[disponible] (qwen2.5:0.5b)" in sidebar
    assert "OpenRouter : :green[disponible] (vendor/model, 10 requêtes/min au plus)" in sidebar


def test_default_mode_comes_from_the_environment(connected, gateway, monkeypatch):
    monkeypatch.setenv("LLM_MODE", "openrouter")
    received = gateway(answering("ok", backend="openrouter", model="vendor/model"))

    at = summarize(run_app())

    assert at.sidebar.radio(key="llm_mode").value == "openrouter"
    assert sent_mode(received[0]) == "openrouter"


def test_status_is_cached_between_displays(connected, gateway):
    gateway(answering("ok"))

    at = run_app()
    at.run()
    select(at, "countries", "USA")

    assert len(gateway.status_requests) == 1


def test_chosen_mode_applies_to_every_ai_function(connected, gateway):
    received = gateway(answering('{"pays": ["USA"]}'))

    at = choose(run_app(), "ollama")
    at.button(key="ai_explain_by_job").click().run()
    at.button(key="ai_kpi").click().run()
    summarize(at)
    natural(at, "offres aux USA")

    assert [sent_mode(request) for request in received] == ["ollama"] * 4


def test_fallback_to_openrouter_is_said_in_auto_mode(connected, gateway):
    gateway(answering("Réponse.", backend="openrouter", model="vendor/model"), status=OLLAMA_DOWN)

    at = summarize(run_app())

    assert "via OpenRouter (vendor/model) — secours, Ollama indisponible" in captions(at)


def test_openrouter_chosen_is_not_called_a_fallback(connected, gateway):
    gateway(answering("Réponse.", backend="openrouter", model="vendor/model"))

    at = summarize(choose(run_app(), "openrouter"))

    assert "via OpenRouter (vendor/model)." in captions(at)
    assert "secours" not in captions(at)


def test_unavailable_chosen_mode_is_explained(connected, gateway):
    unavailable = {"error": {"message": "Ollama est indisponible"}}
    gateway(lambda request: httpx.Response(503, json=unavailable), status=OLLAMA_DOWN)

    at = summarize(choose(run_app(), "ollama"))

    message = "Ollama indisponible : choisissez OpenRouter ou le mode avec secours."
    assert at.sidebar.warning[0].value == message  # annoncé avant même le clic
    assert at.error[0].value == message
    assert not at.exception
    assert kpi_values(at)["Offres"] == "4"


def test_openrouter_limit_is_explained(connected, gateway):
    limited = {"error": {"message": "limite OpenRouter atteinte (10 requêtes/min)"}}
    gateway(lambda request: httpx.Response(429, json=limited, headers={"Retry-After": "30"}))

    at = summarize(choose(run_app(), "openrouter"))

    assert "Trop de requêtes envoyées à OpenRouter" in at.error[0].value
    assert not at.exception


def test_missing_gateway_leaves_the_page_intact(connected, gateway):
    gateway(raising(httpx.ConnectError), status=None)

    at = run_app()

    assert not at.exception
    assert "gateway IA injoignable" in "\n".join(c.value for c in at.sidebar.caption)
    assert kpi_values(at)["Offres"] == "4"
    assert len(chart_titles(at)) == 7
    # Les boutons restent : un clic dit clairement que l'IA ne répond pas
    at.button(key="ai_explain_by_country").click().run()
    assert "injoignable" in at.error[0].value


def test_disabled_ai_sends_no_request_at_all(connected, gateway, monkeypatch):
    monkeypatch.setenv("AI_ENABLED", "false")
    received = gateway(answering("ok"))

    at = run_app()

    assert received == [] and gateway.status_requests == []
    assert not at.sidebar.radio
    assert not [b for b in at.button if b.key and b.key.startswith("ai_")]
    assert not [t for t in at.sidebar.text_input if t.key == "nl_filter_request"]
    assert "Assistant IA désactivé." in [c.value for c in at.sidebar.caption]


# --------------------------------------------------------------------------- #
# IA dans le dashboard : graphiques, indicateurs clés, filtre en langage naturel
# --------------------------------------------------------------------------- #

EXPLAINED = ["by_job", "by_country", "remote_work", "skills", "by_experience", "llm", "by_skill"]


def user_message(request: httpx.Request) -> str:
    return json.loads(request.content)["messages"][1]["content"]


def test_each_chart_has_an_explain_button_and_nothing_is_generated(
    connected, gateway, low_skill_threshold
):
    received = gateway(answering("ok"))

    at = run_app()

    for key in EXPLAINED:
        assert at.button(key=f"ai_explain_{key}").label == "Expliquer ce graphique"
    assert received == []


def test_explanation_only_gets_the_table_of_its_chart(connected, gateway):
    received = gateway(answering("Le **LLM Engineer** gagne 200 000 $."))

    at = select(run_app(), "industries", "Finance")
    at.button(key="ai_explain_by_job").click().run()

    assert not at.exception
    user = user_message(received[0])
    assert "Filtres actifs : Secteur = Finance." in user
    assert "Salaire annuel par métier" in user and "- LLM Engineer :" in user
    assert "Data Scientist" not in user  # hors filtre
    assert "Salaire annuel par pays" not in user  # tableau d'un autre graphique
    assert "« Quels métiers paient le plus ? »" in user
    assert r"Le \*\*LLM Engineer\*\* gagne 200 000 \$." in page_text(at)
    assert "via Ollama (qwen2.5:0.5b)" in captions(at)


def test_explanation_stays_until_filters_or_mode_change(connected, gateway):
    received = gateway(answering("Explication gardée."))

    at = run_app()
    at.button(key="ai_explain_skills").click().run()
    at.run()
    assert "Explication gardée." in page_text(at)

    choose(at, "openrouter")
    assert "Explication gardée." not in page_text(at)
    choose(at, "auto")
    assert "Explication gardée." in page_text(at)  # même signature : réaffichée
    select(at, "countries", "USA")
    assert "Explication gardée." not in page_text(at)
    assert len(received) == 1


def test_key_facts_are_built_from_the_kpis(connected, gateway):
    received = gateway(answering("- 4 offres\n- 195 000 $\n- 75"))

    at = run_app().button(key="ai_kpi").click().run()

    user = user_message(received[0])
    assert assistant.KEY_FACTS_TASK in user
    assert f"salaire annuel moyen 195{NBSP}000{NBSP}$" in user
    assert "Salaire annuel par métier" not in user
    assert "Ce qu'il faut retenir" in page_text(at)


def test_comparison_with_the_whole_market_needs_a_filter(connected, gateway):
    received = gateway(answering("La France paie moins que le marché."))

    at = run_app()
    assert not [b for b in at.button if b.key == "ai_compare"]

    select(at, "countries", "France")
    at.button(key="ai_compare").click().run()

    user = user_message(received[0])
    assert "Sélection. Indicateurs : 1 offres" in user
    assert "Marché entier (toutes les offres). Indicateurs : 4 offres" in user


def natural(at: AppTest, request: str) -> AppTest:
    at.sidebar.text_input(key="nl_filter_request").input(request)
    return at.sidebar.button(key="nl_filter_apply").click().run()


def selected(at: AppTest) -> dict[str, list[str]]:
    return {w.key.removeprefix("filter_"): w.value for w in at.sidebar.multiselect if w.value}


def test_natural_language_filter_applies_only_values_of_the_database(connected, gateway):
    reply = (
        'Voici : ```json\n{"pays": ["france"], "experience": ["Entry"], '
        '"mode_travail": ["Fully Remote", "Mars"], "sql": ["DROP TABLE jobs"]}\n```'
    )
    received = gateway(answering(reply))

    at = natural(run_app(), "Je cherche des postes débutants en France en télétravail")

    assert not at.exception
    assert selected(at) == {
        "countries": ["France"],
        "experience_levels": ["Entry (0-2 yrs)"],
        "remote_work": ["Fully Remote"],
    }
    assert kpi_values(at)["Offres"] == "1"
    assert "Filtres appliqués : Pays = France" in at.sidebar.success[1].value
    body = json.loads(received[0].content)
    assert body["temperature"] == 0
    assert "<demande>\nJe cherche des postes débutants" in body["messages"][1]["content"]
    assert "pays : France | India | USA" in body["messages"][1]["content"]


def test_natural_language_filter_replaces_the_selection(connected, gateway):
    gateway(answering('{"pays": ["USA"]}'))

    at = select(run_app(), "industries", "Retail")
    natural(at, "offres aux USA")

    assert selected(at) == {"countries": ["USA"]}


@pytest.mark.parametrize("reply", ["pas du JSON", '{"pays": ["Mars"]}', "{}", '["USA"]'], ids=str)
def test_natural_language_filter_not_understood(connected, gateway, reply):
    gateway(answering(reply))

    at = select(run_app(), "countries", "USA")
    natural(at, "n'importe quoi")

    assert "Je n'ai pas compris" in at.sidebar.warning[0].value
    assert selected(at) == {"countries": ["USA"]}  # rien n'a changé
    assert not at.exception


def test_natural_language_filter_error_is_shown(connected, gateway):
    gateway(raising(httpx.ConnectError))

    at = natural(run_app(), "offres aux USA")

    assert "injoignable" in at.sidebar.error[0].value
    assert kpi_values(at)["Offres"] == "4"


def test_empty_natural_language_request_is_not_sent(connected, gateway):
    received = gateway(answering("{}"))

    at = natural(run_app(), "  ")

    assert received == []
    assert "Écrivez une demande" in at.sidebar.warning[0].value


def test_no_ai_button_on_the_charts_when_no_job_matches(connected, gateway):
    gateway(answering("ok"))

    at = select(select(run_app(), "countries", "France"), "experience_levels", "Lead (10+ yrs)")

    assert not [b for b in at.button if b.key and b.key.startswith("ai_")]
