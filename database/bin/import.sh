#!/bin/bash
# Import des données par le Job Kubernetes (k8s/import-job.yaml), lancé dans l'image de la base :
# mêmes scripts *.sql, mêmes CSV, et même logique (schema-sync.sh), jouée contre le Service MySQL
# au lieu du mysqld local. Rien n'est copié : la base et le Job ne peuvent pas diverger.
#
# Idempotent : 02_import.sql vide les tables avant de les remplir, donc un rejeu ne duplique rien ;
# et si l'empreinte des scripts est à jour ET que chaque table a autant de lignes que son CSV, rien
# n'est rejoué. Une base vidée ou abîmée (empreinte à jour mais lignes manquantes) est réimportée.
#
# LOAD DATA INFILE est lu par le serveur, dans ses propres /var/lib/mysql-files : le Job doit donc
# tourner avec la même image que la base (même tag), ce que font k8s/ et l'overlay du VPS.
set -euo pipefail

# Le Service est le seul chemin vers MySQL : il n'envoie le trafic qu'à un pod prêt, donc après la
# synchro faite par la base elle-même à son démarrage (jamais deux imports en même temps)
export SCHEMA_SYNC_HOST="${SCHEMA_SYNC_HOST:?nom du Service MySQL attendu (ConfigMap DB_HOST)}"
# Comme schema-sync.sh : mot de passe par variable d'environnement, jamais en argument
export MYSQL_PWD="$MYSQL_ROOT_PASSWORD"

CSV_DIR=/var/lib/mysql-files
TABLES=(jobs skills job_skills)

log() { echo "[import] $*"; }

rows_in_db() {  # $1 = table ; « absente » si elle n'existe pas
  mysql -h "$SCHEMA_SYNC_HOST" -uroot -N --database="$MYSQL_DATABASE" \
    -e "SELECT COUNT(*) FROM \`$1\`" 2>/dev/null || echo absente
}

rows_in_csv() {  # $1 = table : lignes du CSV, en-tête exclu (aucun champ multiligne après nettoyage)
  echo $(($(wc -l <"$CSV_DIR/$1.csv") - 1))
}

counts_match() {
  local t db csv status=0
  for t in "${TABLES[@]}"; do
    db=$(rows_in_db "$t")
    csv=$(rows_in_csv "$t")
    log "  $t : $db ligne(s) en base, $csv dans le CSV"
    [ "$db" = "$csv" ] || status=1
  done
  return "$status"
}

log "serveur $SCHEMA_SYNC_HOST, base $MYSQL_DATABASE"
# CSV illisibles (mauvais utilisateur) : arrêt avant de toucher à la base
for t in "${TABLES[@]}"; do
  [ -r "$CSV_DIR/$t.csv" ] || { log "ÉCHEC : $CSV_DIR/$t.csv illisible"; exit 1; }
done
# Attente du serveur, puis rejeu des scripts si leur empreinte a changé
schema-sync.sh
log "contrôle des volumes"
if counts_match; then
  log "base complète, rien à importer"
  exit 0
fi
log "base incomplète : import rejoué"
SCHEMA_SYNC_FORCE=1 schema-sync.sh
if ! counts_match; then
  log "ÉCHEC : volumes toujours différents des CSV après l'import"
  exit 1
fi
log "import terminé"
