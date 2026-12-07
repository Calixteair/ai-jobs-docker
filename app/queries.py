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


# Emplacement de la clause des filtres dans les requêtes du module
WHERE_MARKER = "{where}"


def filtered_query(sql: str, filters: Filters) -> TextClause:
    """Requête prête à exécuter : la clause des filtres à la place de WHERE_MARKER.

    Remplacement explicite du marqueur (str.replace), et non str.format : les autres
    accolades éventuelles du SQL (JSON, par exemple) restent intactes. Le marqueur doit
    apparaître une seule fois, sinon la requête est refusée plutôt que mal filtrée.
    Seule la clause construite par where_clause est insérée (noms de colonnes de la liste
    fermée et marqueurs :nom) ; les valeurs des filtres restent des paramètres liés.
    """
    if sql.count(WHERE_MARKER) != 1:
        raise ValueError(f"La requête doit contenir le marqueur {WHERE_MARKER} une seule fois")
    where, params = where_clause(filters)
    return prepare(sql.replace(WHERE_MARKER, where), params)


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
    result = pd.read_sql(filtered_query(KPI_SQL, filters), conn)
    # Types fixes quel que soit le résultat (une moyenne vide arrive en None)
    return result.astype({"nb_offres": "int64"} | dict.fromkeys(KPI_COLUMNS[1:], "float64"))


# --------------------------------------------------------------------------- #
# Graphiques — issue #26 (une fonction par graphique, toutes filtrables)
# --------------------------------------------------------------------------- #
# Requêtes de référence, validées contre pandas : database/requetes/ (#18). Ici, elles
# reçoivent la clause WHERE des filtres et ne sont pas arrondies (l'arrondi relève de
# l'affichage). Les fragments insérés par f-string (colonnes, tri) sont des constantes
# du module, jamais des valeurs venant de l'utilisateur.


def _salary_stats_sql(column: str, label: str, order_by: str, extra: str = "") -> str:
    """Effectif, moyenne, médiane, min et max des salaires par valeur de `column`.

    Médiane par fonctions de fenêtre, rangs du milieu par groupe (même formule que KPI_SQL).
    Le marqueur {where} (WHERE_MARKER) est rempli à l'exécution par filtered_query.
    """
    return f"""
WITH classement AS (
    SELECT
        {column} AS {label},{extra}
        CAST(annual_salary_usd AS DOUBLE) AS salaire,
        ROW_NUMBER() OVER (PARTITION BY {column} ORDER BY annual_salary_usd) AS rang,
        COUNT(*)     OVER (PARTITION BY {column})                            AS effectif
    FROM jobs
    {{where}}
)
SELECT
    {label},
    COUNT(*)        AS nb_offres,
    AVG(salaire)    AS salaire_moyen,
    AVG(CASE WHEN 2 * rang BETWEEN effectif AND effectif + 2
             THEN salaire END) AS salaire_median,
    MIN(salaire)    AS salaire_min,
    MAX(salaire)    AS salaire_max
FROM classement
GROUP BY {label}
ORDER BY {order_by}
"""


SALARY_BY_JOB_SQL = _salary_stats_sql("job_title", "metier", "salaire_moyen DESC, metier")
SALARY_BY_COUNTRY_SQL = _salary_stats_sql("country", "pays", "salaire_moyen DESC, pays")
# Tri par experience_rank (Entry = 1 … Lead = 4) : l'ordre alphabétique ne suit pas la progression
SALARY_BY_EXPERIENCE_SQL = _salary_stats_sql(
    "experience_level", "niveau_experience", "MIN(experience_rank)", extra=" experience_rank,"
)

# Part en % : SUM(COUNT(*)) OVER () = total des offres filtrées (fenêtre sur le GROUP BY).
# CAST en DOUBLE : une division de DECIMAL serait arrondie à 4 décimales par MySQL.
REMOTE_WORK_SQL = """
SELECT
    remote_work                                                     AS mode_travail,
    COUNT(*)                                                        AS nb_offres,
    100 * CAST(COUNT(*) AS DOUBLE) / SUM(COUNT(*)) OVER ()          AS part_pct,
    AVG(CAST(annual_salary_usd AS DOUBLE))                          AS salaire_moyen
FROM jobs
{where}
GROUP BY remote_work
ORDER BY nb_offres DESC, mode_travail
"""

# Les offres filtrées d'abord (CTE), puis leurs compétences par la table de liaison.
# La part se calcule sur le nombre d'offres filtrées, pas sur les 1 500.
TOP_SKILLS_SQL = """
WITH offres AS (
    SELECT job_id FROM jobs {where}
)
SELECT
    s.name                                                              AS competence,
    COUNT(*)                                                            AS nb_offres,
    100 * CAST(COUNT(*) AS DOUBLE) / (SELECT COUNT(*) FROM offres)      AS part_offres_pct
FROM offres AS o
JOIN job_skills AS js ON js.job_id = o.job_id
JOIN skills AS s ON s.skill_id = js.skill_id
GROUP BY s.skill_id, s.name
ORDER BY nb_offres DESC, competence
LIMIT :limite
"""

SALARY_INT_COLUMNS = ["nb_offres", "salaire_min", "salaire_max"]


def _read(
    conn: Connection, sql: str, filters: Filters, int_columns: list[str], **extra
) -> pd.DataFrame:
    """Exécute une requête de graphique avec les filtres (et d'éventuels paramètres en plus)."""
    stmt = filtered_query(sql, filters)
    if extra:
        stmt = stmt.bindparams(**extra)
    result = pd.read_sql(stmt, conn)
    return result.astype(dict.fromkeys(int_columns, "int64"))


def salary_by_job(conn: Connection, filters: Filters) -> pd.DataFrame:
    """Salaire par métier (barres horizontales), du mieux au moins payé.

    Colonnes : metier, nb_offres, salaire_moyen, salaire_median, salaire_min, salaire_max.
    """
    return _read(conn, SALARY_BY_JOB_SQL, filters, SALARY_INT_COLUMNS)


def salary_by_country(conn: Connection, filters: Filters) -> pd.DataFrame:
    """Salaire par pays (barres ou carte), du mieux au moins payé. « Global » = sans pays (K6).

    Colonnes : pays, nb_offres, salaire_moyen, salaire_median, salaire_min, salaire_max.
    """
    return _read(conn, SALARY_BY_COUNTRY_SQL, filters, SALARY_INT_COLUMNS)


def salary_by_experience(conn: Connection, filters: Filters) -> pd.DataFrame:
    """Salaire par niveau d'expérience (barres ou courbe), de Entry à Lead.

    Colonnes : niveau_experience, nb_offres, salaire_moyen, salaire_median, salaire_min,
    salaire_max.
    """
    return _read(conn, SALARY_BY_EXPERIENCE_SQL, filters, SALARY_INT_COLUMNS)


def remote_work_distribution(conn: Connection, filters: Filters) -> pd.DataFrame:
    """Répartition des offres par mode de travail (camembert), la plus fréquente d'abord.

    Colonnes : mode_travail, nb_offres, part_pct (part des offres filtrées), salaire_moyen.
    """
    return _read(conn, REMOTE_WORK_SQL, filters, ["nb_offres"])


def top_skills(conn: Connection, filters: Filters, limit: int = 15) -> pd.DataFrame:
    """Compétences les plus demandées parmi les offres filtrées (barres horizontales).

    Colonnes : competence, nb_offres, part_offres_pct (part des offres filtrées qui la
    demandent). `limit` passe en paramètre lié, comme les filtres.
    """
    return _read(conn, TOP_SKILLS_SQL, filters, ["nb_offres"], limite=int(limit))


def filter_options(conn: Connection) -> dict[str, list[str]]:
    """Valeurs possibles de chaque filtre, lues dans la base (listes de choix du dashboard).

    Clés : celles de FILTER_COLUMNS. Ordre alphabétique, sauf les niveaux d'expérience
    (de Entry à Lead, par experience_rank) et les modes de travail (ordre de l'ENUM :
    On-site, Hybrid, Fully Remote).
    """
    options = {}
    for name, column in FILTER_COLUMNS.items():
        order = "MIN(experience_rank)" if column == "experience_level" else column
        sql = f"SELECT {column} AS valeur FROM jobs GROUP BY {column} ORDER BY {order}"
        options[name] = [row.valeur for row in conn.execute(text(sql))]
    return options


# --------------------------------------------------------------------------- #
# Présentation du dataset (page d'accueil) — issue #27
# --------------------------------------------------------------------------- #

OVERVIEW_SQL = """
SELECT
    COUNT(*)                        AS nb_offres,
    COUNT(DISTINCT job_title)       AS nb_metiers,
    COUNT(DISTINCT country)         AS nb_pays,
    (SELECT COUNT(*) FROM skills)   AS nb_competences,
    MIN(posting_period)             AS periode_debut,
    MAX(posting_period)             AS periode_fin
FROM jobs
"""

OVERVIEW_INT_COLUMNS = ["nb_offres", "nb_metiers", "nb_pays", "nb_competences"]


def dataset_overview(conn: Connection) -> pd.DataFrame:
    """Taille et période du dataset entier, sans filtre : une seule ligne.

    Colonnes : nb_offres, nb_metiers, nb_pays (« Global » compris, voir K6), nb_competences,
    periode_debut et periode_fin (AAAA-MM, None si la table est vide).
    """
    result = pd.read_sql(text(OVERVIEW_SQL), conn)
    return result.astype(dict.fromkeys(OVERVIEW_INT_COLUMNS, "int64"))


# --------------------------------------------------------------------------- #
# Analyses originales — issues #41 (rôles LLM) et #42 (compétences et salaires)
# --------------------------------------------------------------------------- #
# Comme les graphiques : filtrables, non arrondies, valeurs des filtres en paramètres liés.


def _llm_stats_sql(select: str = "", group_by: str = "", order_by: str = "") -> str:
    """Effectif, salaire moyen, prime IA moyenne et demand score moyen par type de rôle.

    is_llm_role vaut 1 pour les cinq métiers liés aux LLM (docs/data/dictionnaire_donnees.md).
    Les fragments insérés sont des constantes du module ; {where} est rempli par filtered_query.
    CAST en DOUBLE : moyennes exactes, comme dans KPI_SQL.
    """
    return f"""
SELECT{select}
    is_llm_role                                 AS role_llm,
    COUNT(*)                                    AS nb_offres,
    AVG(CAST(annual_salary_usd AS DOUBLE))      AS salaire_moyen,
    AVG(CAST(ai_salary_premium_pct AS DOUBLE))  AS prime_ia_moyenne,
    AVG(CAST(demand_score AS DOUBLE))           AS demand_score_moyen
FROM jobs
{{where}}
GROUP BY {group_by}is_llm_role
ORDER BY {order_by}is_llm_role
"""


LLM_VS_OTHER_SQL = _llm_stats_sql()
# Tri par experience_rank (Entry = 1 … Lead = 4), puis autres rôles avant rôles LLM
LLM_VS_OTHER_BY_EXPERIENCE_SQL = _llm_stats_sql(
    select=" experience_level AS niveau_experience,",
    group_by="experience_level, ",
    order_by="MIN(experience_rank), ",
)

# Les offres filtrées d'abord (CTE), puis leurs compétences par la table de liaison, comme
# TOP_SKILLS_SQL. L'écart compare le salaire moyen des offres qui demandent la compétence
# au salaire moyen de toutes les offres filtrées. HAVING écarte les compétences trop rares :
# une moyenne sur quelques offres ne dit rien.
SALARY_BY_SKILL_SQL = """
WITH offres AS (
    SELECT job_id, CAST(annual_salary_usd AS DOUBLE) AS salaire FROM jobs {where}
)
SELECT
    s.name          AS competence,
    COUNT(*)        AS nb_offres,
    AVG(o.salaire)  AS salaire_moyen,
    100 * (AVG(o.salaire) - (SELECT AVG(salaire) FROM offres))
        / (SELECT AVG(salaire) FROM offres) AS ecart_pct
FROM offres AS o
JOIN job_skills AS js ON js.job_id = o.job_id
JOIN skills AS s ON s.skill_id = js.skill_id
GROUP BY s.skill_id, s.name
HAVING COUNT(*) >= :seuil
ORDER BY ecart_pct DESC, competence
"""


def llm_vs_other(conn: Connection, filters: Filters) -> pd.DataFrame:
    """Rôles LLM comparés aux autres rôles sur les offres filtrées (analyse n°1).

    Colonnes : role_llm (booléen), nb_offres, salaire_moyen, prime_ia_moyenne,
    demand_score_moyen. Une ligne par type de rôle présent, les autres rôles d'abord.
    """
    result = _read(conn, LLM_VS_OTHER_SQL, filters, ["nb_offres"])
    return result.astype({"role_llm": "bool"})


def llm_vs_other_by_experience(conn: Connection, filters: Filters) -> pd.DataFrame:
    """La même comparaison à niveau d'expérience égal, de Entry à Lead (analyse n°1).

    Colonnes : niveau_experience, puis celles de llm_vs_other. Un niveau sans rôle LLM
    (ou sans autre rôle) n'a qu'une ligne.
    """
    result = _read(conn, LLM_VS_OTHER_BY_EXPERIENCE_SQL, filters, ["nb_offres"])
    return result.astype({"role_llm": "bool"})


def salary_by_skill(conn: Connection, filters: Filters, min_offers: int = 50) -> pd.DataFrame:
    """Salaire moyen des offres qui demandent chaque compétence (analyse n°2).

    Colonnes : competence, nb_offres, salaire_moyen, ecart_pct (écart en % au salaire
    moyen des offres filtrées). Seules les compétences demandées par au moins `min_offers`
    offres filtrées sont gardées ; l'écart le plus favorable d'abord.
    """
    return _read(conn, SALARY_BY_SKILL_SQL, filters, ["nb_offres"], seuil=int(min_offers))
