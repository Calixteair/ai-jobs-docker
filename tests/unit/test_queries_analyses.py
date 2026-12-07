"""Tests unitaires des requêtes des analyses originales de app/queries.py (issues #41, #42).

Petite base SQLite en mémoire (6 offres, 3 compétences) dont tous les résultats se
calculent à la main. Le recoupement avec pandas sur les vraies données est dans
tests/integration/.
"""

import pytest
import queries
from queries import Filters
from sqlalchemy import create_engine, text

JOB_COLUMNS = (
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
)
# Rôles LLM : J1, J3, J5 (LLM Engineer). Autres rôles : J2, J4, J6.
JOBS = [
    (
        "J1",
        "USA",
        "Entry (0-2 yrs)",
        1,
        "Finance",
        "Hybrid",
        "AI",
        "LLM Engineer",
        200000,
        90,
        8.0,
        1,
    ),
    (
        "J2",
        "USA",
        "Lead (10+ yrs)",
        4,
        "Health",
        "On-site",
        "DS",
        "Data Scientist",
        330000,
        70,
        12.0,
        0,
    ),
    (
        "J3",
        "France",
        "Entry (0-2 yrs)",
        1,
        "Finance",
        "Hybrid",
        "AI",
        "LLM Engineer",
        100000,
        80,
        10.0,
        1,
    ),
    (
        "J4",
        "India",
        "Mid (3-5 yrs)",
        2,
        "Retail",
        "Hybrid",
        "Gov",
        "AI Ethics Officer",
        150000,
        60,
        11.0,
        0,
    ),
    (
        "J5",
        "USA",
        "Mid (3-5 yrs)",
        2,
        "Finance",
        "Hybrid",
        "AI",
        "LLM Engineer",
        260000,
        95,
        9.0,
        1,
    ),
    (
        "J6",
        "USA",
        "Entry (0-2 yrs)",
        1,
        "Retail",
        "On-site",
        "DS",
        "Data Scientist",
        120000,
        65,
        13.0,
        0,
    ),
]
SKILLS = [(1, "Python"), (2, "SQL"), (3, "Cloud")]
# Python : J1, J2, J3, J5 ; SQL : J1, J4, J5, J6 ; Cloud : J2, J5
JOB_SKILLS = [
    ("J1", 1),
    ("J1", 2),
    ("J2", 1),
    ("J2", 3),
    ("J3", 1),
    ("J4", 2),
    ("J5", 1),
    ("J5", 2),
    ("J5", 3),
    ("J6", 2),
]

USA = Filters(countries=["USA"])  # J1, J2, J5, J6
NONE_MATCH = Filters(countries=["France"], remote_work=["On-site"])
MEAN_SALARY = 1160000 / 6  # les six offres


@pytest.fixture
def conn():
    engine = create_engine("sqlite://")
    with engine.begin() as c:
        c.execute(text(f"CREATE TABLE jobs ({', '.join(JOB_COLUMNS)})"))
        c.execute(
            text(f"INSERT INTO jobs VALUES ({', '.join(':' + col for col in JOB_COLUMNS)})"),
            [dict(zip(JOB_COLUMNS, row, strict=True)) for row in JOBS],
        )
        c.execute(text("CREATE TABLE skills (skill_id, name)"))
        c.execute(text("INSERT INTO skills VALUES (:i, :n)"), [{"i": i, "n": n} for i, n in SKILLS])
        c.execute(text("CREATE TABLE job_skills (job_id, skill_id)"))
        c.execute(
            text("INSERT INTO job_skills VALUES (:j, :s)"),
            [{"j": j, "s": s} for j, s in JOB_SKILLS],
        )
    with engine.connect() as c:
        yield c


def records(df, columns):
    return [tuple(row) for row in df[columns].itertuples(index=False)]


# --------------------------------------------------------------------------- #
# Analyse n°1 : rôles LLM et autres rôles
# --------------------------------------------------------------------------- #

LLM_COLUMNS = ["role_llm", "nb_offres", "salaire_moyen", "prime_ia_moyenne", "demand_score_moyen"]


def test_llm_vs_other_compares_the_two_kinds_of_roles(conn):
    result = queries.llm_vs_other(conn, Filters())

    assert list(result.columns) == LLM_COLUMNS
    # Autres rôles d'abord : 330k, 150k, 120k ; puis rôles LLM : 200k, 100k, 260k
    assert records(result, ["role_llm", "nb_offres"]) == [(False, 3), (True, 3)]
    assert result["salaire_moyen"].tolist() == pytest.approx([200000, 560000 / 3])
    assert result["prime_ia_moyenne"].tolist() == pytest.approx([12.0, 9.0])
    assert result["demand_score_moyen"].tolist() == pytest.approx([65.0, 265 / 3])


def test_llm_vs_other_follows_filters(conn):
    result = queries.llm_vs_other(conn, USA)

    # Aux USA : autres rôles J2 et J6, rôles LLM J1 et J5
    assert records(result, ["role_llm", "nb_offres"]) == [(False, 2), (True, 2)]
    assert result["salaire_moyen"].tolist() == pytest.approx([225000, 230000])


def test_llm_vs_other_has_one_row_when_only_one_kind_of_role_matches(conn):
    result = queries.llm_vs_other(conn, Filters(job_titles=["LLM Engineer"]))

    assert records(result, ["role_llm", "nb_offres"]) == [(True, 3)]


def test_llm_vs_other_by_experience_goes_from_entry_to_lead(conn):
    result = queries.llm_vs_other_by_experience(conn, Filters())

    assert list(result.columns) == ["niveau_experience", *LLM_COLUMNS]
    # Ordre de experience_rank, puis autres rôles avant rôles LLM ; aucun rôle LLM en Lead
    assert records(result, ["niveau_experience", "role_llm", "nb_offres"]) == [
        ("Entry (0-2 yrs)", False, 1),
        ("Entry (0-2 yrs)", True, 2),
        ("Mid (3-5 yrs)", False, 1),
        ("Mid (3-5 yrs)", True, 1),
        ("Lead (10+ yrs)", False, 1),
    ]
    assert result["salaire_moyen"].tolist() == pytest.approx(
        [120000, 150000, 150000, 260000, 330000]
    )
    assert result["prime_ia_moyenne"].tolist() == pytest.approx([13.0, 9.0, 11.0, 9.0, 12.0])


def test_llm_tables_have_fixed_types_even_when_empty(conn):
    for function in (queries.llm_vs_other, queries.llm_vs_other_by_experience):
        result = function(conn, NONE_MATCH)
        assert result.empty
        assert result["role_llm"].dtype == "bool"
        assert result["nb_offres"].dtype == "int64"


# --------------------------------------------------------------------------- #
# Analyse n°2 : salaire moyen par compétence
# --------------------------------------------------------------------------- #


def test_salary_by_skill_compares_each_skill_with_the_mean_salary(conn):
    result = queries.salary_by_skill(conn, Filters(), min_offers=1)

    assert list(result.columns) == ["competence", "nb_offres", "salaire_moyen", "ecart_pct"]
    # Écart le plus favorable d'abord
    assert records(result, ["competence", "nb_offres"]) == [("Cloud", 2), ("Python", 4), ("SQL", 4)]
    # Cloud : 330k, 260k ; Python : 200k, 330k, 100k, 260k ; SQL : 200k, 150k, 260k, 120k
    assert result["salaire_moyen"].tolist() == pytest.approx([295000, 222500, 182500])
    assert result["ecart_pct"].tolist() == pytest.approx(
        [100 * (mean - MEAN_SALARY) / MEAN_SALARY for mean in (295000, 222500, 182500)]
    )


def test_salary_by_skill_drops_skills_below_the_threshold(conn):
    result = queries.salary_by_skill(conn, Filters(), min_offers=3)

    assert result["competence"].tolist() == ["Python", "SQL"]  # Cloud : 2 offres seulement


def test_salary_by_skill_measures_the_gap_against_the_filtered_jobs(conn):
    result = queries.salary_by_skill(conn, USA, min_offers=1).set_index("competence")

    # Aux USA (J1, J2, J5, J6) : salaire moyen 227 500 ; Python = J1, J2, J5
    assert result.loc["Python", "nb_offres"] == 3
    assert result.loc["Python", "salaire_moyen"] == pytest.approx(790000 / 3)
    assert result.loc["Python", "ecart_pct"] == pytest.approx(100 * (790000 / 3 - 227500) / 227500)


def test_salary_by_skill_is_empty_when_no_job_matches(conn):
    result = queries.salary_by_skill(conn, NONE_MATCH, min_offers=1)

    assert result.empty
    assert result["nb_offres"].dtype == "int64"


def test_threshold_is_bound_not_written_in_the_sql(conn):
    """Le seuil passe en paramètre lié, comme les valeurs des filtres."""
    stmt = queries.filtered_query(queries.SALARY_BY_SKILL_SQL, USA)

    assert ":seuil" in str(stmt)
    assert "USA" not in str(stmt)
