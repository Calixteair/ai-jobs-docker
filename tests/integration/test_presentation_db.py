"""Page d'accueil recoupée avec les données réelles (#27).

Les chiffres affichés en haut du dashboard viennent de queries.dataset_overview ; les
limites du dataset citent deux chiffres fixes (analyses.py). Les uns et les autres sont
comparés aux tables produites par le nettoyage.
"""

import analyses
import pytest
import queries

pytestmark = pytest.mark.integration


def test_dataset_overview_matches_the_cleaned_tables(engine, tables):
    jobs = tables["jobs"]

    with engine.connect() as conn:
        overview = queries.dataset_overview(conn).iloc[0]

    assert overview["nb_offres"] == len(jobs) == 1500
    assert overview["nb_metiers"] == jobs["job_title"].nunique()
    assert overview["nb_pays"] == jobs["country"].nunique()
    assert overview["nb_competences"] == len(tables["skills"])
    assert overview["periode_debut"] == jobs["posting_period"].min()
    assert overview["periode_fin"] == jobs["posting_period"].max()


def test_dataset_limits_quote_the_real_figures(tables):
    jobs = tables["jobs"]
    early_2026 = jobs["posting_period"].isin(["2026-01", "2026-02", "2026-03"])
    share = f"{100 * early_2026.mean():.1f}".replace(".", ",")

    # Salaire le plus haut, rapporté au maximum de la fourchette de son métier (K2)
    cap = (jobs["annual_salary_usd"] / jobs["salary_max_usd"]).max()

    assert f"{cap:.2f}".rstrip("0").replace(".", ",") == analyses.SALARY_CAP
    assert f"{share} %" == analyses.EARLY_2026_SHARE
    assert (jobs["country"] == "Global").sum() == analyses.GLOBAL_OFFERS
    # Les trois chiffres figurent bien dans le texte affiché
    limits = " ".join(analyses.DATASET_LIMITS)
    assert f"{analyses.SALARY_CAP} fois" in limits
    assert analyses.EARLY_2026_SHARE in limits
    assert f"{analyses.GLOBAL_OFFERS} offres" in limits
