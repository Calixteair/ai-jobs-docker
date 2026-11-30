"""Requêtes du dashboard recoupées avec pandas (issue #18).

Chaque fichier de database/requetes/ est exécuté tel quel dans la base démarrée par
`make db-up`, puis son résultat est comparé au même calcul fait par pandas sur les
tables produites par le nettoyage. Deux calculs indépendants, un même résultat :
la requête SQL est validée avant d'être reprise dans l'application (#25, #26).
"""

import io
import subprocess
from pathlib import Path

import cleaning
import pandas as pd
import pytest

pytestmark = pytest.mark.integration

COMPOSE = ["docker", "compose", "-f", "compose.yaml", "-f", "compose.test.yaml"]
REQUETES = Path(__file__).resolve().parents[2] / "database" / "requetes"
# Les valeurs arrondies par ROUND() en SQL peuvent différer d'au plus un demi de la valeur
# exacte de pandas (et Python arrondit les .5 au pair, MySQL à l'unité supérieure)
DEMI = 0.5


def run_query(name: str) -> pd.DataFrame:
    """Exécute database/requetes/<name>.sql avec l'utilisateur applicatif (lecture seule)."""
    command = 'mysql -h 127.0.0.1 -u"$MYSQL_USER" -p"$MYSQL_PASSWORD" "$MYSQL_DATABASE" -B'
    result = subprocess.run(
        [*COMPOSE, "exec", "-T", "db", "sh", "-c", command],
        input=(REQUETES / f"{name}.sql").read_text(encoding="utf-8"),
        capture_output=True,
        text=True,
        check=True,
    )
    return pd.read_csv(io.StringIO(result.stdout), sep="\t")


@pytest.fixture(scope="module")
def tables() -> dict[str, pd.DataFrame]:
    produced, _ = cleaning.clean(pd.read_csv(cleaning.DEFAULT_CSV))
    return produced


def salary_stats(jobs: pd.DataFrame, column: str) -> pd.DataFrame:
    """Calcul pandas de référence : effectif, moyenne, médiane, min et max des salaires."""
    return jobs.groupby(column)["annual_salary_usd"].agg(
        nb_offres="count",
        salaire_moyen="mean",
        salaire_median="median",
        salaire_min="min",
        salaire_max="max",
    )


def assert_matches(db: pd.DataFrame, expected: pd.DataFrame, exact: list[str], rounded: list[str]):
    """Mêmes groupes ; colonnes entières identiques ; colonnes arrondies à un demi près."""
    assert sorted(db.index) == sorted(expected.index)
    expected = expected.reindex(db.index)
    for column in exact:
        assert db[column].tolist() == expected[column].tolist(), column
    for column in rounded:
        assert (db[column] - expected[column]).abs().max() <= DEMI, column


def assert_sorted_desc(values: pd.Series):
    assert values.is_monotonic_decreasing


@pytest.mark.parametrize(
    ("name", "column", "key", "columns"),
    [
        (
            "01_salaire_par_metier",
            "job_title",
            "metier",
            ["nb_offres", "salaire_min", "salaire_max"],
        ),
        ("02_salaire_par_pays", "country", "pays", ["nb_offres"]),
    ],
    ids=["par_metier", "par_pays"],
)
def test_salary_by_group(tables, name, column, key, columns):
    db = run_query(name).set_index(key)
    assert_matches(
        db,
        salary_stats(tables["jobs"], column),
        exact=columns,
        rounded=["salaire_moyen", "salaire_median"],
    )
    # Trié du salaire moyen le plus haut au plus bas (ordre des barres du graphique)
    assert_sorted_desc(db["salaire_moyen"])


def test_remote_work_distribution(tables):
    db = run_query("03_repartition_teletravail").set_index("mode_travail")
    jobs = tables["jobs"]
    expected = pd.DataFrame(
        {
            "nb_offres": jobs["remote_work"].value_counts(),
            "part_pct": jobs["remote_work"].value_counts(normalize=True) * 100,
            "salaire_moyen": jobs.groupby("remote_work")["annual_salary_usd"].mean(),
        }
    )
    assert_matches(db, expected, exact=["nb_offres"], rounded=["salaire_moyen"])
    # Part arrondie à 0,1 point : écart d'au plus 0,05 avec la valeur exacte
    assert (db["part_pct"] - expected.reindex(db.index)["part_pct"]).abs().max() <= 0.05
    assert db["nb_offres"].sum() == len(jobs)
    assert_sorted_desc(db["nb_offres"])


def test_top_skills(tables):
    db = run_query("04_top_competences")
    counts = (
        tables["job_skills"]
        .merge(tables["skills"], on="skill_id")
        .groupby("name")
        .size()
        .rename("nb_offres")
        .reset_index()
    )
    # Même tri que la requête : nombre d'offres décroissant, puis nom (la collation
    # utf8mb4_0900_ai_ci ignore la casse : on compare les noms en minuscules)
    counts["tri"] = counts["name"].str.lower()
    expected = counts.sort_values(["nb_offres", "tri"], ascending=[False, True]).head(15)
    assert db["competence"].tolist() == expected["name"].tolist()
    assert db["nb_offres"].tolist() == expected["nb_offres"].tolist()
    exact_pct = expected["nb_offres"].to_numpy() * 100 / len(tables["jobs"])
    assert abs(db["part_offres_pct"].to_numpy() - exact_pct).max() <= 0.05


def test_salary_by_experience(tables):
    db = run_query("05_salaire_par_experience").set_index("niveau_experience")
    assert_matches(
        db,
        salary_stats(tables["jobs"], "experience_level"),
        exact=["nb_offres", "salaire_min", "salaire_max"],
        rounded=["salaire_moyen", "salaire_median"],
    )
    # Ordre de progression (experience_rank), pas l'ordre alphabétique
    assert db.index.tolist() == [
        "Entry (0-2 yrs)",
        "Mid (3-5 yrs)",
        "Senior (6-9 yrs)",
        "Lead (10+ yrs)",
    ]
