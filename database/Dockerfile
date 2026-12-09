# Image de la base : image officielle MySQL + scripts d'initialisation du projet.
# Construite depuis la racine du dépôt :  docker build -f database/Dockerfile .
#
# Les scripts sont copiés dans l'image (et non montés en volume) pour que
# l'image soit autonome : c'est elle qui sera publiée et déployée sur le VPS.

# --------------------------------------------------------------------------- #
# Étape 1 : nettoyage du dataset (issue #17)
# --------------------------------------------------------------------------- #
# Les CSV nettoyés (data/processed/) ne sont pas versionnés : ils sont régénérés ici, à chaque
# build, par pipeline/cleaning.py à partir du CSV brut du dépôt. Même script et même version de
# pandas qu'en local et en CI : l'image contient exactement les données testées par pytest.
# Cette étape ne sert qu'au build : ni Python ni pandas ne finissent dans l'image de la base.
FROM python:3.12-slim AS cleaning

ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /build

# Seul pandas est utile au nettoyage : on reprend sa version épinglée dans requirements.txt
COPY requirements.txt .
RUN pip install "$(grep '^pandas==' requirements.txt)"

COPY pipeline/cleaning.py pipeline/
COPY data/ai_jobs_market_2025_2026.csv data/
# Le script s'arrête (code de sortie non nul, build en échec) sur toute anomalie non prévue.
# Le journal n'est pas utile dans l'image : il part dans /tmp.
RUN python pipeline/cleaning.py data/ai_jobs_market_2025_2026.csv data/processed /tmp/journal.md

# Empreinte des données : schema-sync.sh ne rejoue les scripts que si un *.sql change. Sans ce
# fichier, des CSV modifiés (nouveau nettoyage, nouveau dataset) avec des scripts SQL inchangés ne
# seraient jamais rechargés sur un volume existant (staging, prod). Ce script ne contient que des
# commentaires : il ne fait rien à l'exécution, mais son contenu change avec les CSV, donc
# l'empreinte calculée par schema-sync.sh aussi, et l'import est rejoué.
RUN cd data/processed \
 && { echo "-- Généré au build de l'image (database/Dockerfile) : empreinte SHA-256 des CSV importés."; \
      echo "-- Ne fait rien à l'exécution ; s'il change, schema-sync.sh rejoue 01_schema.sql et 02_import.sql."; \
      sha256sum jobs.csv skills.csv job_skills.csv | sed 's/^/-- /'; \
    } > /build/03_empreinte_donnees.sql

# --------------------------------------------------------------------------- #
# Étape 2 : image de la base
# --------------------------------------------------------------------------- #
# 8.4 = version LTS (support long terme), épinglée pour un build reproductible.
FROM mysql:8.4

# Lien vers le dépôt source (affiché par Harbor et les outils OCI)
LABEL org.opencontainers.image.source="https://github.com/Calixteair/ai-jobs-docker"

# CSV à importer (jobs, skills, job_skills), lus par LOAD DATA INFILE dans 02_import.sql.
# /var/lib/mysql-files = seul dossier autorisé par l'image officielle (secure-file-priv) ; il est
# hors du volume /var/lib/mysql, donc une nouvelle image apporte ses CSV même sur un volume existant.
COPY --from=cleaning --chown=mysql:mysql /build/data/processed/ /var/lib/mysql-files/

# Exécutés par ordre alphabétique au premier démarrage, si le volume est vide, puis rejoués par
# schema-sync.sh quand ils changent : ils doivent être rejouables (docs/VPS_SETUP.md §3.2).
# Les scripts de schéma et d'import sont fournis par la zone data.
COPY database/scripts_initialisation/ /docker-entrypoint-initdb.d/
# Empreinte des CSV (voir l'étape cleaning) : un changement de données déclenche le rejeu
COPY --from=cleaning /build/03_empreinte_donnees.sql /docker-entrypoint-initdb.d/

# Durcissement (Trivy, CRITICAL) : MySQL Shell (mysqlsh, avec son propre Python et certifi) ne sert
# pas ici, et gosu (compilé avec un Go vulnérable) ne sert qu'à passer de root à mysql. En lançant
# directement en mysql, l'entrypoint officiel ne l'appelle plus : on peut le supprimer.
RUN rpm -e mysql-shell && rm -f /usr/local/bin/gosu
USER mysql

# Volume existant (staging, prod) : les scripts d'init sont rejoués au démarrage si leur empreinte
# a changé (database/bin/schema-sync.sh). Le healthcheck attend la fin de cette synchro.
COPY --chmod=755 database/bin/entrypoint.sh /usr/local/bin/ai-jobs-entrypoint.sh
COPY --chmod=755 database/bin/schema-sync.sh /usr/local/bin/schema-sync.sh
COPY --chmod=755 database/bin/healthcheck.sh /usr/local/bin/db-healthcheck
# Job d'import Kubernetes (k8s/import-job.yaml) : rejoue schema-sync.sh contre le Service MySQL
COPY --chmod=755 database/bin/import.sh /usr/local/bin/ai-jobs-import
HEALTHCHECK --interval=5s --timeout=5s --start-period=30s --retries=20 CMD ["db-healthcheck"]
ENTRYPOINT ["ai-jobs-entrypoint.sh"]
CMD ["mysqld"]
