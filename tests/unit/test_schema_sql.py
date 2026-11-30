"""Cohérence entre le script de création (01_schema.sql) et le nettoyage (issue #16).

Sans base de données : on lit le SQL comme du texte. L'import (#17) chargera les
CSV colonne par colonne, dans l'ordre : les colonnes des tables doivent donc être
exactement celles produites par pipeline/cleaning.py, dans le même ordre.
"""

import re

import cleaning
import pandas as pd
import pytest

SCHEMA = cleaning.ROOT / "database" / "scripts_initialisation" / "01_schema.sql"
# Lignes qui ne déclarent pas une colonne dans un CREATE TABLE
NOT_A_COLUMN = ("CONSTRAINT", "INDEX", "PRIMARY", "UNIQUE", "FOREIGN", "KEY", "CHECK")


def schema_text() -> str:
    """Le script sans ses commentaires."""
    return re.sub(r"--[^\n]*", "", SCHEMA.read_text(encoding="utf-8"))


def table_columns(sql: str) -> dict[str, list[str]]:
    """Colonnes de chaque CREATE TABLE, dans l'ordre de déclaration."""
    tables = {}
    for name, body in re.findall(r"CREATE TABLE (\w+) \((.*?)\n\)", sql, flags=re.S):
        lines = [line.strip() for line in body.splitlines() if line.strip()]
        tables[name] = [
            line.split()[0] for line in lines if not line.upper().startswith(NOT_A_COLUMN)
        ]
    return tables


@pytest.fixture(scope="module")
def tables() -> dict[str, pd.DataFrame]:
    produced, _ = cleaning.clean(pd.read_csv(cleaning.DEFAULT_CSV))
    return produced


@pytest.fixture(scope="module")
def sql() -> str:
    return schema_text()


def test_schema_declares_the_three_tables(sql):
    assert set(table_columns(sql)) == {"jobs", "skills", "job_skills"}


@pytest.mark.parametrize("table", ["jobs", "skills", "job_skills"])
def test_columns_match_cleaning_output_in_order(sql, tables, table):
    assert table_columns(sql)[table] == list(tables[table].columns)


@pytest.mark.parametrize(
    "column", ["experience_level", "remote_work"], ids=["experience_level", "remote_work"]
)
def test_enum_values_match_the_data(sql, tables, column):
    # Les valeurs contiennent elles-mêmes des parenthèses : « Entry (0-2 yrs) »
    declared = re.search(rf"{column}\s+ENUM\((.*?)\)\s+NOT NULL", sql).group(1)
    values = set(re.findall(r"'([^']*)'", declared))
    assert values == set(tables["jobs"][column].unique())


@pytest.mark.parametrize(
    ("table", "column", "size"),
    [
        ("jobs", "job_title", 40),
        ("jobs", "job_category", 30),
        ("jobs", "education_required", 30),
        ("jobs", "city", 30),
        ("jobs", "country", 30),
        ("jobs", "company_size", 30),
        ("jobs", "industry", 30),
        ("jobs", "salary_tier", 30),
        ("skills", "name", 50),
    ],
)
def test_varchar_sizes_fit_the_data(sql, tables, table, column, size):
    assert re.search(rf"\b{column}\s+VARCHAR\({size}\)", sql)
    assert tables[table][column].str.len().max() <= size


def test_schema_uses_utf8mb4_everywhere(sql):
    assert sql.count("CHARSET = utf8mb4") == 3
    assert "latin1" not in sql.lower()


@pytest.mark.parametrize(
    "column",
    ["country", "job_category", "experience_level", "industry", "remote_work", "job_title"],
)
def test_dashboard_filters_are_indexed(sql, column):
    assert re.search(rf"INDEX \w+\s+\({column}\)", sql)
