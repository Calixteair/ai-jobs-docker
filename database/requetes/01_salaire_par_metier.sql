-- Salaire annuel par métier (issue #18)
-- Graphique : barres horizontales, un métier par barre, triées du mieux au moins payé.
-- 25 métiers.
--
-- Médiane : MySQL n'a ni MEDIAN() ni PERCENTILE_CONT(). On la calcule avec deux
-- fonctions de fenêtre (MySQL 8+), sans sortir les 1 500 salaires de la base :
--   1. ROW_NUMBER() numérote les salaires de chaque métier du plus bas au plus haut (rang),
--      COUNT(*) OVER donne le nombre d'offres du métier (effectif) sur chaque ligne ;
--   2. la médiane est la moyenne des salaires de rang FLOOR((n+1)/2) et CEIL((n+1)/2) :
--      une seule valeur si n est impair (le salaire du milieu), les deux du milieu si n
--      est pair. C'est la même définition que pandas (Series.median).
-- AVG(CASE …) ignore les NULL : seules les lignes du milieu comptent pour la médiane,
-- toutes les lignes comptent pour la moyenne, le tout en un seul GROUP BY.

WITH classement AS (
    SELECT
        job_title,
        annual_salary_usd,
        ROW_NUMBER() OVER (PARTITION BY job_title ORDER BY annual_salary_usd) AS rang,
        COUNT(*)     OVER (PARTITION BY job_title)                            AS effectif
    FROM jobs
)
SELECT
    job_title                       AS metier,
    COUNT(*)                        AS nb_offres,
    ROUND(AVG(annual_salary_usd))   AS salaire_moyen,
    ROUND(AVG(CASE WHEN rang IN (FLOOR((effectif + 1) / 2), CEIL((effectif + 1) / 2))
                   THEN annual_salary_usd END)) AS salaire_median,
    MIN(annual_salary_usd)          AS salaire_min,
    MAX(annual_salary_usd)          AS salaire_max
FROM classement
GROUP BY job_title
ORDER BY salaire_moyen DESC, metier;
