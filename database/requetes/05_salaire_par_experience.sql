-- Salaire annuel par niveau d'expérience (issue #18)
-- Graphique : barres ou courbe, du niveau Entry au niveau Lead.
-- Tri par experience_rank (Entry = 1 … Lead = 4) : l'ordre alphabétique des libellés
-- ne suit pas la progression.
-- Médiane par fonctions de fenêtre : méthode expliquée dans 01_salaire_par_metier.sql.

WITH classement AS (
    SELECT
        experience_level,
        experience_rank,
        annual_salary_usd,
        ROW_NUMBER() OVER (PARTITION BY experience_rank ORDER BY annual_salary_usd) AS rang,
        COUNT(*)     OVER (PARTITION BY experience_rank)                            AS effectif
    FROM jobs
)
SELECT
    experience_level                AS niveau_experience,
    COUNT(*)                        AS nb_offres,
    ROUND(AVG(annual_salary_usd))   AS salaire_moyen,
    ROUND(AVG(CASE WHEN rang IN (FLOOR((effectif + 1) / 2), CEIL((effectif + 1) / 2))
                   THEN annual_salary_usd END)) AS salaire_median,
    MIN(annual_salary_usd)          AS salaire_min,
    MAX(annual_salary_usd)          AS salaire_max
FROM classement
GROUP BY experience_rank, experience_level
ORDER BY experience_rank;
