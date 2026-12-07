-- Répartition des offres par mode de travail (issue #18)
-- Graphique : camembert ou barres empilées. 3 valeurs (ENUM) : On-site, Hybrid, Fully Remote.
-- Part en % : SUM(COUNT(*)) OVER () = total de toutes les offres, calculé par une
-- fonction de fenêtre sur le résultat du GROUP BY (une seule lecture de la table).

SELECT
    remote_work                                             AS mode_travail,
    COUNT(*)                                                AS nb_offres,
    ROUND(100 * COUNT(*) / SUM(COUNT(*)) OVER (), 1)        AS part_pct,
    ROUND(AVG(annual_salary_usd))                           AS salaire_moyen
FROM jobs
GROUP BY remote_work
ORDER BY nb_offres DESC, mode_travail;
