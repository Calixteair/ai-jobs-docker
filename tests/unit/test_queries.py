"""Tests unitaires de app/queries.py, sans MySQL.

Construction de la clause WHERE à partir des filtres, et exécution réelle sur une petite
table SQLite en mémoire : les filtres retiennent les bonnes offres et les valeurs passent
en paramètres, jamais dans le texte SQL.
"""

from dataclasses import fields

import pandas as pd
import pytest
import queries
from queries import Filters
from sqlalchemy import create_engine, text
from sqlalchemy.dialects import mysql

# Petite table jobs : les colonnes filtrées, plus le salaire et le demand score des KPI
COLUMNS = (
    "job_id",
    "country",
    "experience_level",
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
        "Retail",
        "Hybrid",
        "Governance",
        "AI Ethics Officer",
        150000,
        60,
    ),
]


@pytest.fixture
def engine():
    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(text(f"CREATE TABLE jobs ({', '.join(COLUMNS)})"))
        conn.execute(
            text(f"INSERT INTO jobs VALUES ({', '.join(':' + c for c in COLUMNS)})"),
            [dict(zip(COLUMNS, row, strict=True)) for row in ROWS],
        )
    return engine


def selected_ids(engine, filters: Filters) -> list[str]:
    where, params = queries.where_clause(filters)
    stmt = queries.prepare(f"SELECT job_id FROM jobs {where} ORDER BY job_id", params)
    with engine.connect() as conn:
        return [row.job_id for row in conn.execute(stmt)]


def test_no_filter_means_no_where_clause():
    assert queries.where_clause(Filters()) == ("", {})


def test_one_condition_per_active_filter_combined_with_and():
    where, params = queries.where_clause(
        Filters(countries=["USA", "France"], remote_work=["Hybrid"])
    )
    assert where == "WHERE country IN :countries AND remote_work IN :remote_work"
    assert params == {"countries": ("USA", "France"), "remote_work": ("Hybrid",)}


def test_every_filter_maps_to_a_column():
    # Ajouter un champ à Filters sans colonne ferait échouer ce test
    assert {f.name for f in fields(Filters)} == set(queries.FILTER_COLUMNS)


def test_filters_are_immutable_and_hashable():
    filters = Filters(countries=["USA"])
    assert filters.countries == ("USA",)
    assert hash(filters) == hash(Filters(countries=("USA",)))
    with pytest.raises(AttributeError):
        filters.countries = ("France",)


def test_single_string_is_refused():
    # Filters(countries="USA") filtrerait sur « U », « S », « A »
    with pytest.raises(TypeError):
        Filters(countries="USA")


@pytest.mark.parametrize(
    ("filters", "expected"),
    [
        (Filters(), ["J1", "J2", "J3", "J4"]),
        (Filters(countries=["USA"]), ["J1", "J2"]),
        (Filters(countries=["USA", "France"]), ["J1", "J2", "J3"]),
        (Filters(experience_levels=["Entry (0-2 yrs)"], industries=["Finance"]), ["J1", "J3"]),
        (Filters(countries=["USA"], remote_work=["Hybrid"]), ["J1"]),
        (Filters(job_categories=["AI Engineering"], job_titles=["AI Engineer"]), ["J3"]),
        (Filters(countries=["France"], remote_work=["On-site"]), []),
    ],
    ids=[
        "aucun",
        "un_pays",
        "deux_pays",
        "niveau_et_secteur",
        "pays_et_mode",
        "categorie_et_metier",
        "aucune_offre",
    ],
)
def test_filters_select_the_right_jobs(engine, filters, expected):
    assert selected_ids(engine, filters) == expected


def test_values_are_bound_parameters_not_sql(engine):
    injection = "USA') OR 1=1 --"
    where, params = queries.where_clause(Filters(countries=[injection]))
    stmt = queries.prepare(f"SELECT job_id FROM jobs {where}", params)
    compiled = stmt.compile(dialect=mysql.dialect(), compile_kwargs={"render_postcompile": True})
    # Texte envoyé à MySQL : un marqueur, la valeur voyage à part
    assert injection not in str(compiled)
    assert "country IN (%s)" in str(compiled)
    # Et la valeur est comparée telle quelle : aucune offre ne s'appelle ainsi
    assert selected_ids(engine, Filters(countries=[injection])) == []


def test_one_placeholder_per_value():
    where, params = queries.where_clause(Filters(countries=["USA", "France", "India"]))
    compiled = queries.prepare(f"SELECT 1 FROM jobs {where}", params).compile(
        dialect=mysql.dialect(), compile_kwargs={"render_postcompile": True}
    )
    assert "country IN (%s, %s, %s)" in str(compiled)


# --------------------------------------------------------------------------- #
# KPI (issue #25)
# --------------------------------------------------------------------------- #


def kpis(engine, filters: Filters) -> pd.Series:
    with engine.connect() as conn:
        result = queries.kpis(conn, filters)
    assert list(result.columns) == queries.KPI_COLUMNS
    assert len(result) == 1
    return result.iloc[0]


@pytest.mark.parametrize(
    ("filters", "nb", "moyen", "median", "demand"),
    [
        # 4 offres (effectif pair) : salaires 100k, 150k, 200k, 330k
        (Filters(), 4, 195000, 175000, 75),
        # 3 offres (effectif impair) : 100k, 200k, 330k, la médiane est celle du milieu
        (Filters(countries=["USA", "France"]), 3, 210000, 200000, 80),
        (Filters(countries=["USA"]), 2, 265000, 265000, 80),
        (Filters(remote_work=["Hybrid"], industries=["Retail"]), 1, 150000, 150000, 60),
    ],
    ids=["toutes_pair", "impair", "un_pays", "une_offre"],
)
def test_kpis_follow_the_filters(engine, filters, nb, moyen, median, demand):
    result = kpis(engine, filters)
    assert result["nb_offres"] == nb
    assert result["salaire_moyen"] == pytest.approx(moyen)
    assert result["salaire_median"] == pytest.approx(median)
    assert result["demand_score_moyen"] == pytest.approx(demand)


def test_kpis_without_matching_job(engine):
    result = kpis(engine, Filters(countries=["France"], remote_work=["On-site"]))
    assert result["nb_offres"] == 0
    assert result[queries.KPI_COLUMNS[1:]].isna().all()


@pytest.mark.parametrize("n", range(1, 7))
def test_median_formula_matches_pandas(n):
    # Formule des rangs du milieu (n <= 2r <= n + 2), effectifs pairs et impairs
    engine = create_engine("sqlite://")
    salaries = [10, 40, 20, 70, 30, 50][:n]
    with engine.begin() as conn:
        conn.execute(text(f"CREATE TABLE jobs ({', '.join(COLUMNS)})"))
        conn.execute(
            text("INSERT INTO jobs (job_id, annual_salary_usd, demand_score) VALUES (:i, :s, 50)"),
            [{"i": f"J{i}", "s": s} for i, s in enumerate(salaries)],
        )
    assert kpis(engine, Filters())["salaire_median"] == pd.Series(salaries).median()


# --------------------------------------------------------------------------- #
# filtered_query : insertion de la clause par marqueur explicite
# --------------------------------------------------------------------------- #


def test_filtered_query_keeps_other_braces(engine):
    # Avec str.format, les accolades du JSON auraient fait échouer la requête
    sql = """SELECT job_id, '{"source": "test"}' AS info FROM jobs {where} ORDER BY job_id"""
    with engine.connect() as conn:
        rows = conn.execute(queries.filtered_query(sql, Filters(countries=["France"]))).all()
    assert [(row.job_id, row.info) for row in rows] == [("J3", '{"source": "test"}')]


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT job_id FROM jobs",
        "SELECT job_id FROM jobs {where} UNION SELECT job_id FROM jobs {where}",
    ],
    ids=["sans_marqueur", "deux_marqueurs"],
)
def test_filtered_query_requires_exactly_one_marker(sql):
    # Une requête sans marqueur ignorerait les filtres : on la refuse
    with pytest.raises(ValueError):
        queries.filtered_query(sql, Filters(countries=["USA"]))
