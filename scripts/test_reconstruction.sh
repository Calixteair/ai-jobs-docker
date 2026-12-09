#!/usr/bin/env bash
# Test T8 — tout se reconstruit depuis zéro (procédure du README §2).
#   1. docker compose down -v --rmi all : conteneurs, volumes ET images du projet supprimés
#   2. docker compose build --no-cache : aucune couche réutilisée
#   3. docker compose up --wait        : base recréée, CSV réimporté
#   4. vérifications : 1 500 offres en base, application qui répond 200
#
# --rmi all et non --rmi local : « local » ne supprime que les images sans nom, or les
# nôtres sont nommées (ai-jobs-*:<IMAGE_TAG>) ; elles survivraient et rien ne serait reconstruit.
#
# Variables : SMOKE_HOST (défaut localhost ; « docker » en CI Jenkins), APP_PORT (défaut 8501),
# IMAGE_TAG pour ne supprimer que ses propres images (défaut local), KEEP_STACK=1 pour garder
# la stack à la fin. COMPOSE_PROJECT_NAME isole deux exécutions.
set -euo pipefail

HOST=${SMOKE_HOST:-localhost}
PORT=${APP_PORT:-8501}
EXPECTED_JOBS=1500
COMPOSE=(docker compose)
# Profil « ia » exclu : --rmi all supprimerait aussi l'image Ollama (5 Go) à retélécharger
export COMPOSE_PROFILES=""

step() { echo "[T8] $1"; }
fail() { echo "[T8] ÉCHEC : $1" >&2; "${COMPOSE[@]}" logs --tail=50 >&2 || true; exit 1; }
cleanup() { [[ "${KEEP_STACK:-0}" == 1 ]] || "${COMPOSE[@]}" down -v >/dev/null 2>&1 || true; }
trap cleanup EXIT

# Durée d'une étape, en secondes depuis $SECONDS au début de l'étape
elapsed() { echo "$((SECONDS - $1)) s"; }

mapfile -t images < <("${COMPOSE[@]}" config --images)

step "1. Suppression : docker compose down -v --rmi all"
"${COMPOSE[@]}" down -v --rmi all --remove-orphans >/dev/null 2>&1 || fail "down impossible"
for image in "${images[@]}"; do
  ! docker image inspect "$image" >/dev/null 2>&1 || fail "$image existe encore"
done
volume="${COMPOSE_PROJECT_NAME:-ai-jobs}_mysql_data"
! docker volume inspect "$volume" >/dev/null 2>&1 || fail "le volume $volume existe encore"
echo "     images supprimées : ${images[*]}"
echo "     volume $volume supprimé"

step "2. Reconstruction sans cache : docker compose build --no-cache"
start=$SECONDS
# Un seul nouvel essai : sans cache, tout pip install repasse par PyPI (délais de lecture observés)
"${COMPOSE[@]}" build --no-cache --quiet \
  || { echo "     échec du build, nouvel essai dans 15 s"; sleep 15; "${COMPOSE[@]}" build --no-cache --quiet; } \
  || fail "build impossible"
echo "     3 images reconstruites en $(elapsed "$start")"

step "3. Démarrage : docker compose up -d --wait"
start=$SECONDS
"${COMPOSE[@]}" up -d --wait --wait-timeout 300 || fail "la stack ne démarre pas"
"${COMPOSE[@]}" ps --format '{{.Service}} : {{.Status}}' | sed 's/^/     /'
echo "     stack saine en $(elapsed "$start")"

step "4. Données réimportées depuis le CSV"
# Connexion TCP (-h 127.0.0.1) : voir tests/integration/test_infra_db.py
jobs=$("${COMPOSE[@]}" exec -T db sh -c \
  'mysql -h 127.0.0.1 -uroot -p"$MYSQL_ROOT_PASSWORD" "$MYSQL_DATABASE" -N -e "SELECT COUNT(*) FROM jobs"' \
  2>/dev/null) || fail "lecture de la table jobs impossible"
[[ "$jobs" == "$EXPECTED_JOBS" ]] || fail "$jobs offres en base, $EXPECTED_JOBS attendues"
echo "     $jobs offres dans la table jobs"

step "5. Application accessible sur http://$HOST:$PORT"
code=$(curl -s -o /dev/null -w '%{http_code}' --retry 5 --retry-delay 2 --retry-all-errors "http://$HOST:$PORT/_stcore/health")
[[ "$code" == 200 ]] || fail "/_stcore/health répond $code"
echo "     /_stcore/health : $code"

echo "[T8] OK : stack reconstruite depuis zéro en ${SECONDS} s, $jobs offres retrouvées"
