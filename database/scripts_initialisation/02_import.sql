-- =============================================================================
-- 02_import.sql : chargement des données nettoyées (issue #17)
--
-- Passe juste après 01_schema.sql (ordre alphabétique de /docker-entrypoint-initdb.d),
-- au premier démarrage sur un volume vide, puis à chaque rejeu par schema-sync.sh.
--
-- Les CSV sont produits au build de l'image par pipeline/cleaning.py (étape
-- « cleaning » de database/Dockerfile) et copiés dans /var/lib/mysql-files/ :
-- le seul dossier que l'image officielle autorise pour LOAD DATA INFILE
-- (option secure-file-priv). Format : virgule, fins de ligne Unix, une ligne
-- d'en-tête, booléens en 0 / 1, colonnes dans l'ordre des tables de 01_schema.sql.
--
-- Mode strict de MySQL 8 : une valeur invalide (hors ENUM, texte dans une colonne
-- numérique, CHECK violé, clé en double ou orpheline) arrête l'import avec une
-- erreur au lieu d'être tronquée ou ignorée. La base reste alors « unhealthy ».
-- =============================================================================

SET NAMES utf8mb4 COLLATE utf8mb4_0900_ai_ci;

-- Rejouable même lancé seul : on vide d'abord les tables, la liaison en premier
-- (elle dépend des deux autres). Après 01_schema.sql, elles sont déjà vides.
DELETE FROM job_skills;
DELETE FROM skills;
DELETE FROM jobs;

-- Ordre de chargement imposé par les clés étrangères : offres et compétences
-- d'abord, liaisons ensuite (chaque liaison doit pointer vers des lignes existantes).

-- 1 500 offres
LOAD DATA INFILE '/var/lib/mysql-files/jobs.csv'
    INTO TABLE jobs
    CHARACTER SET utf8mb4
    FIELDS TERMINATED BY ',' OPTIONALLY ENCLOSED BY '"'
    LINES TERMINATED BY '\n'
    IGNORE 1 LINES;

-- 93 compétences
LOAD DATA INFILE '/var/lib/mysql-files/skills.csv'
    INTO TABLE skills
    CHARACTER SET utf8mb4
    FIELDS TERMINATED BY ',' OPTIONALLY ENCLOSED BY '"'
    LINES TERMINATED BY '\n'
    IGNORE 1 LINES;

-- 9 428 liaisons offre <-> compétence
LOAD DATA INFILE '/var/lib/mysql-files/job_skills.csv'
    INTO TABLE job_skills
    CHARACTER SET utf8mb4
    FIELDS TERMINATED BY ',' OPTIONALLY ENCLOSED BY '"'
    LINES TERMINATED BY '\n'
    IGNORE 1 LINES;
