"""Fonctions de graphiques de app/queries.py recoupées avec pandas, sur la vraie base (#26).

Pour chaque graphique et chaque jeu de filtres, le résultat de MySQL est comparé au même
calcul fait par pandas sur les tables du nettoyage : mêmes lignes, dans le même ordre,
mêmes effectifs, mêmes moyennes, médianes et parts (valeurs non arrondies des deux côtés).
Connexion et tables de référence : fixtures de conftest.py.
"""

import pandas as pd
import pytest
import queries
from queries import Filters

pytestmark = pytest.mark.integration

EXPERIENCE_ORDER = ["Entry (0-2 yrs)", "Mid (3-5 yrs)", "Senior (6-9 yrs)", "Lead (10+ yrs)"]

# Jeux de filtres communs à tous les graphiques
FILTER_CASES = {
    "aucun": Filters(),
    "trois_pays": Filters(countries=["USA", "UK", "Germany"]),
    "pays_et_mode": Filters(countries=["USA"], remote_work=["Hybrid"]),
    "niveau_et_secteur": Filters(experience_levels=["Lead (10+ yrs)"], industries=["Finance"]),
    "categorie_et_metiers": Filters(
        job_categories=["AI Engineering"], job_titles=["LLM Engineer", "Prompt Engineer"]
    ),
    "six_filtres": Filters(
        countries=["USA", "India"],
        experience_levels=["Senior (6-9 yrs)", "Lead (10+ yrs)"],
        industries=["Finance", "Healthcare", "Technology"],
        remote_work=["Hybrid", "On-site"],
        job_categories=["AI Engineering", "Data Science"],
        job_titles=["LLM Engineer", "Data Scientist", "AI Engineer"],
    ),
}
cases = pytest.mark.parametrize("filters", FILTER_CASES.values(), ids=FILTER_CASES.keys())


def run(engine, function, filters, **kwargs) -> pd.DataFrame:
    with engine.connect() as conn:
        return function(conn, filters, **kwargs)


def assert_same_table(result: pd.DataFrame, expected: pd.DataFrame, exact: list[str]):
    """Mêmes colonnes, mêmes lignes dans le même ordre ; colonnes entières identiques,
    colonnes calculées égales aux erreurs de calcul flottant près."""
    assert list(result.columns) == list(expected.columns)
    result = result.reset_index(drop=True)
    expected = expected.reset_index(drop=True)
    assert result[exact].values.tolist() == expected[exact].values.tolist()
    for column in expected.columns.difference(exact):
        assert result[column].tolist() == pytest.approx(expected[column].tolist(), rel=1e-9)


def expected_salary_stats(jobs: pd.DataFrame, column: str, label: str) -> pd.DataFrame:
    stats = (
        jobs.groupby(column)["annual_salary_usd"]
        .agg(
            nb_offres="count",
            salaire_moyen="mean",
            salaire_median="median",
            salaire_min="min",
            salaire_max="max",
        )
        .rename_axis(label)
        .reset_index()
    )
    return stats


SALARY_EXACT = ["nb_offres", "salaire_min", "salaire_max"]


@cases
@pytest.mark.parametrize(
    ("function", "column", "label"),
    [
        (queries.salary_by_job, "job_title", "metier"),
        (queries.salary_by_country, "country", "pays"),
    ],
    ids=["par_metier", "par_pays"],
)
def test_salary_by_group(engine, tables, apply_filters, filters, function, column, label):
    selected = apply_filters(tables["jobs"], filters)
    expected = expected_salary_stats(selected, column, label).sort_values(
        ["salaire_moyen", label], ascending=[False, True]
    )
    assert_same_table(run(engine, function, filters), expected, [label, *SALARY_EXACT])


@cases
def test_salary_by_experience(engine, tables, apply_filters, filters):
    selected = apply_filters(tables["jobs"], filters)
    expected = expected_salary_stats(selected, "experience_level", "niveau_experience")
    expected = expected.set_index("niveau_experience").reindex(
        [level for level in EXPERIENCE_ORDER if level in set(selected["experience_level"])]
    )
    expected = expected.rename_axis("niveau_experience").reset_index()
    assert_same_table(
        run(engine, queries.salary_by_experience, filters),
        expected,
        ["niveau_experience", *SALARY_EXACT],
    )


@cases
def test_remote_work_distribution(engine, tables, apply_filters, filters):
    selected = apply_filters(tables["jobs"], filters)
    expected = (
        selected.groupby("remote_work")["annual_salary_usd"]
        .agg(nb_offres="count", salaire_moyen="mean")
        .rename_axis("mode_travail")
        .reset_index()
    )
    expected["part_pct"] = 100 * expected["nb_offres"] / len(selected)
    expected = expected[["mode_travail", "nb_offres", "part_pct", "salaire_moyen"]].sort_values(
        ["nb_offres", "mode_travail"], ascending=[False, True]
    )
    assert_same_table(
        run(engine, queries.remote_work_distribution, filters),
        expected,
        ["mode_travail", "nb_offres"],
    )


@cases
@pytest.mark.parametrize("limit", [15, 5])
def test_top_skills(engine, tables, apply_filters, filters, limit):
    selected = apply_filters(tables["jobs"], filters)
    counts = (
        tables["job_skills"][tables["job_skills"]["job_id"].isin(selected["job_id"])]
        .merge(tables["skills"], on="skill_id")
        .groupby("name")
        .size()
        .rename("nb_offres")
        .rename_axis("competence")
        .reset_index()
    )
    counts["part_offres_pct"] = 100 * counts["nb_offres"] / len(selected)
    # Même tri que MySQL : effectif décroissant, puis nom (collation insensible à la casse)
    counts["tri"] = counts["competence"].str.lower()
    expected = counts.sort_values(["nb_offres", "tri"], ascending=[False, True]).head(limit)
    expected = expected.drop(columns="tri")
    assert_same_table(
        run(engine, queries.top_skills, filters, limit=limit),
        expected,
        ["competence", "nb_offres"],
    )


@pytest.mark.parametrize("name", list(queries.FILTER_COLUMNS))
def test_each_value_of_each_filter_counts(engine, tables, apply_filters, name):
    # Chaque filtre seul, pour chacune de ses valeurs : le nombre d'offres de chaque
    # graphique de salaire et de télétravail correspond aux offres retenues par pandas
    jobs = tables["jobs"]
    column = queries.FILTER_COLUMNS[name]
    for value in sorted(jobs[column].unique()):
        filters = Filters(**{name: [value]})
        total = len(apply_filters(jobs, filters))
        for function in (
            queries.salary_by_job,
            queries.salary_by_country,
            queries.salary_by_experience,
            queries.remote_work_distribution,
        ):
            assert run(engine, function, filters)["nb_offres"].sum() == total, (function, filters)


def test_no_matching_job_gives_empty_tables(engine):
    filters = Filters(job_categories=["Governance"], job_titles=["LLM Engineer"])
    for function in (
        queries.salary_by_job,
        queries.salary_by_country,
        queries.salary_by_experience,
        queries.remote_work_distribution,
        queries.top_skills,
    ):
        assert run(engine, function, filters).empty


def test_filter_options(engine, tables):
    jobs = tables["jobs"]
    with engine.connect() as conn:
        options = queries.filter_options(conn)
    assert options["countries"] == sorted(jobs["country"].unique())
    assert options["industries"] == sorted(jobs["industry"].unique())
    assert options["job_categories"] == sorted(jobs["job_category"].unique())
    assert options["job_titles"] == sorted(jobs["job_title"].unique())
    assert options["experience_levels"] == EXPERIENCE_ORDER
    # Ordre de l'ENUM de 01_schema.sql
    assert options["remote_work"] == ["On-site", "Hybrid", "Fully Remote"]
