-- Compétences les plus demandées (issue #18)
-- Graphique : barres horizontales, top 15.
-- Jointure job_skills -> skills : la table de liaison (une ligne par couple offre /
-- compétence, sans doublon) remplace la liste texte required_skills du CSV (C7).
-- part_offres_pct : pourcentage des offres qui demandent la compétence.

SELECT
    s.name                                                          AS competence,
    COUNT(*)                                                        AS nb_offres,
    ROUND(100 * COUNT(*) / (SELECT COUNT(*) FROM jobs), 1)          AS part_offres_pct
FROM job_skills AS js
JOIN skills AS s ON s.skill_id = js.skill_id
GROUP BY s.skill_id, s.name
ORDER BY nb_offres DESC, competence
LIMIT 15;
