"""Tests d'intégration du schéma métier (issue #16).

Vérifient, dans le conteneur démarré par `make db-up`, que 01_schema.sql a bien
été exécuté (premier démarrage, puis synchro par schema-sync.sh) : tables,
clés, index et contraintes.
"""

import subprocess

import pytest

pytestmark = pytest.mark.integration

COMPOSE = ["docker", "compose", "-f", "compose.yaml", "-f", "compose.test.yaml"]


def mysql(sql: str) -> str:
    """Requête avec l'utilisateur applicatif, en TCP (voir test_infra_db.py)."""
    command = (
        'mysql -h 127.0.0.1 -u"$MYSQL_USER" -p"$MYSQL_PASSWORD" "$MYSQL_DATABASE"'
        ' -N -e "$0" 2>&1'
    )
    result = subprocess.run(
        [*COMPOSE, "exec", "-T", "db", "sh", "-c", command, sql],
        capture_output=True,
        text=True,
    )
    lines = [line for line in result.stdout.splitlines() if "[Warning]" not in line]
    return "\n".join(lines).strip()


def rows(sql: str) -> set[tuple[str, ...]]:
    return {tuple(line.split("\t")) for line in mysql(sql).splitlines()}


def test_tables_exist_in_utf8mb4():
    assert rows(
        "SELECT TABLE_NAME, TABLE_COLLATION FROM information_schema.TABLES"
        " WHERE TABLE_SCHEMA = DATABASE()"
    ) >= {
        ("jobs", "utf8mb4_0900_ai_ci"),
        ("skills", "utf8mb4_0900_ai_ci"),
        ("job_skills", "utf8mb4_0900_ai_ci"),
    }


def test_primary_and_foreign_keys():
    keys = rows(
        "SELECT TABLE_NAME, CONSTRAINT_TYPE, CONSTRAINT_NAME"
        " FROM information_schema.TABLE_CONSTRAINTS WHERE TABLE_SCHEMA = DATABASE()"
    )
    assert {
        ("jobs", "PRIMARY KEY", "PRIMARY"),
        ("skills", "PRIMARY KEY", "PRIMARY"),
        ("skills", "UNIQUE", "uq_skills_name"),
        ("job_skills", "PRIMARY KEY", "PRIMARY"),
        ("job_skills", "FOREIGN KEY", "fk_job_skills_job"),
        ("job_skills", "FOREIGN KEY", "fk_job_skills_skill"),
    } <= keys


def test_dashboard_filters_are_indexed():
    indexed = rows(
        "SELECT COLUMN_NAME FROM information_schema.STATISTICS"
        " WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'jobs' AND SEQ_IN_INDEX = 1"
    )
    for column in ("country", "job_category", "experience_level", "industry", "remote_work"):
        assert (column,) in indexed


def test_strict_mode_and_enums():
    # Mode strict : une valeur hors ENUM fait échouer l'import au lieu d'être tronquée
    assert "STRICT_TRANS_TABLES" in mysql("SELECT @@sql_mode")
    assert (
        mysql(
            "SELECT COLUMN_TYPE FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = DATABASE()"
            " AND TABLE_NAME = 'jobs' AND COLUMN_NAME = 'remote_work'"
        )
        == "enum('On-site','Hybrid','Fully Remote')"
    )


def test_link_to_missing_skill_is_rejected():
    # Requête qui échoue toujours : aucune donnée n'est modifiée
    out = mysql("INSERT INTO job_skills VALUES ('NOPE00000', 65000)")
    assert "foreign key constraint fails" in out
