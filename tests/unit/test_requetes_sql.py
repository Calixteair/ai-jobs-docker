"""Forme des requêtes du dashboard (issue #18), sans base de données.

Le recoupement des résultats avec pandas est dans tests/integration/test_requetes_db.py.
"""

import re
from pathlib import Path

import pytest

REQUETES = Path(__file__).resolve().parents[2] / "database" / "requetes"
FILES = sorted(REQUETES.glob("*.sql"))
# Le dashboard est en lecture seule (CADRAGE §2.3) : aucune requête ne modifie la base
WRITE_KEYWORDS = r"\b(INSERT|UPDATE|DELETE|REPLACE|DROP|CREATE|ALTER|TRUNCATE|GRANT|LOAD)\b"


def code(path: Path) -> str:
    """Le SQL sans ses commentaires."""
    return re.sub(r"--[^\n]*", "", path.read_text(encoding="utf-8")).strip()


def test_at_least_five_queries():
    # Critère d'acceptation de #18
    assert len(FILES) >= 5


@pytest.mark.parametrize("path", FILES, ids=[f.stem for f in FILES])
def test_query_is_a_single_read_only_select(path):
    sql = code(path)
    assert re.match(r"(SELECT|WITH)\b", sql, flags=re.I), "doit commencer par SELECT ou WITH"
    assert not re.search(WRITE_KEYWORDS, sql, flags=re.I)
    # Une seule instruction par fichier : un seul « ; », à la fin
    assert sql.count(";") == 1 and sql.endswith(";")


@pytest.mark.parametrize("path", FILES, ids=[f.stem for f in FILES])
def test_query_is_documented(path):
    # Chaque fichier commence par un commentaire : ce qu'il calcule et pour quel graphique
    first_line = path.read_text(encoding="utf-8").splitlines()[0]
    assert first_line.startswith("-- ") and "(issue #18)" in first_line
