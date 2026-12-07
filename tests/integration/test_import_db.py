"""Tests d'intégration de l'import des données (issue #17).

Vérifient, dans le conteneur démarré par `make db-up`, que 02_import.sql a chargé
les CSV nettoyés : volumes attendus, liaisons sans doublon ni orpheline, contenu
identique au nettoyage pandas, et empreinte des données (03_empreinte_donnees.sql)
cohérente avec les CSV embarqués dans l'image.
"""

import hashlib
import subprocess

import cleaning
import pandas as pd
import pytest

pytestmark = pytest.mark.integration

COMPOSE = ["docker", "compose", "-f", "compose.yaml", "-f", "compose.test.yaml"]
TABLES = ("jobs", "skills", "job_skills")


def in_db_container(command: str, *args: str) -> str:
    """Commande shell dans le conteneur de la base (stdout seul)."""
    result = subprocess.run(
        [*COMPOSE, "exec", "-T", "db", "sh", "-c", command, *args],
        capture_output=True,
        text=True,
    )
    return result.stdout


def mysql(sql: str) -> str:
    """Requête avec l'utilisateur applicatif, en TCP (voir test_infra_db.py)."""
    command = (
        'mysql -h 127.0.0.1 -u"$MYSQL_USER" -p"$MYSQL_PASSWORD" "$MYSQL_DATABASE"' ' -N -B -e "$0"'
    )
    return in_db_container(command, sql).strip()


def scalar(sql: str) -> int:
    return int(mysql(sql))


def rows(sql: str) -> list[tuple[str, ...]]:
    return [tuple(line.split("\t")) for line in mysql(sql).splitlines()]


@pytest.fixture(scope="module")
def expected() -> dict[str, pd.DataFrame]:
    """Les tables telles que le nettoyage les produit (même script qu'au build de l'image)."""
    tables, _ = cleaning.clean(pd.read_csv(cleaning.DEFAULT_CSV))
    return tables


def csv_rows(table: pd.DataFrame) -> list[tuple[str, ...]]:
    """Lignes du CSV écrit par cleaning.py, sous forme de textes comparables à la sortie mysql."""
    lines = cleaning.to_csv_text(table).splitlines()[1:]  # sans l'en-tête
    return [tuple(line.split(",")) for line in lines]


def test_volumes_after_import():
    # Critère d'acceptation de #17
    assert scalar("SELECT COUNT(*) FROM jobs") == 1500
    assert scalar("SELECT COUNT(*) FROM skills") == 93
    assert scalar("SELECT COUNT(*) FROM job_skills") == 9428


@pytest.mark.parametrize("table", TABLES)
def test_volumes_match_cleaning(expected, table):
    assert scalar(f"SELECT COUNT(*) FROM {table}") == len(expected[table])


def test_links_without_duplicates_or_orphans():
    duplicates = (
        "SELECT COUNT(*) FROM (SELECT job_id, skill_id FROM job_skills"
        " GROUP BY job_id, skill_id HAVING COUNT(*) > 1) AS doublons"
    )
    assert scalar(duplicates) == 0
    # Les clés étrangères l'imposent déjà : on vérifie qu'elles sont bien actives
    orphan_jobs = (
        "SELECT COUNT(*) FROM job_skills LEFT JOIN jobs j USING (job_id) WHERE j.job_id IS NULL"
    )
    orphan_skills = (
        "SELECT COUNT(*) FROM job_skills LEFT JOIN skills s USING (skill_id)"
        " WHERE s.skill_id IS NULL"
    )
    assert scalar(orphan_jobs) == 0
    assert scalar(orphan_skills) == 0
    # Chaque offre a au moins une compétence (aucune liste vide dans le dataset)
    assert scalar("SELECT COUNT(DISTINCT job_id) FROM job_skills") == 1500


@pytest.mark.parametrize("table", TABLES)
def test_content_identical_to_cleaning(expected, table):
    # Ligne à ligne et colonne à colonne : aucune valeur tronquée, arrondie ou décalée
    key = {"jobs": "job_id", "skills": "skill_id", "job_skills": "job_id, skill_id"}[table]
    in_db = rows(f"SELECT * FROM {table} ORDER BY {key}")
    produced = csv_rows(expected[table].sort_values(key.split(", ")))
    assert in_db == produced


def test_aggregates_match_pandas(expected):
    # Agrégats calculés par MySQL contre pandas (sujet : « agrégats corrects vs pandas »)
    jobs = expected["jobs"]
    assert scalar("SELECT SUM(annual_salary_usd) FROM jobs") == jobs["annual_salary_usd"].sum()
    assert scalar("SELECT SUM(is_llm_role) FROM jobs") == jobs["is_llm_role"].sum()
    assert scalar("SELECT SUM(salary_above_range) FROM jobs") == jobs["salary_above_range"].sum()
    by_country = dict(rows("SELECT country, COUNT(*) FROM jobs GROUP BY country"))
    assert {k: int(v) for k, v in by_country.items()} == jobs["country"].value_counts().to_dict()


def test_data_fingerprint_matches_embedded_csv():
    # 03_empreinte_donnees.sql doit décrire exactement les CSV importés : c'est lui qui
    # déclenche le rejeu de l'import sur un volume existant quand les données changent.
    fingerprint = in_db_container("cat /docker-entrypoint-initdb.d/03_empreinte_donnees.sql")
    for name in TABLES:
        content = in_db_container(f"cat /var/lib/mysql-files/{name}.csv")
        digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
        assert f"-- {digest}  {name}.csv" in fingerprint
