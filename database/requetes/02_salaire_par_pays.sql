-- Salaire annuel par pays (issue #18)
-- Graphique : barres (ou carte). 14 valeurs, dont « Global » = offre sans pays
-- de rattachement (décision K6 : conservée, à signaler dans le graphique).
-- Médiane par fonctions de fenêtre : méthode expliquée dans 01_salaire_par_metier.sql.

WITH classement AS (
    SELECT
        country,
        annual_salary_usd,
        ROW_NUMBER() OVER (PARTITION BY country ORDER BY annual_salary_usd) AS rang,
        COUNT(*)     OVER (PARTITION BY country)                            AS effectif
    FROM jobs
)
SELECT
    country                         AS pays,
    COUNT(*)                        AS nb_offres,
    ROUND(AVG(annual_salary_usd))   AS salaire_moyen,
    ROUND(AVG(CASE WHEN rang IN (FLOOR((effectif + 1) / 2), CEIL((effectif + 1) / 2))
                   THEN annual_salary_usd END)) AS salaire_median
FROM classement
GROUP BY country
ORDER BY salaire_moyen DESC, pays;
