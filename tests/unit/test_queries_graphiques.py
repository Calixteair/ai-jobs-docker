"""Tests unitaires des fonctions de graphiques de app/queries.py (issue #26), sans MySQL.

Petite base SQLite en mémoire (5 offres, 3 compétences) dont tous les résultats se
calculent à la main : valeurs, tri, filtres, cas vide et paramètre limit.
Le recoupement avec pandas sur les vraies données est dans tests/integration/.
"""

import pytest
import queries
from queries import Filters
from sqlalchemy import create_engine, text

JOBS = [
    # job_id, pays, niveau, rang, secteur, mode, catégorie, métier, salaire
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
    ),
    (
        "J3",
        "France",
        "Entry (0-2 yrs)",
        1,
        "Finance",
        "Fully Remote",
        "AI Engineering",
        "LLM Engineer",
        100000,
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
    ),
    (
        "J5",
        "USA",
        "Mid (3-5 yrs)",
        2,
        "Finance",
        "Hybrid",
        "AI Engineering",
        "LLM Engineer",
        260000,
    ),
]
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
)
SKILLS = [(1, "Python"), (2, "SQL"), (3, "Cloud")]
# Python : 4 offres, SQL : 3, Cloud : 2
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
]

USA = Filters(countries=["USA"])  # J1, J2, J5
NONE_MATCH = Filters(countries=["France"], remote_work=["Hybrid"])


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
# Salaires par métier, pays, expérience
# --------------------------------------------------------------------------- #

SALARY_COLUMNS = ["nb_offres", "salaire_moyen", "salaire_median", "salaire_min", "salaire_max"]


def test_salary_by_job(conn):
    result = queries.salary_by_job(conn, Filters())
    assert list(result.columns) == ["metier", *SALARY_COLUMNS]
    # LLM Engineer : 100k, 200k, 260k -> moyenne 186 666,67, médiane 200k (effectif impair)
    assert records(result, ["metier", "nb_offres", "salaire_min", "salaire_max"]) == [
        ("Data Scientist", 1, 330000, 330000),
        ("LLM Engineer", 3, 100000, 260000),
        ("AI Ethics Officer", 1, 150000, 150000),
    ]
    llm = result.set_index("metier").loc["LLM Engineer"]
    assert llm["salaire_moyen"] == pytest.approx(560000 / 3)
    assert llm["salaire_median"] == 200000


def test_salary_by_country_sorted_by_mean(conn):
    result = queries.salary_by_country(conn, Filters())
    assert result["pays"].tolist() == ["USA", "India", "France"]
    usa = result.set_index("pays").loc["USA"]
    # 200k, 260k, 330k
    assert (usa["nb_offres"], usa["salaire_median"]) == (3, 260000)
    assert usa["salaire_moyen"] == pytest.approx(790000 / 3)


def test_salary_by_experience_in_progression_order(conn):
    result = queries.salary_by_experience(conn, Filters())
    # Ordre de experience_rank, pas l'ordre alphabétique (qui mettrait Lead avant Mid)
    assert result["niveau_experience"].tolist() == [
        "Entry (0-2 yrs)",
        "Mid (3-5 yrs)",
        "Lead (10+ yrs)",
    ]
    # Effectifs pairs : médiane = moyenne des deux salaires du milieu
    assert result["salaire_median"].tolist() == [150000, 205000, 330000]
    assert result["salaire_moyen"].tolist() == pytest.approx([150000, 205000, 330000])


def test_salary_functions_follow_filters(conn):
    result = queries.salary_by_job(conn, USA)
    # Aux USA, LLM Engineer = J1 et J5 seulement
    llm = result.set_index("metier").loc["LLM Engineer"]
    assert (llm["nb_offres"], llm["salaire_median"]) == (2, 230000)
    assert set(result["metier"]) == {"LLM Engineer", "Data Scientist"}


def test_integer_columns_are_integers(conn):
    result = queries.salary_by_country(conn, Filters())
    for column in ["nb_offres", "salaire_min", "salaire_max"]:
        assert result[column].dtype == "int64"


# --------------------------------------------------------------------------- #
# Télétravail
# --------------------------------------------------------------------------- #


def test_remote_work_distribution(conn):
    result = queries.remote_work_distribution(conn, Filters())
    assert list(result.columns) == ["mode_travail", "nb_offres", "part_pct", "salaire_moyen"]
    # Le plus fréquent d'abord, puis par nom en cas d'égalité
    assert records(result, ["mode_travail", "nb_offres"]) == [
        ("Hybrid", 3),
        ("Fully Remote", 1),
        ("On-site", 1),
    ]
    assert result["part_pct"].tolist() == pytest.approx([60, 20, 20])
    assert result.loc[0, "salaire_moyen"] == pytest.approx(610000 / 3)


def test_remote_work_share_is_relative_to_filtered_jobs(conn):
    result = queries.remote_work_distribution(conn, USA)
    assert records(result, ["mode_travail", "nb_offres"]) == [("Hybrid", 2), ("On-site", 1)]
    assert result["part_pct"].tolist() == pytest.approx([200 / 3, 100 / 3])
    assert result["part_pct"].sum() == pytest.approx(100)


# --------------------------------------------------------------------------- #
# Compétences
# --------------------------------------------------------------------------- #


def test_top_skills(conn):
    result = queries.top_skills(conn, Filters())
    assert list(result.columns) == ["competence", "nb_offres", "part_offres_pct"]
    assert records(result, ["competence", "nb_offres"]) == [("Python", 4), ("SQL", 3), ("Cloud", 2)]
    assert result["part_offres_pct"].tolist() == pytest.approx([80, 60, 40])


def test_top_skills_share_is_relative_to_filtered_jobs(conn):
    result = queries.top_skills(conn, USA)
    # 3 offres aux USA : Python dans les 3, SQL et Cloud dans 2 (égalité -> ordre du nom)
    assert records(result, ["competence", "nb_offres"]) == [("Python", 3), ("Cloud", 2), ("SQL", 2)]
    assert result["part_offres_pct"].tolist() == pytest.approx([100, 200 / 3, 200 / 3])


def test_top_skills_limit(conn):
    assert queries.top_skills(conn, Filters(), limit=2)["competence"].tolist() == ["Python", "SQL"]


def test_top_skills_limit_must_be_a_number(conn):
    # La limite est convertie en entier puis liée : un texte est refusé, jamais inséré
    with pytest.raises(ValueError):
        queries.top_skills(conn, Filters(), limit="2; DROP TABLE jobs")


# --------------------------------------------------------------------------- #
# Cas vide et options des filtres
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    "function",
    [
        queries.salary_by_job,
        queries.salary_by_country,
        queries.salary_by_experience,
        queries.remote_work_distribution,
        queries.top_skills,
    ],
)
def test_no_matching_job_gives_an_empty_table(conn, function):
    result = function(conn, NONE_MATCH)
    assert result.empty
    assert len(result.columns) >= 3  # les colonnes restent là : le graphique peut s'afficher vide


def test_filter_options(conn):
    options = queries.filter_options(conn)
    assert set(options) == set(queries.FILTER_COLUMNS)
    assert options["countries"] == ["France", "India", "USA"]
    assert options["experience_levels"] == ["Entry (0-2 yrs)", "Mid (3-5 yrs)", "Lead (10+ yrs)"]
    assert options["job_titles"] == ["AI Ethics Officer", "Data Scientist", "LLM Engineer"]
