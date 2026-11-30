"""Requêtes métier du dashboard : fonctions pures (connexion, filtres) -> DataFrame.

Aucune dépendance à Streamlit : le module se teste seul. La connexion est dans db.py,
l'affichage dans app.py. Requêtes de référence et validation : docs/data/requetes_dashboard.md.

Sécurité : les valeurs choisies dans les filtres ne sont jamais concaténées dans le SQL.
Elles passent en paramètres liés (« IN :countries »), et seuls des noms de colonnes de la
liste fermée FILTER_COLUMNS entrent dans le texte de la requête : pas d'injection SQL possible.
"""

from collections.abc import Iterable
from dataclasses import dataclass, fields

import pandas as pd
from sqlalchemy import Connection, TextClause, bindparam, text


@dataclass(frozen=True)
class Filters:
    """Valeurs retenues dans chaque filtre du dashboard. Un filtre vide ne filtre pas.

    Les listes sont converties en tuples : un objet Filters est non modifiable et
    hachable, donc utilisable comme clé de cache (st.cache_data dans app.py).
    """

    countries: tuple[str, ...] = ()
    experience_levels: tuple[str, ...] = ()
    industries: tuple[str, ...] = ()
    remote_work: tuple[str, ...] = ()
    job_categories: tuple[str, ...] = ()
    job_titles: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        for field in fields(self):
            value = getattr(self, field.name)
            if isinstance(value, str):
                # Une chaîne seule serait parcourue lettre par lettre : on la refuse
                raise TypeError(f"{field.name} attend une liste de valeurs, pas une chaîne")
            object.__setattr__(self, field.name, tuple(value))


# Filtre -> colonne de la table jobs (indexée, voir 01_schema.sql). Liste fermée : ce sont
# les seuls noms qui entrent dans le texte SQL, jamais une valeur venant de l'utilisateur.
FILTER_COLUMNS = {
    "countries": "country",
    "experience_levels": "experience_level",
    "industries": "industry",
    "remote_work": "remote_work",
    "job_categories": "job_category",
    "job_titles": "job_title",
}


def where_clause(filters: Filters) -> tuple[str, dict[str, tuple[str, ...]]]:
    """Clause WHERE des filtres actifs et ses paramètres.

    Filtres combinés par AND (une offre doit respecter chaque filtre), valeurs d'un même
    filtre par IN (l'une ou l'autre). Aucun filtre actif : clause vide, toutes les offres.
    """
    conditions = []
    params = {}
    for name, column in FILTER_COLUMNS.items():
        values = getattr(filters, name)
        if values:
            conditions.append(f"{column} IN :{name}")
            params[name] = values
    if not conditions:
        return "", {}
    return "WHERE " + " AND ".join(conditions), params


def prepare(sql: str, params: dict[str, Iterable[str]]) -> TextClause:
    """Requête SQLAlchemy avec un paramètre « expanding » par filtre.

    « IN :countries » devient « IN (%s, %s, …) » à l'exécution, avec autant de marqueurs
    que de valeurs : le pilote envoie les valeurs séparément du texte de la requête.
    """
    return text(sql).bindparams(
        *(bindparam(name, value=tuple(values), expanding=True) for name, values in params.items())
    )


# --------------------------------------------------------------------------- #
# Indicateurs clés (KPI) — issue #25
# --------------------------------------------------------------------------- #

KPI_COLUMNS = ["nb_offres", "salaire_moyen", "salaire_median", "demand_score_moyen"]

# Médiane par fonctions de fenêtre (MySQL n'a pas de MEDIAN()), comme dans
# database/requetes/01_salaire_par_metier.sql : ROW_NUMBER() classe les salaires des offres
# filtrées, COUNT(*) OVER () donne leur nombre n. Les salaires du milieu sont ceux dont
# le rang r vérifie n <= 2r <= n + 2 : r = (n+1)/2 si n est impair, r = n/2 et n/2 + 1
# s'il est pair (mêmes rangs que FLOOR et CEIL de (n+1)/2, en arithmétique entière).
# Les fonctions de fenêtre s'appliquent après le WHERE : la médiane suit les filtres.
# CAST(... AS DOUBLE) : sur des entiers, AVG() de MySQL renvoie un DECIMAL arrondi à
# 4 décimales (réglage div_precision_increment), soit 86,9698 au lieu de 86,969827…
# En DOUBLE, la moyenne est exacte (à la précision d'un flottant, comme pandas).
KPI_SQL = """
WITH classement AS (
    SELECT
        CAST(annual_salary_usd AS DOUBLE)               AS salaire,
        CAST(demand_score AS DOUBLE)                    AS demand,
        ROW_NUMBER() OVER (ORDER BY annual_salary_usd)  AS rang,
        COUNT(*)     OVER ()                            AS effectif
    FROM jobs
    {where}
)
SELECT
    COUNT(*)        AS nb_offres,
    AVG(salaire)    AS salaire_moyen,
    AVG(CASE WHEN 2 * rang BETWEEN effectif AND effectif + 2
             THEN salaire END) AS salaire_median,
    AVG(demand)     AS demand_score_moyen
FROM classement
"""


def kpis(conn: Connection, filters: Filters) -> pd.DataFrame:
    """Les 4 KPI obligatoires sur les offres retenues par les filtres, en une ligne.

    Valeurs exactes (non arrondies) : l'arrondi relève de l'affichage. Si aucune offre
    ne correspond aux filtres, nb_offres vaut 0 et les trois moyennes sont NaN.
    """
    where, params = where_clause(filters)
    # format() n'insère que la clause construite par where_clause (noms de colonnes de la
    # liste fermée et marqueurs :nom) ; les valeurs des filtres restent des paramètres liés
    result = pd.read_sql(prepare(KPI_SQL.format(where=where), params), conn)
    # Types fixes quel que soit le résultat (une moyenne vide arrive en None)
    return result.astype({"nb_offres": "int64"} | dict.fromkeys(KPI_COLUMNS[1:], "float64"))
