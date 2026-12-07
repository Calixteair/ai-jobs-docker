"""Requêtes des analyses originales recoupées avec pandas, sur la vraie base (#41, #42).

Pour chaque analyse et chaque jeu de filtres, le résultat de MySQL est comparé au même
calcul fait par pandas sur les tables du nettoyage (valeurs non arrondies des deux côtés).
Connexion et tables de référence : fixtures de conftest.py.
"""

import analyses
import pandas as pd
import pytest
import queries
from queries import Filters

pytestmark = pytest.mark.integration

EXPERIENCE_ORDER = ["Entry (0-2 yrs)", "Mid (3-5 yrs)", "Senior (6-9 yrs)", "Lead (10+ yrs)"]

FILTER_CASES = {
    "aucun": Filters(),
    "trois_pays": Filters(countries=["USA", "UK", "Germany"]),
    "pays_et_mode": Filters(countries=["USA"], remote_work=["Hybrid"]),
    "niveau_et_secteur": Filters(experience_levels=["Lead (10+ yrs)"], industries=["Finance"]),
    # Un seul type de rôle parmi les offres retenues
    "roles_llm_seuls": Filters(job_titles=["LLM Engineer", "Prompt Engineer"]),
    "aucun_role_llm": Filters(job_titles=["Data Scientist", "Data Engineer"]),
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

LLM_MEANS = {
    "nb_offres": ("job_id", "count"),
    "salaire_moyen": ("annual_salary_usd", "mean"),
    "prime_ia_moyenne": ("ai_salary_premium_pct", "mean"),
    "demand_score_moyen": ("demand_score", "mean"),
}


def run(engine, function, filters, **kwargs) -> pd.DataFrame:
    with engine.connect() as conn:
        return function(conn, filters, **kwargs)


def assert_same_table(result: pd.DataFrame, expected: pd.DataFrame, exact: list[str]):
    """Mêmes colonnes, mêmes lignes dans le même ordre ; colonnes de `exact` identiques,
    colonnes calculées égales aux erreurs de calcul flottant près."""
    assert list(result.columns) == list(expected.columns)
    result = result.reset_index(drop=True)
    expected = expected.reset_index(drop=True)
    assert result[exact].values.tolist() == expected[exact].values.tolist()
    for column in expected.columns.difference(exact):
        assert result[column].tolist() == pytest.approx(expected[column].tolist(), rel=1e-9)


def with_role(jobs: pd.DataFrame) -> pd.DataFrame:
    return jobs.assign(role_llm=jobs["is_llm_role"].astype(bool))


# --------------------------------------------------------------------------- #
# Analyse n°1 : rôles LLM et autres rôles
# --------------------------------------------------------------------------- #


def test_llm_roles_are_the_job_titles_named_in_the_caveat(tables):
    """Le texte affiché sous l'analyse cite les métiers comptés comme rôles LLM."""
    jobs = with_role(tables["jobs"])

    assert set(jobs.loc[jobs["role_llm"], "job_title"]) == set(analyses.LLM_ROLE_TITLES)
    assert not set(jobs.loc[~jobs["role_llm"], "job_title"]) & set(analyses.LLM_ROLE_TITLES)


@cases
def test_llm_vs_other(engine, tables, apply_filters, filters):
    selected = with_role(apply_filters(tables["jobs"], filters))
    expected = selected.groupby("role_llm").agg(**LLM_MEANS).reset_index()  # False puis True

    assert_same_table(
        run(engine, queries.llm_vs_other, filters), expected, ["role_llm", "nb_offres"]
    )


@cases
def test_llm_vs_other_by_experience(engine, tables, apply_filters, filters):
    selected = with_role(apply_filters(tables["jobs"], filters))
    expected = (
        selected.groupby(["experience_level", "role_llm"])
        .agg(**LLM_MEANS)
        .rename_axis(["niveau_experience", "role_llm"])
        .reset_index()
    )
    # De Entry à Lead, puis autres rôles avant rôles LLM
    expected = expected.sort_values(
        ["niveau_experience", "role_llm"],
        key=lambda column: (
            column.map(EXPERIENCE_ORDER.index) if column.name == "niveau_experience" else column
        ),
    )

    assert_same_table(
        run(engine, queries.llm_vs_other_by_experience, filters),
        expected,
        ["niveau_experience", "role_llm", "nb_offres"],
    )


# --------------------------------------------------------------------------- #
# Analyse n°2 : salaire moyen par compétence
# --------------------------------------------------------------------------- #


def expected_salary_by_skill(tables, selected: pd.DataFrame, min_offers: int) -> pd.DataFrame:
    stats = (
        tables["job_skills"]
        .merge(selected[["job_id", "annual_salary_usd"]], on="job_id")
        .merge(tables["skills"], on="skill_id")
        .groupby("name")["annual_salary_usd"]
        .agg(nb_offres="count", salaire_moyen="mean")
        .rename_axis("competence")
        .reset_index()
    )
    mean = selected["annual_salary_usd"].mean()
    stats["ecart_pct"] = 100 * (stats["salaire_moyen"] - mean) / mean
    return stats[stats["nb_offres"] >= min_offers]


@cases
@pytest.mark.parametrize("min_offers", [1, 10, 50])
def test_salary_by_skill(engine, tables, apply_filters, filters, min_offers):
    selected = apply_filters(tables["jobs"], filters)
    expected = expected_salary_by_skill(tables, selected, min_offers)

    result = run(engine, queries.salary_by_skill, filters, min_offers=min_offers)

    # Tri de la requête : l'écart le plus favorable d'abord
    assert result["ecart_pct"].is_monotonic_decreasing
    # Les lignes sont comparées par compétence : deux écarts égaux à 1e-15 près peuvent
    # s'échanger entre MySQL et pandas sans que le résultat soit différent
    assert_same_table(
        result.sort_values("competence"),
        expected.sort_values("competence"),
        ["competence", "nb_offres"],
    )


def test_salary_by_skill_with_the_threshold_of_the_dashboard(engine, tables):
    """Sans filtre, le seuil de l'application garde une compétence sur 1 offre sur 30."""
    jobs = tables["jobs"]
    threshold = analyses.skill_threshold(len(jobs))

    result = run(engine, queries.salary_by_skill, Filters(), min_offers=threshold)

    assert threshold == 50
    assert len(result) == len(expected_salary_by_skill(tables, jobs, threshold))
    assert result["nb_offres"].min() >= threshold
    assert len(result) >= 2  # l'analyse a de quoi comparer


def test_no_matching_job_gives_empty_tables(engine):
    filters = Filters(job_categories=["Governance"], job_titles=["LLM Engineer"])

    assert run(engine, queries.llm_vs_other, filters).empty
    assert run(engine, queries.llm_vs_other_by_experience, filters).empty
    assert run(engine, queries.salary_by_skill, filters, min_offers=1).empty
