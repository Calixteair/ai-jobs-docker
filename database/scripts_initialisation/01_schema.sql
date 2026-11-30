-- =============================================================================
-- 01_schema.sql : création des tables (issue #16)
--
-- Exécuté par l'image officielle MySQL au premier démarrage, sur un volume vide
-- (/docker-entrypoint-initdb.d, ordre alphabétique : ce script passe avant
-- l'import 02_*), puis rejoué par database/bin/schema-sync.sh à chaque démarrage
-- où un script a changé (staging, prod : volume existant). Il doit donc être
-- REJOUABLE : DROP TABLE IF EXISTS puis CREATE, les données sont rechargées par 02_*.
-- La base elle-même (MYSQL_DATABASE) est créée par l'entrypoint et sélectionnée
-- avant ce script : on ne la nomme pas ici, le nom reste piloté par .env.
--
-- Modèle et choix des types : docs/data/schema_base.md
-- Colonnes : identiques, et dans le même ordre, que data/processed/*.csv
--            produits par scripts/cleaning.py (voir docs/data/journal_nettoyage.md)
-- =============================================================================

-- utf8mb4 : le vrai UTF-8 de MySQL (4 octets, accents et symboles compris).
-- La collation _0900_ai_ci compare sans tenir compte de la casse ni des accents.
SET NAMES utf8mb4 COLLATE utf8mb4_0900_ai_ci;

-- Rejouable (schema-sync.sh) : on supprime d'abord la table de liaison, qui dépend des deux autres.
DROP TABLE IF EXISTS job_skills;
DROP TABLE IF EXISTS skills;
DROP TABLE IF EXISTS jobs;

-- -----------------------------------------------------------------------------
-- jobs : une ligne par offre d'emploi (1 500 lignes)
-- -----------------------------------------------------------------------------
CREATE TABLE jobs (
    job_id                 CHAR(9)        NOT NULL,           -- AIJOB0001 : longueur fixe
    job_title              VARCHAR(40)    NOT NULL,
    job_category           VARCHAR(30)    NOT NULL,
    -- ENUM : toute valeur inconnue est refusée à l'import (mode strict de MySQL 8)
    experience_level       ENUM('Entry (0-2 yrs)', 'Mid (3-5 yrs)', 'Senior (6-9 yrs)', 'Lead (10+ yrs)') NOT NULL,
    years_of_experience    TINYINT UNSIGNED NOT NULL,         -- descriptif seulement (décision K3)
    education_required     VARCHAR(30)    NOT NULL,
    annual_salary_usd      INT UNSIGNED   NOT NULL,           -- entier après nettoyage
    salary_min_usd         INT UNSIGNED   NOT NULL,
    salary_max_usd         INT UNSIGNED   NOT NULL,
    city                   VARCHAR(30)    NOT NULL,
    country                VARCHAR(30)    NOT NULL,           -- « Global » = sans pays (K6)
    remote_work            ENUM('On-site', 'Hybrid', 'Fully Remote') NOT NULL,
    company_size           VARCHAR(30)    NOT NULL,
    industry               VARCHAR(30)    NOT NULL,
    -- DECIMAL : valeurs exactes à 1 décimale, sans erreur d'arrondi d'un FLOAT
    ai_salary_premium_pct  DECIMAL(4,1)   NOT NULL,
    demand_score           TINYINT UNSIGNED NOT NULL,
    demand_growth_yoy_pct  DECIMAL(4,1)   NOT NULL,
    benefits_score_10      DECIMAL(3,1)   NOT NULL,
    posting_year           SMALLINT UNSIGNED NOT NULL,
    posting_month          TINYINT UNSIGNED NOT NULL,
    -- BOOLEAN = TINYINT(1) en MySQL : les CSV contiennent 0 / 1
    is_senior              BOOLEAN        NOT NULL,
    is_remote_friendly     BOOLEAN        NOT NULL,
    is_llm_role            BOOLEAN        NOT NULL,
    salary_tier            VARCHAR(30)    NOT NULL,
    experience_rank        TINYINT UNSIGNED NOT NULL,         -- Entry = 1 … Lead = 4, pour trier
    posting_period         CHAR(7)        NOT NULL,           -- AAAA-MM (décision K5)
    salary_above_range     BOOLEAN        NOT NULL,           -- salaire > salary_max_usd (K1)

    CONSTRAINT pk_jobs PRIMARY KEY (job_id),

    -- Garde-fous : une ligne qui les viole fait échouer l'import
    CONSTRAINT chk_jobs_salary_range   CHECK (salary_min_usd <= salary_max_usd),
    CONSTRAINT chk_jobs_demand_score   CHECK (demand_score BETWEEN 0 AND 100),
    CONSTRAINT chk_jobs_benefits_score CHECK (benefits_score_10 BETWEEN 0 AND 10),
    CONSTRAINT chk_jobs_posting_month  CHECK (posting_month BETWEEN 1 AND 12),
    CONSTRAINT chk_jobs_experience_rank CHECK (experience_rank BETWEEN 1 AND 4),

    -- Index sur les colonnes des filtres du dashboard (sujet : pays, expérience,
    -- secteur, mode de travail, métier / catégorie)
    INDEX idx_jobs_country          (country),
    INDEX idx_jobs_experience_level (experience_level),
    INDEX idx_jobs_industry         (industry),
    INDEX idx_jobs_remote_work      (remote_work),
    INDEX idx_jobs_job_category     (job_category),
    INDEX idx_jobs_job_title        (job_title)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_0900_ai_ci;

-- -----------------------------------------------------------------------------
-- skills : une ligne par compétence distincte (93 lignes)
-- -----------------------------------------------------------------------------
CREATE TABLE skills (
    skill_id  SMALLINT UNSIGNED NOT NULL,   -- attribué par cleaning.py (1 à 93)
    name      VARCHAR(50)       NOT NULL,

    CONSTRAINT pk_skills PRIMARY KEY (skill_id),
    CONSTRAINT uq_skills_name UNIQUE (name)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_0900_ai_ci;

-- -----------------------------------------------------------------------------
-- job_skills : table de liaison offre <-> compétence (9 428 lignes)
-- Relation plusieurs-à-plusieurs, issue de la colonne required_skills (décision C7)
-- -----------------------------------------------------------------------------
CREATE TABLE job_skills (
    job_id    CHAR(9)           NOT NULL,
    skill_id  SMALLINT UNSIGNED NOT NULL,

    -- Clé composée : une compétence ne peut pas être comptée deux fois pour une offre (C2)
    CONSTRAINT pk_job_skills PRIMARY KEY (job_id, skill_id),
    -- Pas de liaison vers une offre ou une compétence qui n'existe pas
    CONSTRAINT fk_job_skills_job   FOREIGN KEY (job_id)   REFERENCES jobs (job_id)     ON DELETE CASCADE,
    CONSTRAINT fk_job_skills_skill FOREIGN KEY (skill_id) REFERENCES skills (skill_id) ON DELETE CASCADE,

    -- La clé primaire couvre déjà job_id ; cet index sert le « top des compétences »
    INDEX idx_job_skills_skill (skill_id)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_0900_ai_ci;
